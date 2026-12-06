"""List or remove what our tools left in I:\\XLYTRO on the camera.

    python scripts/camclean.py            # list only
    python scripts/camclean.py --delete   # delete the files there, then the folder

Only plain files directly in I:\\XLYTRO are deleted (the folder elmrun.py
uploads to); each one is listed first and checked gone afterwards. Anything
else on the camera is never touched. See camfiles.clean_scratch().
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from extralytro import LytroClient, camfiles  # noqa: E402


def main(argv=None, keepalive=True):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--port", type=int, default=5678)
    ap.add_argument("--delete", action="store_true", help="delete (default: only list)")
    ap.add_argument("--keep-dir", action="store_true", help="leave the empty folder")
    a = ap.parse_args(argv)
    with LytroClient(host=a.address, port=a.port, keepalive=keepalive) as cam:
        cam.unlock()
        entries = camfiles.list_dir(cam)
        if entries is None:
            print(f"{camfiles.SCRATCH}: not there, nothing to do")
            return 0
        for name, size in sorted(entries.items()):
            print(f"  {name:<14} {'<DIR>' if size is None else size}")
        print(f"{camfiles.SCRATCH}: {len(entries)} entries")
        if a.delete:
            for p in camfiles.clean_scratch(cam, remove_dir=not a.keep_dir):
                print("deleted", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
