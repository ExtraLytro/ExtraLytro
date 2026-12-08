"""List printable C strings in a VA range of the stock image (offline helper).

Usage: python -I re/strings_near.py <start_va> <end_va> [minlen=4]
"""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from fwimage import FirmwareImage  # noqa: E402

FW = os.path.join(os.path.dirname(here), "firmware", "stock", "1.0a208-u.bin")


def main():
    a, b = int(sys.argv[1], 16), int(sys.argv[2], 16)
    minlen = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    fw = FirmwareImage(FW)
    data = fw.read(a, b - a)
    i = 0
    while i < len(data):
        j = i
        while j < len(data) and (32 <= data[j] < 127 or data[j] in (9, 10, 13)):
            j += 1
        if j - i >= minlen and j < len(data) and data[j] == 0:
            print(f"{a + i:08x}  {data[i:j].decode('latin-1')!r}")
            i = j
        i += 1


if __name__ == "__main__":
    main()
