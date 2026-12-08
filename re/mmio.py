"""Histogram of uncached (KSEG1) and peripheral base addresses loaded by `lui` (offline).

Usage: python -I re/mmio.py [min_count=3]
Prints each 64 KB-aligned base (lui imm in 0xA000..0xBFFF), how many lui sites
use it, and the source files of the functions that do (from functions.tsv).
"""
import bisect
import collections
import csv
import os
import struct
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from fwimage import FirmwareImage  # noqa: E402

FW = os.path.join(os.path.dirname(here), "firmware", "stock", "1.0a208-u.bin")


def main():
    mn = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    fw = FirmwareImage(FW)
    fl = []
    for r in csv.DictReader(open(os.path.join(here, "functions.tsv"), encoding="utf-8"),
                            delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") == "main":
            fl.append((int(r["address"], 16), r["name"], r["src_file"].rsplit("/", 1)[-1]))
    fl.sort()
    starts = [f[0] for f in fl]
    hits = collections.Counter()
    files = collections.defaultdict(collections.Counter)
    for s in fw.segments:
        if not s.flags & 1 or s.vaddr >= 0xBFC00000:
            continue
        n = len(s.data) // 4
        for k, w in enumerate(struct.unpack_from(f"<{n}I", s.data, 0)):
            if w >> 26 == 0x0F and 0xA000 <= (w & 0xFFFF) <= 0xBFFF:
                base = (w & 0xFFFF) << 16
                hits[base] += 1
                i = bisect.bisect_right(starts, s.vaddr + 4 * k) - 1
                files[base][fl[i][2] or fl[i][1]] += 1
    for base, c in sorted(hits.items()):
        if c >= mn:
            top = ", ".join(f"{f}({n})" for f, n in files[base].most_common(5))
            print(f"{base:08x}\t{c}\t{top}")


if __name__ == "__main__":
    main()
