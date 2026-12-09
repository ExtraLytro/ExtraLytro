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


def _payload(media=5, force=0, upgrade=1, recover=False, chunk=0x20000):
    desc = bytearray(0xC0)
    desc[0x04:0x08] = chunk.to_bytes(4, "little")
    desc[0x08:0x0C] = media.to_bytes(4, "little")
    desc[0x1C] = force
    desc[0x3E:0x40] = (0x55AA).to_bytes(2, "little")
    hdr = bytearray(0x600)
    hdr[0x14:0x18] = (0x80000000 if recover else 0).to_bytes(4, "little")
    hdr[0x234] = upgrade
    return bytes(desc + hdr)


def test_risks_flag_each_dangerous_descriptor_field():
    assert fwfile.risks(fwfile.build(HDR, _payload())) == []
    cases = {"not the eMMC": _payload(media=2), "FORCE": _payload(force=1),
             "FULL BURN": _payload(upgrade=0), "Recover Area": _payload(recover=True),
             "multiple of 512": _payload(chunk=1000)}
    for word, payload in cases.items():
        r = fwfile.risks(fwfile.build(HDR, payload))
        assert any(word in x for x in r), (word, r)


def test_stock_image_takes_the_safe_path():
    if not os.path.exists(STOCK):
        print("  (skipped: no stock image)")
        return
    data = open(STOCK, "rb").read()
    d = fwfile.describe_payload(fwfile.parse(data)["payload"])
    assert d["media"] == 5 and d["upgrade"] and not d["recover_area"] and not d["force_recover"]
    assert fwfile.risks(data) == []


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
