"""Whole-picture check of extralytro.direct against the plain 1x picture and, if
there is one, Lytro Desktop's render.

    python scripts/direct_check.py <photo.RAW> <cachedir> <outdir> [slope]

error: how badly each picture predicts sensor pixels hidden from the new renderer,
       over its 6 most detailed patches (lower is better)
mesh:  strength of the microlens pattern against nearby frequencies (1 = none)
whites: change in blown-out areas, 8-bit levels (0 = still white)
tone:  brightness change over broad areas, 8-bit levels (0 = same as today)
grain: fine texture in the picture's smoothest tenth, in 8-bit levels
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import direct_vs_lytro as D  # noqa: E402
from direct_vs_lytro import direct, engine, sensor, tiles, score, View, np, Image, dataclasses, glob, SIZE  # noqa: E402


def mesh(img, up):
    """Power at the lens lattice's own frequencies / power around them."""
    d = img.mean(-1)
    n = min(d.shape) - 20
    d = d[10:10 + n, 10:10 + n]
    p = np.abs(np.fft.fft2((d - d.mean()) * np.outer(np.hanning(n), np.hanning(n)))) ** 2
    fy, fx = np.fft.fftfreq(n)[:, None] * up, np.fft.fftfreq(n)[None] * up       # cycles per lenslet
    out = []
    for kx, ky in ((1, 1 / np.sqrt(3)), (-1, 1 / np.sqrt(3)), (0, 2 / np.sqrt(3))):
        r = np.hypot(fy - ky, fx - kx)
        out.append(p[r < 0.03].mean() / np.median(p[(r > 0.08) & (r < 0.2)]) * np.log(2))
    return float(np.sqrt(max(out)))


def tone(img, ref):
    """Largest usual brightness change over broad areas (95th percentile), 8-bit levels."""
    d = np.abs(direct._gauss(img.mean(-1) - ref.mean(-1), 8.0))[30:-30, 30:-30]
    return 255 * float(np.quantile(d, 0.95))


def grain(img):
    d = img.mean(-1)
    hi, lo = d - direct._gauss(d, 1.5), direct._gauss(d, 3)
    k = 24
    H, W = [q // k * k for q in d.shape]
    cut = lambda a: a[:H, :W].reshape(H // k, k, W // k, k).swapaxes(1, 2).reshape(-1, k * k)  # noqa: E731
    e = cut(lo).std(1)
    pick = (e <= np.quantile(e, 0.1))
    return 255 * float(np.median(cut(hi)[pick].std(1)))


def main():
    raw, cache, out = sys.argv[1:4]
    stem = os.path.splitext(os.path.basename(raw))[0]
    lf = engine.load(raw, cache_dir=os.path.join(cache, stem))
    auto = D.focus(lf, os.path.join(cache, stem))
    lf.autofocus = lambda: auto                # tiles() asks again
    slope = float(sys.argv[4]) if len(sys.argv) > 4 else auto
    s = direct.collect(*sensor(raw))
    held = np.random.default_rng(0).random(len(s.val)) < 0.1
    pick = lambda m: direct.Samples(**{f.name: getattr(s, f.name)[m] if isinstance(getattr(s, f.name), np.ndarray)  # noqa: E731,E501
                                       else getattr(s, f.name) for f in dataclasses.fields(s)})
    seen, hid = pick(~held), pick(held & (s.val < 0.9) & (np.hypot(s.dy, s.dx) < 3.5))
    plain = lf.render_linear(View(slope=slope))
    y, x = hid.ly + slope * hid.dy, hid.lx + slope * hid.dx
    spots = tiles(lf, 6)
    where = [np.flatnonzero((y > a + 3) & (y < a + SIZE - 3) & (x > b + 3) & (x < b + SIZE - 3)) for a, b in spots]
    g = lambda up: (lambda a, b: (a * up + (up - 1) / 2, b * up + (up - 1) / 2))  # noqa: E731

    def err(img, to):
        e = []
        up = img.shape[0] // plain.shape[0]
        for m, (ty, tx) in zip(where, spots):
            t = direct.Samples(hid.ly[m], hid.lx[m], hid.dy[m], hid.dx[m], hid.val[m], hid.wt[m], hid.ch[m], 0, 0)
            cut = img[ty * up:(ty + SIZE) * up, tx * up:(tx + SIZE) * up]
            e.append(100 * score(cut, to, t, y[m] - ty, x[m] - tx))
        return e
    rows = [("1x now", plain, 1, lf.develop(direct.enlarge(plain, 3)))]
    full, trust, base, uneven = direct.render(seen, slope, direct.align(plain), parts=True)
    dev = lf.develop(full)
    crisp = direct.finish(dev, trust)
    rows += [("3x merge", base, 3, lf.develop(base)), ("3x new", full, 3, dev), ("3x new, crisp", None, 3, crisp)]
    to8 = lambda q: Image.fromarray((np.clip(q, 0, 1) * 255 + .5).astype(np.uint8))  # noqa: E731
    to8(np.concatenate([rows[0][3], crisp], 1)).save(os.path.join(out, f"chk_{stem}.png"))
    ref = None
    print(f"{stem} focus {slope:+.2f}, trusted {100 * trust.mean():.0f}% of the picture, coverage unevenness {uneven:.2f}")
    for name, im, up, dev in rows:
        e = err(im, g(up)) if im is not None else None
        ref = ref or e
        txt = "" if e is None else f"error {np.mean(e):6.2f}  better than 1x on {sum(a < b for a, b in zip(e, ref))}/6"
        white = rows[0][3].min(-1) > 0.98                       # blown out today: must stay white
        sky = f"  whites {255 * (dev - rows[0][3])[white].mean():+5.1f}" if white.mean() > 0.002 else ""
        print(f"   {name:20s} mesh {mesh(dev, 3):6.2f}  grain {grain(dev):5.2f}  tone {tone(dev, rows[0][3]):4.1f}{sky}  {txt}", flush=True)
    for p in sorted(glob.glob(raw[:-4] + "_lytro*.jpg"))[:1]:
        im = np.asarray(Image.open(p).convert("RGB"), np.float32) / 255
        print(f"   {'LYTRO ' + p[-6:-4]:20s} mesh {mesh(im, 3.263):6.2f}  grain {grain(im):5.2f}")


if __name__ == "__main__":
    main()
