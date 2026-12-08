"""Decode the camera's compressed RAW transfer (LOAD 0x07, "rawPackedJpegCompressed").

Layout read from RfiRawCompress.c in firmware 1.0a208 (BRAIN_MAP.md section 2):

* The 3280x3280 12-bit RAW (packed 2 samples / 3 bytes) is spread over a
  3360x3312 frame. In raw row r = 2m + h (h = 0/1), sample pair i (samples 2i and
  2i+1) goes to
      frame row    (m % 9) * 184 + m // 9 + h * 1656
      frame column (i % 5) * 336 + i // 5      (sample 2i)
                   ... + 1680                  (sample 2i+1)
  i.e. 9 x 2 row tiles of 184 rows and 5 x 2 column tiles of 336 columns, each
  with a little padding.
* When the frame's value range is >= 512 the camera runs 30 rounds of k-means on
  the 4096-bin histogram, keeps 256 levels and stores each sample as its 8-bit
  code; the levels go in metadata compressionDetails.codes. The code frame is
  then JPEG-encoded (lossy).

NEEDS-HW: the tile geometry and code mapping are from the code; how the 8-bit
code frame sits in the JPEG's channels (and the small-range path, which stores
no codes) still has to be checked against a real transfer.
"""
from __future__ import annotations

import json

import numpy as np

RAW_W = RAW_H = 3280
FRAME_W, FRAME_H = 3360, 3312
COL_TILE, ROW_TILE = 336, 184
COL_TILES, ROW_TILES = 5, 9
HALF_W, HALF_H = FRAME_W // 2, FRAME_H // 2      # 1680, 1656


def _index_maps():
    """Frame (row, col) for every raw sample, as two (3280, 3280) int arrays."""
    r = np.arange(RAW_H)
    m, h = r // 2, r % 2
    frow = (m % ROW_TILES) * ROW_TILE + m // ROW_TILES + h * HALF_H
    c = np.arange(RAW_W)
    i, odd = c // 2, c % 2
    fcol = (i % COL_TILES) * COL_TILE + i // COL_TILES + odd * HALF_W
    return np.broadcast_to(frow[:, None], (RAW_H, RAW_W)), np.broadcast_to(fcol[None, :], (RAW_H, RAW_W))


def pack_frame(raw: np.ndarray) -> np.ndarray:
    """Place a (3280, 3280) sample array into the 3360x3312 frame (camera's layout)."""
    fr, fc = _index_maps()
    out = np.zeros((FRAME_H, FRAME_W), dtype=raw.dtype)
    out[fr, fc] = raw
    return out


def unpack_frame(frame: np.ndarray) -> np.ndarray:
    """Inverse of pack_frame: (3312, 3360) frame -> (3280, 3280) samples."""
    fr, fc = _index_maps()
    return frame[fr, fc]


def codes_to_levels(frame8: np.ndarray, codes) -> np.ndarray:
    """Map 8-bit codes back to 12-bit levels with the metadata codebook."""
    lut = np.asarray(codes, dtype=np.uint16)
    if lut.shape != (256,):
        raise ValueError(f"expected 256 codes, got {lut.shape}")
    return lut[np.clip(frame8, 0, 255).astype(np.uint8)]


def find_compression(meta: dict) -> dict | None:
    """Locate compressionDetails anywhere in the (modified) picture JSON."""
    stack = [meta]
    while stack:
        d = stack.pop()
        if isinstance(d, dict):
            if "compressionDetails" in d:
                return d["compressionDetails"]
            stack.extend(d.values())
        elif isinstance(d, list):
            stack.extend(d)
    return None


def decode(meta_json: bytes, image: bytes) -> np.ndarray:
    """Compressed transfer parts (protocol.parse_compressed_raw) -> (3280, 3280) uint16.

    Needs Pillow for the JPEG. Uses the first channel / luma of the decoded image.
    """
    from io import BytesIO

    from PIL import Image

    meta = json.loads(meta_json.decode("utf-8", "replace"))
    details = find_compression(meta) or {}
    img = Image.open(BytesIO(image))
    a = np.asarray(img.convert("L") if img.mode not in ("L", "I;16") else img)
    if a.shape != (FRAME_H, FRAME_W):
        raise ValueError(f"unexpected frame size {a.shape}, want {(FRAME_H, FRAME_W)}")
    codes = details.get("codes")
    levels = codes_to_levels(a, codes) if codes else a.astype(np.uint16)
    return unpack_frame(levels)
