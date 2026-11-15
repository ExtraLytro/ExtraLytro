"""Offline decode tests using a synthetic light field (needs numpy).

Strategy: build known sub-aperture views, paint them into a lenslet image on a
rectangular integer grid, and confirm the decoder recovers the views exactly.
Also round-trip the 12-bit packer and sanity-check demosaic and refocus.

    .venv/Scripts/python -m pytest tests/test_decode.py -q
    .venv/Scripts/python tests/test_decode.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from extralytro import rawfmt
from extralytro import decode
from extralytro.decode import GridSpec


def test_pack_unpack_roundtrip():
    rng = np.random.default_rng(0)
    px = rng.integers(0, 4096, size=4000, dtype=np.uint16)
    for order in ("msb", "lsb"):
        back = rawfmt.unpack12(rawfmt.pack12(px, order=order), order=order)
        assert np.array_equal(px, back[: px.size]), order


def _build_lenslet(L, grid):
    """Inverse of extract_subapertures for an integer-pitch rectangular grid."""
    S = grid.samples
    c = S // 2
    H = int(grid.oy + grid.ny * grid.pitch) + S
    W = int(grid.ox + grid.nx * grid.pitch) + S
    img = np.zeros((H, W), dtype=np.float32)
    iy = (grid.oy + np.arange(grid.ny) * grid.pitch).astype(int)
    ix = (grid.ox + np.arange(grid.nx) * grid.pitch).astype(int)
    for a in range(S):
        for b in range(S):
            yy = iy + (a - c)
            xx = ix + (b - c)
            img[np.ix_(yy, xx)] = L[a, b]
    return img


def test_subaperture_recovery_exact():
    S, ny, nx = 7, 12, 16
    pitch = 10
    rng = np.random.default_rng(1)
    L_true = rng.random((S, S, ny, nx), dtype=np.float32)
    grid = GridSpec(pitch=pitch, oy=20, ox=20, ny=ny, nx=nx, samples=S)
    lenslet = _build_lenslet(L_true, grid)
    L = decode.extract_subapertures(lenslet, grid)
    assert L.shape == (S, S, ny, nx)
    assert np.allclose(L, L_true), "views not recovered exactly"


def test_refocus_zero_is_mean():
    S, ny, nx = 5, 8, 8
    rng = np.random.default_rng(2)
    L = rng.random((S, S, ny, nx), dtype=np.float32)
    r0 = decode.refocus(L, 0.0)
    assert np.allclose(r0, L.reshape(S * S, ny, nx).mean(0), atol=1e-5)


def test_refocus_sharpens_matching_disparity():
    # A single bright point that sits at a disparity matching slope=+1 across
    # views should refocus to a sharper (higher-peak) spot at that slope.
    S, ny, nx = 7, 40, 40
    c = S // 2
    L = np.zeros((S, S, ny, nx), dtype=np.float32)
    py, px = 20, 20
    for a in range(S):
        for b in range(S):
            yy = py + (a - c)
            xx = px + (b - c)
            if 0 <= yy < ny and 0 <= xx < nx:
                L[a, b, yy, xx] = 1.0
    # the matching slope has one sign under this shift convention; check the
    # best of +/-1 sharpens strongly vs slope 0 (which smears the moving point)
    peak_match = max(decode.refocus(L, -1.0).max(), decode.refocus(L, 1.0).max())
    peak_zero = decode.refocus(L, 0.0).max()
    assert peak_match > peak_zero * 10, (peak_match, peak_zero)


def test_demosaic_shape_and_range():
    bayer = (np.random.default_rng(3).random((32, 32)) * 4095).astype(np.uint16)
    rgb = decode.demosaic_grbg(bayer)
    assert rgb.shape == (32, 32, 3)
    assert 0.0 <= float(rgb.min()) and float(rgb.max()) <= 1.0


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "decode tests passed")
