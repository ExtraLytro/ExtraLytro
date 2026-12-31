"""True resolution of extralytro.direct from checkerboard photos (slanted edges).

    python scripts/direct_mtf.py <frame.raw> <cachedir> <outdir> [slope]

Finds straight, slightly tilted black/white edges and measures how much contrast
survives at each fineness. MTF50 / MTF20 = where half / a fifth is left, in line
widths per picture height; the microlens count is ~330. Same method as Liang &
Ramamoorthi 2015, section 7. Works on linear brightness, before any tone curve.
<frame>_metadata.json files (Light Field Toolbox) are converted on the way.
"""
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direct_vs_lytro import direct, engine, sensor, focus, View, np, Image  # noqa: E402
from extralytro import formats  # noqa: E402

HALF = 5.0          # lenslets either side of the edge
LONG = 4.0          # half length along it


def edges(img, up, n=60):
    """Straight, isolated, tilted edges: (y, x, normal angle, contrast), lenslets."""
    d = direct._gauss(img, 0.7 * up)
    gy, gx = np.gradient(d)
    w = 3.0 * up
    J = [direct._gauss(a, w) for a in (gy * gy, gx * gx, gy * gx)]
    coh = np.hypot(J[1] - J[0], 2 * J[2]) / (J[0] + J[1] + 1e-12)
    mag = np.hypot(gy, gx)
    ang = 0.5 * np.arctan2(2 * J[2], J[1] - J[0])            # direction of change
    tilt = np.abs((np.degrees(ang) + 45) % 90 - 45)
    ok = (coh > 0.93) & (tilt > 2) & (tilt < 40)
    b = int(14 * up)
    ok[:b], ok[-b:], ok[:, :b], ok[:, -b:] = False, False, False, False
    m = np.where(ok, mag, 0)
    out = []
    for _ in range(n):
        y, x = np.unravel_index(np.argmax(m), m.shape)
        if m[y, x] < 0.25 * mag.max():
            break
        out.append(((y - (up - 1) / 2) / up, (x - (up - 1) / 2) / up, ang[y, x]))
        r = int(6 * up)
        m[max(0, y - r):y + r, max(0, x - r):x + r] = 0
    return out


def mtf(img, up, e, bins=8):
    """(cycles/lenslet, contrast) across one edge, or None if it isn't clean."""
    y0, x0, a = e
    r = int((HALF + LONG + 1) * up)
    cy, cx = int(round(y0 * up + (up - 1) / 2)), int(round(x0 * up + (up - 1) / 2))
    Y, X = np.mgrid[cy - r:cy + r + 1, cx - r:cx + r + 1]
    v = img[cy - r:cy + r + 1, cx - r:cx + r + 1]
    if v.shape != Y.shape:
        return None
    yy, xx = (Y - (up - 1) / 2) / up - y0, (X - (up - 1) / 2) / up - x0
    best = None
    for da in np.radians(np.arange(-3, 3.1, 0.5)):         # settle the angle: steepest profile
        t = yy * np.sin(a + da) + xx * np.cos(a + da)
        s = -yy * np.cos(a + da) + xx * np.sin(a + da)
        k = (np.abs(t) < HALF) & (np.abs(s) < LONG)
        q = ((t[k] + HALF) * bins).astype(int)
        n = np.bincount(q, minlength=int(2 * HALF * bins))[:int(2 * HALF * bins)]
        esf = np.bincount(q, v[k], len(n))[:len(n)] / np.maximum(n, 1)
        good = n > 0
        esf = np.interp(np.arange(len(n)), np.flatnonzero(good), esf[good])
        err = np.std(v[k] - np.interp((t[k] + HALF) * bins - 0.5, np.arange(len(n)), esf))
        if best is None or err < best[0]:
            best = (err, esf)
    esf = best[1]
    lsf = np.diff(esf)
    lsf = lsf * np.sign(lsf.sum())
    c = int(np.argmax(np.convolve(lsf, np.ones(5), "same")))
    if not 2 * bins < c < len(lsf) - 2 * bins:
        return None
    win = np.clip(1 - np.abs(np.arange(len(lsf)) - c) / (HALF * bins * 0.9), 0, 1) ** 0.5
    F = np.abs(np.fft.rfft(lsf * win, 1024))
    f = np.fft.rfftfreq(1024, 1 / bins)
    # the bins and the derivative blur slightly: undo both
    return f, F / F[0] / np.maximum(np.sinc(f / bins) ** 2, 0.2)


def crossing(f, m, level):
    k = np.flatnonzero(m < level)
    if not len(k) or k[0] == 0:
        return np.nan
    i = k[0]
    return np.interp(level, [m[i], m[i - 1]], [f[i], f[i - 1]])


def main():
    src, cache, out = sys.argv[1:4]
    parts = os.path.normpath(src).split(os.sep)
    name = parts[-3].replace("PlenCal", "").replace("CVPR2013", "") + "_" + os.path.basename(src)[:8]
    work = os.path.join(out, "boards")
    os.makedirs(work, exist_ok=True)
    raw = os.path.join(work, name + ".RAW")
    if not os.path.exists(raw):
        md, pm = [json.load(open(src[:-4] + k)) for k in ("_metadata.json", "_private_metadata.json")]
        json.dump(formats.lfp_to_txt_json(md, pm), open(raw[:-4] + ".TXT", "w"))
        shutil.copyfile(src, raw)
    lf = engine.load(raw, cache_dir=os.path.join(cache, name))
    slope = float(sys.argv[4]) if len(sys.argv) > 4 else focus(lf, os.path.join(cache, name))
    s = direct.collect(*sensor(raw))
    plain = lf.render_linear(View(slope=slope))
    full, trust, base, uneven = direct.render(s, slope, direct.align(plain), parts=True)
    lin = {"1x enlarged": (direct.enlarge(plain, 3), 3), "3x merge": (base, 3), "3x new": (full, 3),
           "3x new, crisp": (direct.finish(full, trust), 3)}
    es = edges(base.mean(-1), 3)
    H = lf.H
    res = {k: [] for k in lin}
    for e in es:
        m = {k: mtf(im.mean(-1), up, e) for k, (im, up) in lin.items()}
        if any(v is None for v in m.values()):
            continue
        for k, v in m.items():
            i = [np.argmin(abs(v[0] - q)) for q in (0.5, 0.75, 1.0)]
            res[k].append([2 * H * crossing(*v, 0.5), 2 * H * crossing(*v, 0.2), *v[1][i], v[1][v[0] < 1].max()])
    print(f"{name} focus {slope:+.2f} unevenness {uneven:.2f}, {len(res['1x enlarged'])} edges, trusted {100 * trust.mean():.0f}%"
          "   (median; contrast at 330 / 495 / 660 lines)")
    for k, v in res.items():
        if v:
            q = np.nanmedian(np.array(v), 0)
            print(f"   {k:15s} MTF50 {q[0]:4.0f}  MTF20 {q[1]:4.0f}   contrast {q[2]:.2f} / {q[3]:.2f} / {q[4]:.2f}   overshoot {q[5]:.2f}")
    np.save(os.path.join(work, name + "_mtf.npy"), {k: np.array(v) for k, v in res.items()}, allow_pickle=True)
    show = np.concatenate([lf.develop(direct.enlarge(plain, 3)), direct.finish(lf.develop(full), trust)], 1)
    Image.fromarray((np.clip(show, 0, 1) * 255).astype(np.uint8)).save(os.path.join(work, name + ".png"))


if __name__ == "__main__":
    main()
