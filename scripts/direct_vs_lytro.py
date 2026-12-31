"""Compare extralytro.direct with ExtraStudio's renderers and, where there is one,
Lytro Desktop's own 1080x1080 render of the same photo (see lfp_pairs.py).

    python scripts/direct_vs_lytro.py <photo.RAW> <outdir>

Referee: 10% of the sensor pixels are hidden from the new renderer, then each
picture is asked to predict them. Every picture gets the same help (a blur and a
colour curve fitted on half of the hidden pixels) and is scored on the other
half. The older renderers and Lytro did see those pixels, which only helps them.
Also writes side-by-side crops.
"""
import dataclasses
import glob
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direct_synth import direct, look, View, np   # noqa: E402
from extralytro import pipeline, rawfmt, lfp_meta, calib_refine, darkframe, color  # noqa: E402
from studio import engine  # noqa: E402
from PIL import Image  # noqa: E402

SIZE = 56


def sensor(raw):
    """The same linear Bayer frame and grid the normal decode uses."""
    txt = pipeline.find_txt(raw)
    cal, cc = lfp_meta.parse(txt), lfp_meta.parse_color(txt)
    n = rawfmt.WIDTH * rawfmt.HEIGHT
    b = rawfmt.unpack12(open(raw, "rb").read()[:n * 3 // 2], order="msb")[:n]
    b = b.reshape(rawfmt.HEIGHT, rawfmt.WIDTH).astype(np.float32)
    b, _ = darkframe.prepare(b, cc.black, pipeline.auto_hot_pixels(txt), darkframe.path_for(raw),
                             "msb", pipeline.auto_master(txt))
    g = calib_refine.refine_origin(b, cal.to_gridspec(samples=9), black=cc.black)
    return color.linearize(b, cc), g, cal.bayer


def focus(lf, folder):
    """lf.autofocus(), remembered in `folder`: it takes longer than the render."""
    p = os.path.join(folder, "autofocus.txt")
    if os.path.exists(p):
        return float(open(p).read())
    v = lf.autofocus()
    with open(p, "w") as f:
        f.write(repr(float(v)))
    return v


def tiles(lf, n=4):
    """The most detailed, well separated tiles."""
    g = lf.render_linear(View(slope=lf.autofocus()), even=True).mean(-1)
    e = np.abs(engine._blur(g, 3, 2) - engine._blur(g, 9, 2)) / (g + 0.05 * g.max())
    s = [(e[y:y + SIZE, x:x + SIZE].mean(), y, x) for y in range(16, lf.H - SIZE - 16, 14)
         for x in range(16, lf.W - SIZE - 16, 14)]
    out = []
    for _, y, x in sorted(s, reverse=True):
        if all(max(abs(y - b), abs(x - a)) >= SIZE for b, a in out):
            out.append((y, x))
        if len(out) == n:
            break
    return out


def hp(a):
    a = np.sqrt(np.maximum(a, 0))
    return a - direct._gauss(a, 6)


def corr_shift(a, b):
    """Shift of b relative to a (px) and the correlation peak."""
    w = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    A, B = np.fft.fft2(a * w), np.fft.fft2(b * w)
    c = np.fft.ifft2(A.conj() * B).real / np.sqrt((abs(A) ** 2).mean() * (abs(B) ** 2).mean()) / 1.0
    k = np.unravel_index(np.argmax(c), c.shape)
    return [(i + n // 2) % n - n // 2 for i, n in zip(k, c.shape)], c.max()


def register(lytro, ref):
    """Lytro picture -> lenslet coordinates: (scale px/lenslet, y0, x0)."""
    lum = [np.asarray(Image.open(p).convert("L"), np.float32) / 255 for p in lytro]
    lum = np.mean(lum, 0) ** 2.2
    best = (-1,)
    H, W = ref.shape
    for sc in np.arange(3.0, 3.6, 0.02):
        n = int(round(1080 / sc))
        im = np.asarray(Image.fromarray(lum).resize((n, n), Image.BOX))
        t = np.zeros((max(H, n), max(W, n)), np.float32)
        r = t.copy()
        t[:n, :n], r[:H, :W] = hp(im), hp(ref)
        (dy, dx), c = corr_shift(r, t)
        if c > best[0]:
            best = (c, 1080 / n, dy, dx)
    return best


def score(img, to_px, t, y, x):
    """Held-out error (fraction of brightness). to_px: lenslets -> image px."""
    rng = np.random.default_rng(3)
    fit = rng.random(len(y)) < 0.5
    best = 9
    up = to_px(1.0, 0.0)[0] - to_px(0.0, 0.0)[0]
    for blur in (0, 0.2, 0.35, 0.5):
        im = img if not blur else np.stack([direct._gauss(img[..., c], blur * up) for c in range(3)], -1)
        yy, xx = to_px(y, x)
        p = direct._at(im, yy, xx)
        err = w = 0
        for c in range(3):
            m = t.ch == c
            # local brightness and lens position are free extras for everyone
            F = np.column_stack([np.ones(m.sum()), p[m], p[m] ** 2, p[m, 0] * p[m, 1], p[m, 1] * p[m, 2],
                                 t.dy[m], t.dx[m], (y[m] - y.mean()) / SIZE, (x[m] - x.mean()) / SIZE])
            sw = np.sqrt(t.wt[m])
            k = fit[m]
            co = np.linalg.lstsq(F[k] * sw[k, None], t.val[m][k] * sw[k], rcond=None)[0]
            e = (F[~k] @ co - t.val[m][~k])
            err += (t.wt[m][~k] * e ** 2).sum()
            w += t.wt[m][~k].sum()
        best = min(best, np.sqrt(err / w))
    return best / np.average(t.val, weights=t.wt)


def main():
    raw, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    stem = os.path.splitext(os.path.basename(raw))[0]
    t0 = time.time()
    lf = engine.load(raw, cache_dir=os.path.join(out, "cache", stem))
    bayer, g, pat = sensor(raw)
    s = direct.collect(bayer, g, pat)
    print(f"{stem}: loaded in {time.time() - t0:.0f} s, exposure {lf.exposure:.2f}", flush=True)
    lytro = sorted(glob.glob(raw[:-4] + "_lytro*.jpg"))
    if lytro:
        c, sc, dy, dx = register(lytro, lf.render_linear(View(slope=0.0)).mean(-1))
        print(f"  Lytro render: match {c:.2f}, {sc:.3f} px per lenslet, offset {dy},{dx}")
        slices = [np.asarray(Image.open(p).convert("RGB"), np.float32) / 255 for p in lytro]
    rng = np.random.default_rng(0)
    held = rng.random(len(s.val)) < 0.1
    pick = lambda q, m: direct.Samples(**{f.name: getattr(q, f.name)[m] if isinstance(getattr(q, f.name), np.ndarray)  # noqa: E731,E501
                                          else getattr(q, f.name) for f in dataclasses.fields(q)})
    seen, hid = pick(s, ~held), pick(s, held & (s.val < 0.9))
    grid = lambda up: (lambda a, b: (a * up + (up - 1) / 2, b * up + (up - 1) / 2))  # noqa: E731
    yy, xx = np.mgrid[0:SIZE * 3, 0:SIZE * 3] / 3.0 - 1 / 3
    fine = lambda q: direct._gauss(q, 0.5) - direct._gauss(q, 1.6)      # detail around 1-2x  # noqa: E731
    for n, (ty, tx) in enumerate(tiles(lf, 2)):
        box = (slice(ty, ty + SIZE), slice(tx, tx + SIZE))
        wseen, whid = direct.window(seen, ty, tx, SIZE), direct.window(hid, ty, tx, SIZE)
        at = lambda im, f, u, w: direct._at(im, (ty + dy + SIZE / 2 + u) * sc + (yy - SIZE / 2) * sc * f,  # noqa: E731
                                            (tx + dx + SIZE / 2 + w) * sc + (xx - SIZE / 2) * sc * f)
        # Lytro's sharpest slice here, and the focus of ours that matches it best
        k = int(np.argmax([np.abs(np.diff(direct._gauss(at(q.mean(-1), 1, 0, 0), 0.7), axis=0)).mean() for q in slices]))
        ly = slices[k].mean(-1)
        best = (-1,)
        for sl in np.arange(-0.9, 0.91, 0.1):
            r = lf.develop(direct.enlarge(lf.render_linear(View(slope=sl))[box], 3)).mean(-1)
            mid = lambda q: direct._gauss(q, 1.5) - direct._gauss(q, 6)  # noqa: E731
            q = at(ly, 1, 0, 0)
            (u, w), c = corr_shift(mid(r), mid(q))
            best = max(best, (c, sl, u / 3, w / 3))
        _, sl, u, w = best
        fit = []
        for s2 in np.arange(sl - 0.1, sl + 0.11, 0.05):
            r = direct.render(wseen, s2, lf.render_linear(View(slope=s2))[box], parts=True)[2]
            r = fine(lf.develop(r).mean(-1))[9:-9, 9:-9]
            for du in np.arange(-0.4, 0.41, 0.2):
                for dw in np.arange(-0.4, 0.41, 0.2):
                    q = fine(at(ly, 1, u + du, w + dw))[9:-9, 9:-9]
                    fit.append((np.corrcoef(r.ravel(), q.ravel())[0, 1], s2, u + du, w + dw))
        _, slope, u, w = max(fit)
        v = View(slope=slope)
        plain = lf.render_linear(v)
        t1 = time.time()
        full, _, base, _ = direct.render(wseen, slope, direct.align(plain)[box], parts=True)
        dt = time.time() - t1
        y, x = whid.ly + slope * whid.dy, whid.lx + slope * whid.dx
        m = (y > 4) & (y < SIZE - 5) & (x > 4) & (x < SIZE - 5) & (np.hypot(whid.dy, whid.dx) < 3.5)
        t, y, x = pick(whid, m), y[m], x[m]
        rows = [("1x", plain[box], grid(1)), ("3x", base, grid(3)),
                ("3x+deblur", full, grid(3)),                 ("LYTRO", slices[k], lambda a, b: (((ty + dy + u + a) * sc), ((tx + dx + w + b) * sc)))]
        show = [lf.develop(r[1]) for r in rows[:-1]] + [at(slices[k], 1, u, w)]
        L = fine(show[-1].mean(-1))[9:-9, 9:-9]
        print(f"  tile {n} ({ty},{tx}) focus {slope:+.2f} = Lytro slice {k} [{dt:.1f} s]")
        for (name, im, to), sh in zip(rows, show):
            up = im.shape[0] / SIZE if name != "LYTRO" else 3
            d = sh.mean(-1)
            d = fine(d if up == 3 else direct._at(d, (yy + 0.5) * up - 0.5, (xx + 0.5) * up - 0.5))[9:-9, 9:-9]
            print(f"     {name:14s} hidden-pixel error {100 * score(im, to, t, y, x):6.2f}   fine detail: "
                  f"match with Lytro {np.corrcoef(d.ravel(), L.ravel())[0, 1]:.2f}, strength {d.std() / L.std():.2f}", flush=True)
        row = [np.asarray(Image.fromarray((np.clip(q, 0, 1) * 255).astype(np.uint8)).resize((336, 336), Image.BICUBIC))
               for q in show]
        Image.fromarray(np.concatenate(row, 1)).save(os.path.join(out, f"{stem}_t{n}.png"))


if __name__ == "__main__":
    main()
