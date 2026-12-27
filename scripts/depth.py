"""Estimate depth from a capture, optionally fused with Depth Anything v2.

    # light-field depth only
    .venv/Scripts/python scripts/depth.py --raw captures/IMG_0024.RAW --out out/

    # fuse with Depth Anything v2 (runs on the colour centre view)
    .venv/Scripts/python scripts/depth.py --raw captures/IMG_0024.RAW --mono-model small --out out/

Uses the full calibrated colour pipeline (pipeline.py) and the sub-pixel
Fourier-shift disparity for the F01's ~1-2 px baseline. Honest expectation: the
light-field depth is reliable mainly at edges / on close-ups; Depth Anything
gives the dense structure and the light field anchors near/far — see FINDINGS.md.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from extralytro import pipeline, decode, depth, color


def save_gray(arr, path, normalize=True):
    a = arr.astype(np.float64)
    if normalize:
        lo, hi = np.nanpercentile(a, 2), np.nanpercentile(a, 98)
        a = (a - lo) / (hi - lo + 1e-9)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    Image.fromarray((np.clip(a, 0, 1) * 255).astype("uint8")).save(path)
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--samples", type=int, default=9)
    ap.add_argument("--dmax", type=float, default=2.0, help="disparity search +/-")
    ap.add_argument("--dstep", type=float, default=0.2)
    ap.add_argument("--mono-model",
                    help="run Depth Anything v2 (small, base or large) and fuse; or your "
                         "own Hugging Face repo or folder, with --allow-custom-model")
    ap.add_argument("--allow-custom-model", action="store_true",
                    help="confirm you trust your own --mono-model: it isn't checked, and a "
                         "malicious model can run code")
    ap.add_argument("--no-refine", action="store_true")
    args = ap.parse_args()
    if (args.mono_model and args.mono_model not in ("small", "base", "large")
            and not args.allow_custom_model):
        ap.error("--mono-model must be small, base or large; your own model also needs "
                 "--allow-custom-model: a malicious model can run code")

    cap = pipeline.load_light_field(args.raw, samples=args.samples,
                                    refine=not args.no_refine)
    L = cap.L
    print("light field:", L.shape)

    slopes = np.arange(-args.dmax, args.dmax + 1e-9, args.dstep)
    disp, conf = depth.disparity_subpixel(L, slopes)
    save_gray(disp, os.path.join(args.out, "disparity.png"))
    save_gray(conf, os.path.join(args.out, "confidence.png"))
    np.save(os.path.join(args.out, "lf_disparity.npy"), disp)

    center = cap.develop(decode.center_view(L))
    save_gray(center @ [0.3, 0.59, 0.11] if center.ndim == 3 else center,
              os.path.join(args.out, "center_gray.png"), normalize=False)

    if args.mono_model:
        from extralytro.monodepth import DepthAnythingV2
        print(f"running mono depth ({args.mono_model})...")
        mono = DepthAnythingV2(size=args.mono_model,
                               allow_custom=args.allow_custom_model).predict(center)
        if mono.shape != disp.shape:
            mono = np.asarray(Image.fromarray(mono).resize(
                (disp.shape[1], disp.shape[0])), dtype=np.float64)
        save_gray(mono, os.path.join(args.out, "mono_depth.png"))
        w = conf.copy()
        w[np.abs(disp) < 0.2] *= 0.2                 # reject sub-noise LF pixels
        fused, (a, b) = depth.fuse_metric(mono, disp.astype(float), w,
                                          conf_thresh=0.25)
        print(f"fused: disparity = {a:.4g} * mono + {b:.4g}")
        save_gray(fused, os.path.join(args.out, "fused_depth.png"))
        np.save(os.path.join(args.out, "fused_depth.npy"), fused)


if __name__ == "__main__":
    main()
