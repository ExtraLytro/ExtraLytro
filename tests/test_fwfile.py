"""Offline tests for extralytro/fwfile.py (the firmware's update-file checks).
The stock-image test skips itself when firmware/stock/1.0a208-u.bin is absent.
Run with: python -I tests/test_fwfile.py
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from extralytro import fwfile  # noqa: E402

STOCK = os.path.join(ROOT, "firmware", "stock", "1.0a208-u.bin")
HDR = {"model": "F01", "version": "test", "make": "x"}


def test_build_round_trips_and_passes():
    payload = bytes(range(256)) * 40
    f = fwfile.build(HDR, payload)
    p = fwfile.parse(f)
    assert p["payload"] == payload and p["header"]["dataOffset"] % 128 == 0
    assert f[-45:-40] == b"sha1-"


def test_each_firmware_check_rejects():
    good = fwfile.build(HDR, b"\xAA" * 1000)

    def resign(b):
        b = b[:-45]
        return b + b"sha1-" + hashlib.sha1(b).hexdigest().encode()

    cases = {
        "checksum": good[:-1] + (b"0" if good[-1:] != b"0" else b"1"),
        "trailer": good[:-45] + b"md5--" + good[-40:],
        "payload flip": good[:300] + bytes([good[300] ^ 1]) + good[301:],
        "no json": b"\x00" * 200,
        "unaligned": resign(good.replace(b'"dataOffset": ', b'"dataOffset": 1', 1)),
        "no model": resign(good.replace(b'"model"', b'"mode_"', 1)),
    }
    for why, data in cases.items():
        assert fwfile.check(data), f"{why} was accepted"
    assert fwfile.check(good) == []


def test_stock_image_passes_the_firmware_checks():
    if not os.path.exists(STOCK):
        print("  (skipped: no stock image)")
        return
    data = open(STOCK, "rb").read()
    assert fwfile.check(data) == []
    p = fwfile.parse(data)
    h = p["header"]
    assert h["model"] == "F01" and h["dataOffset"] == 640 and p["full_burn"] is False
    assert h["dataOffset"] + h["dataSize"] == len(data) - 45 - 64   # 64 bytes of padding
    assert len(p["payload"]) == h["dataSize"]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
