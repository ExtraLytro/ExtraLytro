"""Find switch jump tables inside a function of the stock image (offline helper).

Usage: python -I re/jumptables.py <func_va> [max_bytes=8192]

Recognises the GCC MIPS pattern
    [addiu vX, vX, -base]        optional bias (case value of entry 0)
    sltiu vY, vX, N              bound
    beqz  vY, default
    lui   t, hi ; sll vX, vX, 2 ; addiu t, t, lo ; addu ; lw ; jr
and prints each table: case value -> target, plus the first call (jal) made
from each target, which is usually the per-case handler.
"""
import csv
import os
import struct
import sys

import capstone

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from fwimage import FirmwareImage  # noqa: E402

FW = os.path.join(os.path.dirname(here), "firmware", "stock", "1.0a208-u.bin")


def load_names():
    out = {}
    p = os.path.join(here, "functions.tsv")
    for r in csv.DictReader(open(p, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") in ("main", ""):
            out[int(r["address"], 16)] = r["name"]
    return out


def insns(fw, va, n):
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    return list(md.disasm(fw.read(va, n), va))


def find_tables(fw, va, nbytes=8192):
    ins = insns(fw, va, nbytes)
    tables = []
    for k, i in enumerate(ins):
        if i.mnemonic != "jr" or i.op_str == "$ra":
            continue
        win = ins[max(0, k - 14):k]
        hi = lo = bound = bias = None
        for w in win:
            ops = [p.strip() for p in w.op_str.split(",")]
            if w.mnemonic == "lui":
                hi = int(ops[1], 0) << 16
            elif w.mnemonic == "addiu" and hi is not None and len(ops) == 3 and ops[0] == ops[1]:
                lo = int(ops[2], 0)
            elif w.mnemonic == "sltiu":
                bound = int(ops[2], 0)
            elif w.mnemonic == "addiu" and bound is None and len(ops) == 3 and int(ops[2], 0) < 0:
                bias = -int(ops[2], 0)
        if hi is None or lo is None or bound is None:
            continue
        base = (hi + lo) & 0xFFFFFFFF
        entries = [struct.unpack("<I", fw.read(base + 4 * j, 4))[0] for j in range(bound)]
        tables.append((i.address, base, bias or 0, entries))
    return tables


def first_call(fw, va, limit=40):
    for i in insns(fw, va, limit * 4):
        if i.mnemonic == "jal":
            return int(i.op_str, 0)
        if i.mnemonic in ("jr", "j") and i.address != va:
            return None
    return None


def main():
    fw = FirmwareImage(FW)
    names = load_names()
    va = int(sys.argv[1], 16)
    nbytes = int(sys.argv[2]) if len(sys.argv) > 2 else 8192
    for jr, base, bias, entries in find_tables(fw, va, nbytes):
        print(f"table @ {base:08x} (jr @ {jr:08x}), {len(entries)} cases, bias {bias:#x}")
        for j, t in enumerate(entries):
            c = first_call(fw, t)
            cn = f"  call {c:08x} {names.get(c, '')}" if c else ""
            print(f"  case {bias + j:#04x} -> {t:08x}{cn}")


if __name__ == "__main__":
    main()
