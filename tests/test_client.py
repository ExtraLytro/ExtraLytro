"""Offline tests: framing/safety unit tests + an end-to-end run against the
fake camera. Run with:  python -I -m pytest tests/ -q   (or plain: python tests/test_client.py)
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extralytro import protocol as P, safety, sha1_hex, LytroClient  # noqa: E402
from tests.fake_camera import FakeCamera  # noqa: E402


def test_frame_roundtrip():
    m = P.exec_cmd("ver")
    raw = m.build(base_msg_len=28)
    assert raw[:4] == (P.SYNC_HEADER).to_bytes(4, "little")
    parsed = P.Message.parse_header(raw)
    assert parsed.cmd_class == P.CMD_CTRL
    assert parsed.cmd_sub == P.CTRL_EXEC_CMD


def test_zoom_extra_param():
    m = P.set_zoom("3.14")
    assert m.extra_params == bytes([P.MANUAL_ZOOM])
    assert m.payload == b"3.14"


def test_read_chunk_encodes_offset_at_byte15():
    # Regression: the camera reads a 4-byte LE file offset at byte 15 of the
    # frame. Omitting it (as upstream lytroctrl did) makes every read return
    # offset 0, so multi-chunk downloads come back as the first chunk repeated.
    import struct
    frame = P.read_chunk(offset=1000000, size=0xFFFF).build(base_msg_len=28)
    assert len(frame) == 28
    assert struct.unpack("<I", frame[15:19])[0] == 1000000
    # default offset is 0
    frame0 = P.read_chunk().build(base_msg_len=28)
    assert struct.unpack("<I", frame0[15:19])[0] == 0


def test_unlock_hash_known_vector():
    # SHA1("ABC please") sanity: stable, non-empty, 40 hex chars
    h = sha1_hex("ABC please")
    assert len(h) == 40 and all(c in "0123456789abcdef" for c in h)


def test_safety_blocks_format():
    assert safety.classify("format I:") == "blocked"
    assert safety.classify("nanderase") == "blocked"
    try:
        safety.check("format I:")
        assert False, "should have raised"
    except safety.BlockedCommand:
        pass
    # explicit override allowed
    assert safety.check("format I:", allow_dangerous=True) == "blocked"


def test_safety_risky_and_ok():
    assert safety.classify("wl 0x80000000 0") == "risky"
    assert safety.classify("ver") == "ok"
    assert safety.classify("rfilua3 print(1)") == "ok"


def test_safety_closes_bypasses():
    for c in ("repeat 1 format I:", "REPEAT 1 format I:", "rfisfc 0x1", "sdread 0 1", "mount 1",
              "mdirect 1", "msextra x", "cmdex x", "rfiinject usb 1 1", "rfiinject"):
        assert safety.classify(c) == "blocked", c
    assert safety.classify("rfiinject button-down 0") == "ok"         # shutter
    assert safety.classify("rfiinject button-down 1") == "risky"      # power
    assert safety.classify("rfilua3 rfi.monitor('format I:')") == "risky"


def test_calibration_blob_is_never_requested():
    from extralytro import capture
    try:
        capture.download_calibration(None, "x")
    except RuntimeError as e:
        assert "crashes" in str(e)
        return
    raise AssertionError("must refuse: it reboots the camera")


def test_end_to_end_fake_camera():
    cam_srv = FakeCamera()
    cam_srv.start()
    time.sleep(0.1)
    with LytroClient(host="127.0.0.1", port=cam_srv.port, keepalive=False) as cam:
        info = cam.info()
        assert info["manufacturer"] == "Lytro"
        assert info["serial"] == "B5000000000"
        assert info["fw_ver"] == "1.0a208"
        cam.unlock()
        assert cam_srv.unlocked, "camera should have seen the unlock hash"
        assert "1.0a208" in cam.shell("ver")
        assert "Lua 5.1" in cam.lua("print(_VERSION)")
    print("end-to-end OK")


def test_commands_done_counts_finished_commands():
    cam_srv = FakeCamera()
    cam_srv.start()
    time.sleep(0.1)
    with LytroClient(host="127.0.0.1", port=cam_srv.port, keepalive=False) as cam:
        cam.unlock()
        n = cam.commands_done()
        assert n == 0                       # the unlock itself doesn't count
        cam.shell("ver", read=False)
        assert cam.wait_command(n, timeout=2)
        assert cam.commands_done() == n + 1
        assert not cam.wait_command(n + 1, timeout=0.3)   # nothing else ran


def _download_via_fake(max_read, read_chunk=None):
    import extralytro.client as C
    blob = bytes(range(256)) * (3 * 1024 * 1024 // 256 + 7)     # ~3 MiB, odd tail
    cam_srv = FakeCamera(max_read=max_read)
    cam_srv.start()
    time.sleep(0.1)
    kw = {} if read_chunk is None else {"read_chunk": read_chunk}
    with LytroClient(host="127.0.0.1", port=cam_srv.port, keepalive=False, **kw) as cam:
        cam_srv._pending_stream = blob
        got = cam._read_stream()
        final = cam.read_chunk
    return blob, got, cam_srv.read_sizes, final, C


def test_downloads_use_1mb_reads_and_never_exceed_4mb():
    blob, got, sizes, final, C = _download_via_fake(None)
    assert got == blob
    assert max(sizes) == C.READ_CHUNK_FAST and len(sizes) == 4
    blob, got, sizes, final, C = _download_via_fake(None, read_chunk=64 << 20)
    assert got == blob and max(sizes) <= C.READ_CHUNK_MAX


def test_download_falls_back_to_64k_when_big_reads_fail():
    blob, got, sizes, final, C = _download_via_fake(C_SAFE := 0xFFFF)
    assert got == blob, "fallback must resume at the same offset"
    assert sizes[0] > C_SAFE and all(s <= C_SAFE for s in sizes[1:])
    assert final == C.READ_CHUNK_SAFE


def test_uart_header_stripped():
    from extralytro.client import strip_uart_header
    assert strip_uart_header(b"\x01\x00\x00\x00@\x96N\x00008.JPG") == b"008.JPG"
    assert strip_uart_header(b"plain text") == b"plain text"


def test_backup_listing_absolute_and_clean():
    """Real fw 1.0a208 output: a firmware log message lands mid-line. The listing
    must use an absolute path and still return every name whole."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts"))
    import backup
    log = "[00000206.782778] \x1b[34m[NetCommFG] IN: opcode=C6, length=1048575\r\n\x1b[m"
    listing = ("\r\n.                      (-)                  <DIR>\r\n"
               "IMG_0008.INF           (-)                    269\r\n"
               "IMG_0" + log + "008.JPG           (-)                2260000\r\n")
    cmds = []

    class Cam:
        def shell(self, c, allow_dangerous=False):
            cmds.append(c)
            return listing

    got = dict(backup.list_folder(Cam(), "100PHOTO"))
    assert got == {"IMG_0008.INF": 269, "IMG_0008.JPG": 2260000}, got
    assert all(c == "dir I:\\DCIM\\100PHOTO" for c in cmds), cmds


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
