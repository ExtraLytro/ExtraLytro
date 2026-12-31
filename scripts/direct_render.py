"""Render a whole photo at 3x with extralytro.direct (prototype).

    python scripts/direct_render.py <photo.RAW> <out.png> [slope|auto] [sharpen] [cachedir]

sharpen: finishing (0 = none; 0.8 is ExtraStudio's default, 1.2 about the crispness
of Lytro Desktop's own pictures). Needs the ExtraStudio checkout.
"""
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direct_vs_lytro import direct, look, engine, sensor, View, np, Image  # noqa: E402

raw, out = sys.argv[1:3]
slope = sys.argv[3] if len(sys.argv) > 3 else "auto"
sharpen = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
cache = os.path.join(sys.argv[5], os.path.splitext(os.path.basename(raw))[0]) if len(sys.argv) > 5 else None
lf = engine.load(raw, cache_dir=cache)
slope = lf.autofocus() if slope == "auto" else float(slope)
t0 = time.time()
s = direct.collect(*sensor(raw))
t1 = time.time()
plain = lf.render_linear(View(slope=slope))
lin, trust, *_ = direct.render(s, slope, direct.align(plain), parts=True)
t2 = time.time()
img = look.develop(lin, lf.cap.color, lf.exposure, wb=look.white_balance(plain, lf.cap.color))
if sharpen:
    img = direct.finish(img, trust, sharpen)
Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out)
print(f"{out}: {img.shape[1]}x{img.shape[0]}, focus {slope:+.2f}, samples {t1 - t0:.0f} s, render {t2 - t1:.0f} s")
