"""Decode a capture to a colour centre view and a refocus sweep.

Decode an existing raw (uses the .TXT beside it for calibration + colour):
    .venv/Scripts/python scripts/capture_decode.py --raw captures/IMG_0024.RAW --out out/

Shoot a new one on the camera first, then decode it:
    .venv/Scripts/python scripts/capture_decode.py --capture --out out/

Full calibration (hex grid, origin refinement, BGGR, WB/CCM/gamma) is applied
automatically from the capture metadata — see extralytro/pipeline.py.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from extralytro import pipeline, decode, color


def save(img01, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    Image.fromarray(color.to8(img01)).save(path)
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--capture", action="store_true", help="shoot on the camera")
    src.add_argument("--raw", help="decode an existing .RAW")
    ap.add_argument("--out", default="out")
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--samples", type=int, default=9)
    ap.add_argument("--slopes", default="-2,-1,0,1,2",
                    help="comma-separated refocus slopes")
    ap.add_argument("--no-refine", action="store_true",
                    help="skip grid-origin refinement")
    args = ap.parse_args()

    raw_path = args.raw
    if args.capture:
        from extralytro import LytroClient, capture as cap
        with LytroClient(host=args.address) as cam:
            cam.unlock()
            raw_path = cap.capture_and_pull(cam, out_dir=args.out)
            if not raw_path:
                print("could not auto-identify the new capture; pull it by hand.")
                return
            # also grab its .TXT so calibration/colour are available
            base = os.path.splitext(os.path.basename(raw_path))[0]
            folder = "101PHOTO"
            cap.download_path(cam, f"I:\\DCIM\\{folder}\\{base}.TXT",
                              os.path.splitext(raw_path)[0] + ".TXT")
        print("captured", raw_path)

    cap_result = pipeline.load_light_field(raw_path, samples=args.samples,
                                           refine=not args.no_refine)
    L = cap_result.L
    print("light field:", L.shape, "| colour:", cap_result.has_color)

    save(cap_result.develop(decode.center_view(L), denoise=True),
         os.path.join(args.out, "center.png"))
    slopes = [float(s) for s in args.slopes.split(",")]
    frames = [cap_result.develop(decode.refocus(L, s)) for s in slopes]
    save(np.concatenate(frames, axis=1),
         os.path.join(args.out, "refocus_sweep.png"))


if __name__ == "__main__":
    main()
