"""Resolve string arguments at every call site of given functions (offline helper).

Usage: python -I re/callargs.py [--imm a1,a2] <callee_va> <argreg> [<callee_va> <argreg> ...]
  argreg: a0..a3 (the register holding the string pointer)
  --imm:  also print small integer constants loaded into these registers

For each `jal callee` in the main program, walks back up to 12 instructions
(plus the delay slot) tracking lui/addiu/ori/move into the arg register, and
prints: site, caller, callee, resolved string (or '?').
"""
import bisect
import csv
import os
import struct
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from fwimage import FirmwareImage  # noqa: E402

FW = os.path.join(os.path.dirname(here), "firmware", "stock", "1.0a208-u.bin")
REG = {"a0": 4, "a1": 5, "a2": 6, "a3": 7}


def funcs():
    out = []
    for r in csv.DictReader(open(os.path.join(here, "functions.tsv"), encoding="utf-8"),
                            delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") == "main":
            out.append((int(r["address"], 16), r["name"]))
    out.sort()
    return out


def resolve(words, k, reg):
    """words[k] is the jal; words[k+1] its delay slot. Return the VA in reg or None."""
    seq = [words[k + 1]] + [words[j] for j in range(k - 1, max(-1, k - 13), -1)]
    lo = None
    target = reg
    for w in seq:
        op, rs, rt = w >> 26, (w >> 21) & 31, (w >> 16) & 31
        imm = w & 0xFFFF
        simm = imm - 0x10000 if imm & 0x8000 else imm
        if op == 0 and (w & 0x3F) == 0x25 and ((w >> 11) & 31) == target and rt == 0:  # move rd, rs
            target = rs
            continue
        if op == 0x09 and rt == target:          # addiu rt, rs, imm
            if lo is None:
                lo = simm
                if rs == 0:
                    return imm
                target = rs
            continue
        if op == 0x0D and rt == target:          # ori
            if lo is None:
                lo = imm
                target = rs
            continue
        if op == 0x0F and rt == target:          # lui
            return ((imm << 16) + (lo or 0)) & 0xFFFFFFFF
        if op in (0x23, 0x20, 0x24) and rt == target:  # loaded from memory: give up
            return None
    return None


IMM_REGS = []


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--imm":
        IMM_REGS.extend(sys.argv[2].split(","))
        del sys.argv[1:3]
    pairs = [(int(sys.argv[i], 16), REG[sys.argv[i + 1]]) for i in range(1, len(sys.argv), 2)]
    want = dict(pairs)
    fw = FirmwareImage(FW)
    fl = funcs()
    starts = [f[0] for f in fl]
    for s in fw.segments:
        if not s.flags & 1 or s.vaddr >= 0xBFC00000:
            continue
        n = len(s.data) // 4
        words = struct.unpack_from(f"<{n}I", s.data, 0)
        for k in range(n - 1):
            w = words[k]
            if w >> 26 != 3:
                continue
            tgt = ((s.vaddr + 4 * k + 4) & 0xF0000000) | ((w & 0x3FFFFFF) << 2)
            if tgt not in want:
                continue
            va = resolve(words, k, want[tgt])
            txt = fw.cstr(va, 200) if va else None
            site = s.vaddr + 4 * k
            i = bisect.bisect_right(starts, site) - 1
            extra = ""
            for r in IMM_REGS:
                v = resolve(words, k, REG[r])
                extra += f"\t{r}={v if v is not None and v < 0x10000 else '?'}"
            print(f"{site:08x}\t{fl[i][1] if i >= 0 else '?'}\t{tgt:08x}\t{txt if txt is not None else '?'}{extra}")


if __name__ == "__main__":
    main()
