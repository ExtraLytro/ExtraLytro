"""Capture a light field from the camera (or decode an existing .raw), then
write the central view and a small refocus sweep as PNGs.

Live capture (camera on Wi-Fi):
    python scripts/capture_decode.py --capture --out out/

Decode an existing raw you already pulled:
    python scripts/capture_decode.py --raw captures/IMG_0001.RAW --out out/

Grid geometry defaults are placeholders. For real captures, pull the camera
calibration (extralytro.capture.download_calibration) and pass measured
--pitch/--oy/--ox, or decode with PlenoptiCam for best quality. This script is
mainly the plumbing + a quick look; see FINDINGS.md.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from extralytro import rawfmt, decode
from extralytro.decode import GridSpec


def save_png(arr, path):
    a = np.clip(arr, 0, 1) if arr.dtype.kind == "f" else arr
    if a.dtype.kind == "f":
        a = (a * 255).astype("uint8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    Image.fromarray(a).save(path)
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--capture", action="store_true", help="shoot on the camera")
    src.add_argument("--raw", help="decode an existing packed .raw file")
    ap.add_argument("--out", default="out")
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--order", default="msb", choices=["msb", "lsb"])
    ap.add_argument("--pitch", type=float, default=10.0)
    ap.add_argument("--oy", type=float, default=0.0)
    ap.add_argument("--ox", type=float, default=0.0)
    ap.add_argument("--samples", type=int, default=9)
    args = ap.parse_args()

    if args.capture:
        from extralytro import LytroClient
        from extralytro import capture as cap
        with LytroClient(host=args.address) as cam:
            cam.unlock()
            path = cap.capture_and_pull(cam, out_dir=args.out)
            if not path:
                print("Could not auto-identify the new file; use list_dir/"
                      "download_path by hand.")
                return
            print("downloaded", path)
            raw_path = path
    else:
        raw_path = args.raw

    print("loading", raw_path)
    bayer = rawfmt.load_raw(raw_path, order=args.order)
    rgb = decode.demosaic_grbg(bayer)

    ny = int((rgb.shape[0] - args.oy) // args.pitch)
    nx = int((rgb.shape[1] - args.ox) // args.pitch)
    grid = GridSpec(pitch=args.pitch, oy=args.oy, ox=args.ox,
                    ny=ny, nx=nx, samples=args.samples)
    L = decode.extract_subapertures(rgb, grid)
    print("light field:", L.shape)

    save_png(decode.center_view(L), os.path.join(args.out, "center.png"))
    for i, s in enumerate((-1.0, 0.0, 1.0)):
        save_png(decode.refocus(L, s), os.path.join(args.out, f"refocus_{i}.png"))


if __name__ == "__main__":
    main()
