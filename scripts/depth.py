"""Estimate depth from a light field, optionally fused with a mono depth map.

Decode a raw to a light field, compute a light-field disparity/depth map, and
save it. If you pass a monocular depth map (what Depth Anything v2 or MiDaS
outputs, as .npy or a grayscale image), it is affine-aligned to the light-field
depth so the result is sharp AND on the light field's scale.

    # light-field depth only
    .venv/Scripts/python scripts/depth.py --raw captures/IMG_0001.RAW --out out/

    # fuse with a mono depth you produced separately
    .venv/Scripts/python scripts/depth.py --raw captures/IMG_0001.RAW \
        --mono mono_depth.npy --out out/

Getting the mono depth (separate, needs a model + torch):
    Depth Anything v2 -> save its prediction for the decoded center view as
    mono_depth.npy (same HxW as the light-field maps; it is resized if not).
See FINDINGS.md for the calibration note (scale is relative without it).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from extralytro import rawfmt, decode, depth
from extralytro.decode import GridSpec


def save_gray(arr, path, normalize=True):
    a = arr.astype(np.float64)
    if normalize:
        lo, hi = np.nanpercentile(a, 2), np.nanpercentile(a, 98)
        a = (a - lo) / (hi - lo + 1e-9)
    a = np.clip(a, 0, 1)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    Image.fromarray((a * 255).astype("uint8")).save(path)
    print("wrote", path)


def load_mono(path, shape):
    if path.lower().endswith(".npy"):
        m = np.load(path).astype(np.float64)
    else:
        m = np.asarray(Image.open(path).convert("F"), dtype=np.float64)
    if m.shape != shape:
        m = np.asarray(Image.fromarray(m).resize((shape[1], shape[0])),
                       dtype=np.float64)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--order", default="msb", choices=["msb", "lsb"])
    ap.add_argument("--pitch", type=float, default=10.0)
    ap.add_argument("--oy", type=float, default=0.0)
    ap.add_argument("--ox", type=float, default=0.0)
    ap.add_argument("--samples", type=int, default=9)
    ap.add_argument("--mono", help="monocular depth map (.npy or image)")
    ap.add_argument("--mono-model", choices=["small", "base", "large"],
                    help="run Depth Anything v2 on the centre view instead of "
                         "loading --mono (downloads weights on first use)")
    ap.add_argument("--dmax", type=float, default=4.0, help="disparity search +/-")
    args = ap.parse_args()

    bayer = rawfmt.load_raw(args.raw, order=args.order)
    rgb = decode.demosaic_grbg(bayer)
    ny = int((rgb.shape[0] - args.oy) // args.pitch)
    nx = int((rgb.shape[1] - args.ox) // args.pitch)
    grid = GridSpec(args.pitch, args.oy, args.ox, ny, nx, args.samples)
    L = decode.extract_subapertures(rgb, grid)
    print("light field:", L.shape)

    slopes = np.arange(-args.dmax, args.dmax + 1e-9, 0.5)
    disp, conf = depth.disparity(L, slopes)
    lf_depth = depth.disparity_to_depth(disp)
    save_gray(disp, os.path.join(args.out, "disparity.png"))
    save_gray(conf, os.path.join(args.out, "confidence.png"), normalize=False)
    np.save(os.path.join(args.out, "lf_depth.npy"), lf_depth)

    mono = None
    if args.mono_model:
        from extralytro.monodepth import DepthAnythingV2
        center = decode.center_view(L)
        print(f"running Depth Anything v2 ({args.mono_model})...")
        mono = DepthAnythingV2(size=args.mono_model).predict(center)
        save_gray(mono, os.path.join(args.out, "mono_depth.png"))
    elif args.mono:
        mono = load_mono(args.mono, disp.shape)

    if mono is not None:
        if mono.shape != disp.shape:
            mono = np.asarray(Image.fromarray(mono).resize(
                (disp.shape[1], disp.shape[0])), dtype=np.float32)
        fused, (a, b) = depth.fuse_metric(mono, lf_depth, conf)
        print(f"fused: depth = {a:.4g} * mono + {b:.4g}")
        save_gray(fused, os.path.join(args.out, "fused_depth.png"))
        np.save(os.path.join(args.out, "fused_depth.npy"), fused)


if __name__ == "__main__":
    main()
