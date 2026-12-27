"""x2 light-field super-resolution (DistgSSR) -> sharper colour still.

    .venv/Scripts/python scripts/upscale.py --raw captures/IMG_0025.RAW --out out/

Develops the central 5x5 views (the model's sRGB domain, shared exposure),
super-resolves x2 (denoise first), then builds a clean all-in-focus from the
upscaled views and (if the camera .JPG is beside the raw) colour-matches + sharpens
it. Runs on CUDA (NVIDIA) / DirectML (AMD) / CPU via extralytro.device.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image, ImageFile
ImageFile.LOAD_TRUNCATED_IMAGES = True

from extralytro import pipeline, superres, decode, lffx, color
from extralytro.device import get_device, describe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--prefer", default="auto",
                    choices=["auto", "cuda", "directml", "cpu"])
    ap.add_argument("--weights", help="your own DistgSSR weights file (not checked)")
    ap.add_argument("--allow-custom-model", action="store_true",
                    help="confirm you trust --weights: a malicious file can run code")
    args = ap.parse_args()
    if args.weights and not args.allow_custom_model:
        ap.error("--weights also needs --allow-custom-model: a malicious file can run code")
    os.makedirs(args.out, exist_ok=True)

    dev = get_device(args.prefer)
    print("device:", describe(dev))
    cap = pipeline.load_light_field(args.raw)
    L = cap.L
    U, V = L.shape[0], L.shape[1]

    # develop every view with one shared exposure -> sRGB light field (net domain)
    E = color.exposure_for(decode.center_view(L), cap.color) if cap.has_color else None
    devL = np.stack([[cap.develop(L[u, v]) if E is None
                      else color.develop(L[u, v], cap.color, exposure=E)
                      for v in range(V)] for u in range(U)])

    t = time.time()
    Lsr = superres.super_resolve_lf(devL, scale=args.scale, device=dev, denoise=True,
                                    weights=args.weights,
                                    allow_custom=args.allow_custom_model)
    print(f"super-resolved -> {Lsr.shape} in {time.time()-t:.0f}s")

    Image.fromarray(color.to8(decode.center_view(Lsr))).save(
        os.path.join(args.out, "sr_center.png"))

    aif, _ = lffx.all_in_focus(Lsr, np.arange(-2 * args.scale, 2 * args.scale + 1e-9, 0.5))
    aif = color.denoise_chroma(aif)
    enh = color.unsharp_mask(aif, amount=0.8, radius=5)

    jpg_path = os.path.splitext(args.raw)[0] + ".JPG"
    if os.path.exists(jpg_path):
        ref = np.asarray(Image.open(jpg_path).convert("RGB").resize(
            (enh.shape[1], enh.shape[0]), Image.LANCZOS))
        enh = color.unsharp_mask(color.match_reference(aif, ref), 0.8, 5)
        # side-by-side vs the JPG at our size
        Image.fromarray(np.concatenate([color.to8(enh), ref], axis=1)).save(
            os.path.join(args.out, "sr_vs_jpg.png"))
    Image.fromarray(color.to8(enh)).save(os.path.join(args.out, "sr_allinfocus.png"))
    print("wrote sr_center.png, sr_allinfocus.png" +
          (", sr_vs_jpg.png" if os.path.exists(jpg_path) else ""))


if __name__ == "__main__":
    main()
