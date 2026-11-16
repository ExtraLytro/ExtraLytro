"""Light-field effects from a capture: all-in-focus, wiggle GIF, anaglyph.

    .venv/Scripts/python scripts/effects.py --raw captures/IMG_0024.RAW --out out/

Produces (in --out):
  allinfocus.png   - extended depth of field (near + far both sharp)
  focusdepth.png   - depth-from-focus index (coarse depth, brighter = nearer)
  wiggle.gif       - parallax animation across the sub-aperture views
  anaglyph.png     - red-cyan 3D (view with red-cyan glasses; subtle, best close-up)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from extralytro import pipeline, lffx, color


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--samples", type=int, default=9)
    ap.add_argument("--dmax", type=float, default=2.0)
    ap.add_argument("--dstep", type=float, default=0.25)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    cap = pipeline.load_light_field(args.raw, samples=args.samples)
    L = cap.L
    print("light field:", L.shape)

    # all-in-focus + depth-from-focus
    slopes = np.arange(-args.dmax, args.dmax + 1e-9, args.dstep)
    aif, fidx = lffx.all_in_focus(L, slopes)
    Image.fromarray(color.to8(cap.develop(aif))).save(os.path.join(args.out, "allinfocus.png"))
    fd = (fidx - fidx.min()) / (np.ptp(fidx) + 1e-9)
    Image.fromarray((fd * 255).astype("uint8")).save(os.path.join(args.out, "focusdepth.png"))
    print("wrote allinfocus.png, focusdepth.png")

    # wiggle GIF (shared exposure so brightness is stable across frames)
    frames = [color.to8(cap.develop(f)) for f in lffx.wiggle_frames(L, n=16)]
    gif = [Image.fromarray(f) for f in frames]
    gif[0].save(os.path.join(args.out, "wiggle.gif"), save_all=True,
                append_images=gif[1:], duration=90, loop=0)
    print("wrote wiggle.gif")

    # anaglyph (single views -> denoise chroma)
    Image.fromarray(color.to8(cap.develop(lffx.anaglyph(L), denoise=True))).save(
        os.path.join(args.out, "anaglyph.png"))
    print("wrote anaglyph.png")


if __name__ == "__main__":
    main()
