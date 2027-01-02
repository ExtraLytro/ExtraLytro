"""Offline tests for the protocol details read from the 1.0a208 dispatcher
(BRAIN_MAP.md section 2): sub-command values, payload builders and parsers.
Run with: python -I tests/test_protocol_map.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extralytro import protocol as P  # noqa: E402

PID = "sha1-" + "0123456789abcdef" * 2 + "01234567"


def test_removed_guesses_are_gone():
    # lytroctrl's LOAD 0x0A/0x0B and QUERY 0x0A have no handler in the firmware
    for name in ("LOAD_RAW", "LOAD_PHOTO", "QUERY_SETTINGS"):
        assert not hasattr(P, name), name


def test_manual_selectors():
    assert P.MANUAL_ENABLE == 0 and P.MANUAL_PULLUP_MENU == 6
    m = P.set_manual(P.MANUAL_ISO, 400.0)
    frame = m.build(base_msg_len=28)
    assert frame[14] == P.CTRL_MANUAL_CTRL and frame[15] == P.MANUAL_ISO
    assert frame.endswith(b"400.0")
    assert P.set_manual(P.MANUAL_ND, True).payload == b"1"
    try:
        P.set_manual(8, 1)
        assert False
    except ValueError:
        pass


def test_id_builders():
    assert len(PID) == P.SHA1_ID_LEN
    m = P.load_raw_compressed(PID)
    assert (m.cmd_class, m.cmd_sub) == (P.CMD_LOAD, 0x07)
    assert m.payload == PID.encode() + b"\x00"
    b = P.sha1_batch([(PID, P.KIND_RAW), (PID, P.KIND_TXT)])
    assert b.payload == (PID + "1" + PID + "2").encode() + b"\x00"
    assert (len(b.payload) - 1) // 46 == 2       # camera counts strlen / 0x2e
    try:
        P.load_raw_compressed("IMG_0001")
        assert False
    except ValueError:
        pass


def test_parse_photo_list():
    fields = [(0, 0), (1, 0x18), (2, 0x1C), (3, 0x20), (4, 0x24), (5, 0x28),
              (6, 0x2C), (7, 0x30), (8, 0x60), (9, 0x7C)]
    hdr = struct.pack("<III", 1, 0x80, 10) + b"".join(struct.pack("<II", *f) for f in fields)
    assert len(hdr) == 0x5C
    r = bytearray(0x80)
    r[0:5] = b"PHOTO"
    r[8:12] = b"IMG_"
    struct.pack_into("<IIIIIII", r, 0x10, 100, 24, 1, 1, 1, 0, 0)
    struct.pack_into("<f", r, 0x2C, -3.5)
    r[0x30:0x30 + 45] = PID.encode()
    r[0x60:0x60 + 19] = b"2026-11-16T07:00:00"
    struct.pack_into("<I", r, 0x7C, 1)
    (p,) = P.parse_photo_list(hdr + bytes(r))
    assert p["id"] == PID and p["has_raw"] and not p["has_thumb"]
    assert p["path_stem"] == "I:\\DCIM\\100PHOTO\\IMG_0024"
    assert p["last_lambda"] == -3.5 and p["orientation"] == 1


def test_parse_dir_list():
    names = [b"A.TXT\x00", b"LONGNAME.RAW\x00"]
    n = len(names)
    base = 8 + 12 * n
    recs, pool = b"", b""
    for i, nm in enumerate(names):
        recs += struct.pack("<III", 0x20, 100 * (i + 1), base + len(pool))
        pool += nm
    out = P.parse_dir_list(struct.pack("<II", 1, n) + recs + pool)
    assert [e["name"] for e in out] == ["A.TXT", "LONGNAME.RAW"]
    assert out[1]["b"] == 200
    assert P.parse_dir_list(b"") == []


def test_parse_manual_and_clock():
    buf = struct.pack("<IIf", 1, 0, 3.5) + struct.pack("<dd", 400.0, 1 / 250) + struct.pack("<I", 1)
    assert len(buf) == 0x20
    d = P.parse_manual_controls(buf)
    assert d == {"manual": 1, "creative": 0, "zoom": 3.5, "iso": 400.0,
                 "shutter_s": 1 / 250, "nd": 1}
    pay = P.set_time_payload(2026, 12, 8, 23, 59, 30)
    assert len(pay) == 14 and P.parse_clock(pay) == (2026, 12, 8, 23, 59, 30)


def test_parse_compressed_raw():
    meta, img = b'{"representation":"rawPackedJpegCompressed"}', b"\xff\xd8JPEG\xff\xd9"
    m, i = P.parse_compressed_raw(struct.pack("<II", len(meta), len(img)) + meta + img)
    assert (m, i) == (meta, img)
    try:
        P.parse_compressed_raw(struct.pack("<II", 100, 100))
        assert False
    except ValueError:
        pass


def test_wifi_console_safety():
    from extralytro import safety
    assert safety.classify("wifi mfg cont_tx start") == "blocked"
    assert safety.classify("wifi print") == "ok"
    assert safety.classify("wifi sta scan") == "ok"
    assert safety.classify("wifi txpower 20") == "risky"
    assert safety.classify("wifi delete") == "risky"
    assert safety.classify("rfiwifimode") == "ok"
    assert safety.classify("rfiwifimode sync") == "risky"
    try:
        safety.check("wifi mfg setpwr 20")
        assert False
    except safety.BlockedCommand as e:
        assert "wifi mfg" in str(e)


def test_parse_events_stream():
    s = (b"[HeartbeatTick] tick\r\x00[NewPictureAvailable] " + PID.encode() +
         b"\r\n[LikedChanged] " + PID.encode() + b" 1\r[ZoomLevel")
    ev, rest = P.parse_events(s)
    assert ev == [("HeartbeatTick", "tick"), ("NewPictureAvailable", PID),
                  ("LikedChanged", PID + " 1")]
    assert rest == b"[ZoomLevel"
    ev2, rest2 = P.parse_events(rest + b"Changed] 3.5\r")
    assert ev2 == [("ZoomLevelChanged", "3.5")] and rest2 == b""


def test_event_listener_against_local_server():
    import socket
    import threading
    from extralytro.client import iter_events
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        c, _ = srv.accept()
        c.sendall(b"[HeartbeatTick] tick\r\x00[ShutterPressed] \r\x00[Zoom")
        c.sendall(b"LevelChanged] 2.0\r\x00")
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    got = list(iter_events("127.0.0.1", port, timeout=3))
    srv.close()
    assert got == [("ShutterPressed", ""), ("ZoomLevelChanged", "2.0")], got


def test_write_chunk_offset_layout():
    f = P.write_chunk(0x12345678, b"xyz").build(base_msg_len=28)
    assert struct.unpack("<H", f[12:14])[0] == P.CMD_FW_UP
    assert struct.unpack("<I", f[14:18])[0] == 0x12345678
    assert f[28:] == b"xyz"
    o = P.open_for_write(r"I:\X\A.LUA").build(base_msg_len=28)
    assert o[14] == P.LOAD_FILE and o[15] == 1


def test_put_file_native_flow():
    import threading
    from extralytro import camfiles

    class Cam:
        def __init__(self, refuse=False, write_reply=1, short=False):
            self._lock = threading.RLock()
            self.sent, self.file, self.refuse = [], bytearray(), refuse
            self.write_reply, self.short = write_reply, short

        def _send(self, m):
            self.sent.append(m)

        def _recv(self):
            m = self.sent[-1]
            r = P.Message(m.cmd_class, m.cmd_sub)
            if m.cmd_class == P.CMD_LOAD:
                r.length = 0 if self.refuse else len(m.payload)
            elif m.cmd_class == P.CMD_FW_UP:
                off = m.cmd_sub | int.from_bytes(m.extra_params, "little") << 8
                self.file[off:off + len(m.payload)] = m.payload
                r.length = self.write_reply      # the camera answers 1, not the byte count
            else:
                r.length = 0
            return r

        def download_file(self, path):
            self.sent.append(P.content_length())     # leaves the file open, like the camera
            return bytes(self.file[:-1] if self.short else self.file)

    data = bytes(range(256)) * 300
    cam = Cam()
    assert camfiles.put_file_native(cam, r"I:\XLYTRO\T.BIN", data, chunk=10000) == 8
    assert bytes(cam.file) == data and cam.sent[-1].cmd_class == P.CMD_CLR
    for bad in (r"C:\T1CALIB\X.TXT", r"I:\..\X.TXT", r"A:\X.BIN"):
        try:
            camfiles.put_file_native(cam, bad, b"x")
            assert False, bad
        except ValueError:
            pass
    try:
        camfiles.put_file_native(Cam(refuse=True), r"I:\XLYTRO\T.BIN", b"x")
        assert False
    except RuntimeError:
        pass
    for bad_cam in (Cam(write_reply=0), Cam(short=True)):    # refused write, short write
        try:
            camfiles.put_file_native(bad_cam, r"I:\XLYTRO\T.BIN", b"xyz")
            assert False
        except RuntimeError:
            pass
        assert bad_cam.sent[-1].cmd_class == P.CMD_CLR       # never left open


def test_delete_file_closes_the_transfer_first():
    import threading
    from unittest import mock
    from extralytro import camfiles
    path, log = r"I:\XLYTRO\T.BIN", []

    class Cam:
        _lock, there, is_open = threading.RLock(), True, True

        def _send(self, m):
            log.append(m.cmd_class)
            self.is_open = False

        def _recv(self):
            return P.Message(P.CMD_CLR, 0)

        def read_uart(self):
            return ""

        def shell(self, cmd, **k):
            if cmd.startswith("del") and not self.is_open:
                self.there = False
            return "T.BIN  (-)  3\r\n" if self.there else ""

    with mock.patch.object(camfiles.time, "sleep"):
        assert camfiles.delete_file(Cam(), path)
    assert log == [P.CMD_CLR]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
