"""Synthetic check of extralytro.direct: simulate the F01 sensor looking at a
known picture, then score every renderer against the truth.

    python scripts/direct_synth.py <slope> [noise]

"gain" is how much of the true contrast survives, "corr" how much of what's in
the picture is true (1 = all). Bands are multiples of the lenslet resolution
(1.0 = 330 lines, 2.0 = 660). Needs the ExtraStudio checkout for its renderers.
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.environ.get("EXTRASTUDIO", os.path.join(os.path.dirname(HERE), "ExtraStudio"))]

import importlib.util  # noqa: E402

import numpy as np  # noqa: E402
from extralytro import decode  # noqa: E402  (ExtraStudio's copy)
from extralytro.decode import GridSpec  # noqa: E402
from extralytro.pipeline import Capture  # noqa: E402
from studio.engine import LightField, View  # noqa: E402


def load(name):
    """This repo's own module, beside ExtraStudio's copy of the package."""
    spec = importlib.util.spec_from_file_location("extralytro." + name,
                                                  os.path.join(HERE, "extralytro", name + ".py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules["extralytro." + name] = m
    spec.loader.exec_module(m)
    return m


direct, look = load("direct"), load("look")
N, FINE = 100, 6


def scene(seed=0):
    """Random texture with detail to 3x the lenslet resolution, FINE px per lenslet."""
    n = (N + 24) * FINE
    rng = np.random.default_rng(seed)
    f = np.hypot(*np.meshgrid(np.fft.fftfreq(n), np.fft.fftfreq(n))) * FINE     # cycles/lenslet
    a = np.fft.fft2(rng.normal(size=(n, n))) / np.maximum(f, 0.03) ** 0.7 * (f < 1.5)
    x = np.fft.ifft2(a).real
    return np.clip(0.4 + 0.12 * x / x.std(), 0.02, 0.95)


def shoot(sc, slope, noise, seed=1):
    """The Bayer frame: every pixel sees a lens-wide disc of the scene."""
    g = GridSpec(pitch=10.02, oy=8.3, ox=8.6, ny=int(N / 0.866), nx=N, samples=9, rotation=0.001,
                 hexgrid=True)
    size = (int(g.oy + g.ny * g.pitch * 0.866 + 8), int(g.ox + g.nx * g.pitch + 12))
    cy, cx, dy, dx, r, _ = direct.nearest_lens(g, size)
    K = np.fft.fft2(np.fft.ifftshift(np.pad(direct.disc_kernel(FINE), [((sc.shape[0] - 9) // 2 + 1,
                    sc.shape[0] - 9 - (sc.shape[0] - 9) // 2 - 1)] * 2)))
    soft = np.fft.ifft2(np.fft.fft2(sc) * K).real
    gy, gx = decode.microlens_centers(g)
    y = (cy - gy.min()) / g.pitch + slope * dy + 12
    x = (cx - gx.min()) / g.pitch + slope * dx + 12
    v = direct._at(soft, y * FINE, x * FINE) * np.clip(1.15 - (r / 5.2) ** 2, 0.03, 1)
    Y, X = np.mgrid[0:size[0], 0:size[1]]
    tint = np.array([[0.75, 1.0], [1.0, 0.6]])[Y % 2, X % 2]           # B G / G R
    v = v * tint
    rng = np.random.default_rng(seed)
    v = np.maximum(v + rng.normal(size=v.shape) * noise * np.sqrt(np.maximum(v, 0) / 0.4 + 0.02), 1e-5)
    return v.astype(np.float32), g


def truth(sc, up, H, W):
    """The scene averaged onto `up` pixels per lenslet, aligned with the renders."""
    # render pixel p is centred on lenslet coordinate (p - (up-1)/2) / up
    yy = 12 * FINE + (np.arange(H) - (up - 1) / 2) / up * FINE
    xx = 12 * FINE + (np.arange(W) - (up - 1) / 2) / up * FINE
    Y, X = np.meshgrid(yy, xx, indexing="ij")
    return direct._at(sc, Y, X)


def score(img, sc, up):
    """(gain, corr) per band, best of a few sub-pixel alignments left to the phase."""
    img = img.mean(-1) if img.ndim == 3 else img
    t = truth(sc, up, *img.shape)
    m = 14 * up
    n = (min(img.shape) - 2 * m) // 2 * 2
    w = np.outer(np.hanning(n), np.hanning(n))
    a, b = [np.fft.fft2((q[m:m + n, m:m + n] - q[m:m + n, m:m + n].mean()) / q[m:m + n, m:m + n].mean() * w)
            for q in (img, t)]
    f = np.hypot(*np.meshgrid(np.fft.fftfreq(n), np.fft.fftfreq(n))) * up * 2     # x lenslet Nyquist
    out = []
    for lo in np.arange(0.25, 2.75, 0.25):
        k = (f >= lo - 0.125) & (f < lo + 0.125)
        if lo > up - 0.1:
            out.append((np.nan, np.nan))
            continue
        c = abs((a[k] * b[k].conj()).sum())
        out.append((c / (abs(b[k]) ** 2).sum(),
                    c / np.sqrt((abs(a[k]) ** 2).sum() * (abs(b[k]) ** 2).sum())))
    return np.array(out)


def main():
    slope = float(sys.argv[1])
    noise = float(sys.argv[2]) if len(sys.argv) > 2 else 0.02
    sc = scene()
    raw, g = shoot(sc, slope, noise)
    rgb = decode.demosaic(raw, "bggr", normalize=False)
    L = decode.extract_subapertures(rgb, g)[1:-1, 1:-1]
    lf = LightField(Capture(L=L, grid=g, calib=None, color=None), despeckled=True)
    v = View(slope=slope)
    plain = lf.render_linear(v)
    s = direct.collect(raw, g)
    full, _, base, _ = direct.render(s, slope, plain, parts=True)
    rows = [("1x now", plain, 1), ("3x direct", base, 3), ("3x + deblur", full, 3)]
    print(f"slope {slope:+.2f} noise {noise}")
    print("  band        " + " ".join(f"{b:5.2f}" for b in np.arange(0.25, 2.75, 0.25)))
    for name, img, up in rows:
        r = score(img, sc, up)
        print(f"  {name:12s}" + " ".join("    -" if np.isnan(x) else f"{x:5.2f}" for x in r[:, 0]) + "  gain")
        print(" " * 14 + " ".join("    -" if np.isnan(x) else f"{x:5.2f}" for x in r[:, 1]) + "  corr", flush=True)


if __name__ == "__main__":
    main()
