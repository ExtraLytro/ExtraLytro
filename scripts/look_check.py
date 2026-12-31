"""Before/after of extralytro.look on 1x pictures.

    python scripts/look_check.py <photo.RAW> <cachedir> <outdir>

camera/new: contrast and shading with the camera's / the new white balance.
white/black: share of the picture at pure white / black. dark noise: fine grain in
the darkest third (8-bit levels). vs Lytro: average colour difference from Lytro
Desktop's picture, if there is one (blurred, so that focus matters little).
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direct_vs_lytro import direct, look, engine, focus, register, View, np, Image, glob  # noqa: E402

raw, cache, out = sys.argv[1:4]
stem = os.path.splitext(os.path.basename(raw))[0]
folder = os.path.basename(os.path.dirname(raw))
lf = engine.load(raw, cache_dir=os.path.join(cache, stem if folder != "101PHOTO" else "101_" + stem))
lin = lf.render_linear(View(slope=focus(lf, os.path.join(cache, stem if folder != "101PHOTO" else "101_" + stem))))
pics = {"today": lf.develop(lin), "camera": look.develop(lin, lf.cap.color, lf.exposure),
        "new": look.develop(lin, lf.cap.color, lf.exposure, wb=look.white_balance(lin, lf.cap.color))}
soft = lambda a, s: np.stack([direct._gauss(a[..., c], s) for c in range(3)], -1)  # noqa: E731
dark = pics["today"].mean(-1)
dark = direct._gauss(dark, 3) <= np.quantile(direct._gauss(dark, 3), 1 / 3)
lytro = sorted(glob.glob(raw[:-4] + "_lytro*.jpg"))
if lytro:
    _, sc, dy, dx = register(lytro, lf.render_linear(View(slope=0.0)).mean(-1))
    ref = np.mean([np.asarray(Image.open(p).convert("RGB"), np.float32) / 255 for p in lytro], 0)
    yy, xx = np.mgrid[0:lf.H, 0:lf.W].astype(np.float32)
    ref = direct._at(soft(ref, 1.2), (yy + dy + .5) * sc - .5, (xx + dx + .5) * sc - .5)
    ok = ((yy + dy) * sc < 1070) & ((xx + dx) * sc < 1070)
    ok[:8] = ok[:, :8] = False
for name, p in pics.items():
    m = p.mean(-1)
    fine = (m - direct._gauss(m, 1.5))[dark]
    d = f"  vs Lytro {255 * np.abs(soft(p, 4) - soft(ref, 4))[ok].mean():5.1f}" if lytro else ""
    print(f"{folder}/{stem:22s} {name:6s} white {100 * (p.min(-1) > .995).mean():5.1f}%  black {100 * (p.max(-1) < .008).mean():5.1f}%"
          f"  dark noise {255 * np.median(np.abs(fine)) * 1.48:4.1f}{d}")
show = [pics["camera"], pics["new"]] + ([ref] if lytro else [])
Image.fromarray((np.concatenate([np.clip(a[:327, :327], 0, 1) for a in show], 1) * 255 + .5).astype(np.uint8)).save(
    os.path.join(out, f"look_{folder}_{stem}.png"))
