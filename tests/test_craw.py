"""Offline tests for extralytro/craw.py (compressed RAW layout). Needs numpy.
Run with: python -I tests/test_craw.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from extralytro import craw  # noqa: E402


def test_layout_is_a_bijection_into_the_frame():
    fr, fc = craw._index_maps()
    flat = fr.astype(np.int64) * craw.FRAME_W + fc
    assert len(np.unique(flat)) == craw.RAW_W * craw.RAW_H
    assert fr.max() < craw.FRAME_H and fc.max() < craw.FRAME_W
    # spot checks against the firmware loop: raw row 0 pair 0 -> (0, 0) and (0, 1680)
    assert (fr[0, 0], fc[0, 0]) == (0, 0) and fc[0, 1] == 1680
    # raw row 1 -> bottom half; raw row 2 (m=1) -> second row tile
    assert fr[1, 0] == 1656 and fr[2, 0] == 184 and fr[18, 0] == 1
    # pair 1 -> second column tile; pair 5 -> next column of tile 0
    assert fc[0, 2] == 336 and fc[0, 10] == 1


def test_pack_unpack_roundtrip():
    rng = np.random.default_rng(1)
    raw = rng.integers(0, 4096, size=(craw.RAW_H, craw.RAW_W), dtype=np.uint16)
    assert np.array_equal(craw.unpack_frame(craw.pack_frame(raw)), raw)


def test_codes_and_metadata_lookup():
    codes = list(range(0, 4096, 16))
    f8 = np.array([[0, 1, 255]], dtype=np.uint8)
    assert craw.codes_to_levels(f8, codes).tolist() == [[0, 16, 4080]]
    meta = {"master": {"picture": {"frameArray": [{"frame": {"metadata": {"image": {
        "representation": "rawPackedJpegCompressed",
        "compressionDetails": {"version": "1.0", "codes": codes}}}}}]}}}
    assert craw.find_compression(meta)["version"] == "1.0"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
