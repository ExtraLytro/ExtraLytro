"""Find `li reg, imm` (addiu/ori from $zero) sites for given 16-bit immediates.

Usage: python -I re/findimm.py <imm> [<imm> ...]      (hex or decimal)
Offline helper: prints each site with its containing function from functions.tsv.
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
    want = {int(a, 0) & 0xFFFF for a in sys.argv[1:]}
    fw = FirmwareImage(FW)
    funcs = []
    for r in csv.DictReader(open(os.path.join(here, "functions.tsv"), encoding="utf-8"),
                            delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") == "main":
            funcs.append((int(r["address"], 16), r["name"]))
    funcs.sort()
    starts = [f[0] for f in funcs]
    for s in fw.segments:
        if not s.flags & 1 or s.vaddr >= 0xBFC00000:
            continue
        d = s.data
        for o in range(0, len(d) - 3, 4):
            w = struct.unpack_from("<I", d, o)[0]
            op, rs = w >> 26, (w >> 21) & 31
            if op in (0x09, 0x0D) and rs == 0 and (w & 0xFFFF) in want:
                va = s.vaddr + o
                k = bisect.bisect_right(starts, va) - 1
                fn = funcs[k][1] if k >= 0 else "?"
                print(f"{va:08x}  {'addiu' if op == 9 else 'ori'} ${(w >> 16) & 31}, {w & 0xFFFF:#x}  in {fn}")


if __name__ == "__main__":
    main()
