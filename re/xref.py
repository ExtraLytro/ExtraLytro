"""Find code that builds a given address with lui + addiu/ori (offline helper).

Usage: python -I re/xref.py <va> [<va> ...]
Prints each site and its containing function (functions.tsv).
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


def main():
    targets = [int(a, 16) for a in sys.argv[1:]]
    fw = FirmwareImage(FW)
    fl = []
    for r in csv.DictReader(open(os.path.join(here, "functions.tsv"), encoding="utf-8"),
                            delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") == "main":
            fl.append((int(r["address"], 16), r["name"]))
    fl.sort()
    starts = [f[0] for f in fl]
    for s in fw.segments:
        if not s.flags & 1 or s.vaddr >= 0xBFC00000:
            continue
        n = len(s.data) // 4
        words = struct.unpack_from(f"<{n}I", s.data, 0)
        his = {}                                   # reg -> (hi value, index)
        for k, w in enumerate(words):
            op, rs, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
            if op == 0x0F:
                his[rt] = (imm << 16, k)
                continue
            if op in (0x09, 0x0D) and rs in his and k - his[rs][1] < 24:
                v = his[rs][0] + (imm - 0x10000 if (op == 0x09 and imm & 0x8000) else imm)
                v &= 0xFFFFFFFF
                if v in targets:
                    va = s.vaddr + 4 * k
                    i = bisect.bisect_right(starts, va) - 1
                    print(f"{v:08x}  ref {va:08x}  in {fl[i][1] if i >= 0 else '?'}")


if __name__ == "__main__":
    main()
