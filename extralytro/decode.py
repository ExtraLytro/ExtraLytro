"""Decode a Lytro lenslet frame into sub-aperture views, then refocus.

Pipeline:
    raw 12-bit lenslet image
      -> demosaic (GRBG)                       -> RGB lenslet image
      -> slice on the microlens grid           -> sub-aperture views  L[S,S,Ny,Nx,3]
      -> shift-and-add across views            -> refocused image at a chosen slope

This is a deliberately simple, correct-by-construction decoder for a RECTANGULAR
microlens grid: with an integer pitch it is the exact inverse of the synthetic
light-field builder in the tests, so the whole path is verifiable offline.

Real F01 calibration is hexagonal with a sub-pixel pitch and a small rotation.
For production-grade decoding feed the camera's own white-image calibration to
PlenoptiCam or the MATLAB Light Field Toolbox; `GridSpec` below is where measured
calibration (pitch, offset, rotation, hex) plugs in once pulled off the camera.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np


# ---- demosaic -----------------------------------------------------------

def demosaic_grbg(bayer: np.ndarray) -> np.ndarray:
    """Bilinear demosaic of a GRBG Bayer image -> float RGB in [0,1] range-ish.

    Simple and fast; good enough for sub-aperture extraction. Input is 2-D
    (uint16 or float). Output is (H, W, 3) float32.
    """
    img = bayer.astype(np.float32)
    h, w = img.shape
    # GRBG: row0 = G R G R..., row1 = B G B G...
    R = np.zeros_like(img)
    G = np.zeros_like(img)
    B = np.zeros_like(img)
    # known samples
    G[0::2, 0::2] = img[0::2, 0::2]
    R[0::2, 1::2] = img[0::2, 1::2]
    B[1::2, 0::2] = img[1::2, 0::2]
    G[1::2, 1::2] = img[1::2, 1::2]

    def fill(ch):
        # average of available 4-neighbours where the channel is zero
        s = np.zeros_like(ch)
        n = np.zeros_like(ch)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            sh = np.roll(np.roll(ch, dy, 0), dx, 1)
            m = sh > 0
            s += np.where(m, sh, 0)
            n += m
        filled = np.where(ch > 0, ch, np.divide(s, np.maximum(n, 1)))
        return filled

    R, G, B = fill(R), fill(G), fill(B)
    rgb = np.stack([R, G, B], axis=-1)
    mx = float(rgb.max()) or 1.0
    return (rgb / mx).astype(np.float32)


# ---- microlens grid -----------------------------------------------------

@dataclass
class GridSpec:
    """Rectangular microlens grid. (Hex/rotation go here when calibrated.)"""
    pitch: float          # spacing between microlens centres, in pixels
    oy: float             # y of the first microlens centre
    ox: float             # x of the first microlens centre
    ny: int               # microlenses down
    nx: int               # microlenses across
    samples: int          # angular samples per side (S); views = S x S


def extract_subapertures(img: np.ndarray, grid: GridSpec) -> np.ndarray:
    """Slice an (H,W[,C]) lenslet image into views L[S,S,ny,nx[,C]].

    View (a,b) takes, from under each microlens, the sample offset (a-c, b-c)
    from the microlens centre, where c = S//2. Nearest-sample for an integer
    pitch (exact); set up for bilinear later for sub-pixel calibration.
    """
    S = grid.samples
    c = S // 2
    multichannel = img.ndim == 3
    C = img.shape[2] if multichannel else 1
    work = img if multichannel else img[:, :, None]
    H, W = work.shape[:2]

    iy = (grid.oy + np.arange(grid.ny) * grid.pitch)
    ix = (grid.ox + np.arange(grid.nx) * grid.pitch)
    out = np.zeros((S, S, grid.ny, grid.nx, C), dtype=work.dtype)
    for a in range(S):
        yy = np.rint(iy + (a - c)).astype(int)
        vy = (yy >= 0) & (yy < H)
        for b in range(S):
            xx = np.rint(ix + (b - c)).astype(int)
            vx = (xx >= 0) & (xx < W)
            yk = np.clip(yy, 0, H - 1)
            xk = np.clip(xx, 0, W - 1)
            tile = work[np.ix_(yk, xk)]
            tile[~vy, :, :] = 0
            tile[:, ~vx, :] = 0
            out[a, b] = tile
    return out if multichannel else out[..., 0]


def center_view(L: np.ndarray) -> np.ndarray:
    S = L.shape[0]
    return L[S // 2, S // 2]


def refocus(L: np.ndarray, slope: float) -> np.ndarray:
    """Shift-and-add refocus. slope=0 returns the mean of all views.

    Each view (a,b) is shifted by slope*(a-c, b-c) and averaged. Positive slope
    focuses nearer/farther depending on scene geometry; sweep it for a stack.
    """
    S = L.shape[0]
    c = S // 2
    multichannel = L.ndim == 5
    ny, nx = L.shape[2], L.shape[3]
    acc = np.zeros(L.shape[2:], dtype=np.float64)
    for a in range(S):
        for b in range(S):
            view = L[a, b].astype(np.float64)
            sy = slope * (a - c)
            sx = slope * (b - c)
            acc += _shift(view, sy, sx)
    return (acc / (S * S)).astype(np.float32)


def focal_stack(L: np.ndarray, slopes) -> np.ndarray:
    return np.stack([refocus(L, s) for s in slopes], axis=0)


def _shift(a: np.ndarray, sy: float, sx: float) -> np.ndarray:
    """Integer-rounded roll shift (fast; swap for bilinear if needed)."""
    iy, ix = int(round(sy)), int(round(sx))
    return np.roll(np.roll(a, iy, 0), ix, 1)
