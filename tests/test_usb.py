"""Offline tests for the USB client, against a fake SCSI backend that behaves like
the F01 did on hardware (2026-12-06): console replies trail the command, `dir`
lines end in "<DIR>", and Lua output arrives after the monitor prompt.

    python tests/test_usb.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extralytro import capture, safety, station, usb as U, sha1_hex  # noqa: E402

SERIAL = "A100000000"


class FakeBackend:
    """Answers the vendor CDBs the way the camera does."""

    def __init__(self, files=None, lag=2):
        self.files = files or {}
        self.stream = b""
        self.uart = []            # queued console chunks
        self.lag = lag            # empty reads before a reply shows up
        self.sent = []
        self.unlocked = False
        self.ctrl = []            # other control messages: (sub, payload)

    def _info(self):
        b = bytearray(644)
        b[0:11] = b"Lytro, Inc."
        b[256:256 + len(SERIAL)] = SERIAL.encode()
        b[384:391] = b"1.0a208"
        b[512:518] = b"v1.2.2"
        return bytes(b)

    def _queue(self, *chunks):
        self.uart += [b""] * self.lag + [c.encode() for c in chunks]

    def scsi(self, c, direction, data=b"", length=0):
        cls, sub, n = c[0], c[2], c[5]
        if (cls, sub) == (0xC2, 0x00):
            self.stream = self._info()
            return b""
        if (cls, sub) == (0xC2, 0x01):
            self.stream = self.files.get(data.rstrip(b"\0").decode(), b"")
            return b""
        if (cls, sub) == (0xC6, 0x00):
            assert length == 4
            return struct.pack("<I", len(self.stream))
        if (cls, sub) == (0xC4, 0x01):
            if not self.stream:
                return b"\x00"           # what the camera sends for a missing file
            return self.stream[n * U.CHUNK:(n + 1) * U.CHUNK]
        if (cls, sub) == (0xC0, 0xFF):
            cmd = data.rstrip(b"\0").decode()
            self.sent.append(cmd)
            if cmd == sha1_hex(SERIAL + " please"):
                self.unlocked = True
                self._queue("boot log line\r\nMON> ")
            elif cmd.startswith("dir"):
                self._queue("\r\n.      (-)   <DIR>\r\n100PHOTO   (-)   <DIR>\r\n",
                            "IMG_0001.RAW   (-)   16137600\r\n"
                            "IMG_0001.TXT   (-)   12766\r\n\\DCIM\\100PHOTO>")
            elif cmd.startswith("rfilua3"):
                self._queue("MON> ", "Lua 5.1\r\n>")
            else:
                self._queue("ok\r\nMON> ")
            return b""
        if cls == 0xC0:
            self.ctrl.append((sub, data))
            return b""
        if (cls, sub) == (0xC6, 0x02):
            return self.uart.pop(0) if self.uart else b""
        raise AssertionError(f"unexpected CDB {c.hex()}")

    def close(self):
        pass


def _cam(**kw):
    be = FakeBackend(**kw)
    cam = U.LytroUSBClient(be).connect()
    return cam, be


def test_info_and_unlock_drains_boot_log():
    cam, be = _cam()
    assert cam.info()["serial"] == SERIAL
    cam.unlock()
    assert be.unlocked
    assert "boot log" not in cam.shell("rfibat")


def test_download_is_exact_across_chunks():
    blob = os.urandom(3 * U.CHUNK + 123)
    cam, _ = _cam(files={r"I:\X.BIN": blob})
    assert cam.download_file(r"I:\X.BIN") == blob


def test_missing_file_is_empty_not_a_stray_byte():
    cam, _ = _cam()
    assert cam.download_file(r"C:\NOPE.TXT") == b""


def test_download_refuses_files_past_chunk_index_limit():
    cam, be = _cam()
    be.stream = b""
    be.files[r"I:\BIG.BIN"] = b"\0" * (U.MAX_CHUNKS * U.CHUNK + 1)
    try:
        cam.download_file(r"I:\BIG.BIN")
    except IOError:
        return
    raise AssertionError("should refuse files the 1-byte chunk index can't reach")


def test_dir_reads_past_DIR_lines_to_the_prompt():
    cam, _ = _cam()
    out = cam.shell(r"dir I:\DCIM\100PHOTO")
    assert "IMG_0001.TXT" in out, out


def test_lua_output_after_prompt():
    cam, _ = _cam()
    assert "Lua 5.1" in cam.lua("print(_VERSION)")


def test_capture_over_usb_is_refused():
    cam, be = _cam()
    try:
        capture.capture(cam, settle=0)
    except RuntimeError:
        assert be.sent == []
        return
    raise AssertionError("the USB screen ignores the shutter, so this must say so")


def test_station_settings_go_out_as_control_messages():
    cam, be = _cam()
    station._write(cam, {"ManualESSID": "Home", "ManualAuthType": "WPA2",
                         "ManualAuthToken": "correct horse"})
    assert sorted(be.ctrl) == sorted([
        (station.SETTERS["ManualESSID"], b"Home\0"),
        (station.SETTERS["ManualAuthType"], b"WPA2\0"),
        (station.SETTERS["ManualAuthToken"], b"correct horse\0")]), be.ctrl


class _Flaky(FakeBackend):
    """Times out (errno 121) on the next `fails` commands of kind `on`."""
    fails = 0
    on = U.DATA_IN

    def scsi(self, c, direction, data=b"", length=0):
        if self.fails and direction == self.on:
            self.fails -= 1
            raise OSError(121, "SCSI pass-through failed")
        return super().scsi(c, direction, data, length)


def test_read_timeout_is_retried():
    be = _Flaky()
    cam = U.LytroUSBClient(be).connect()
    pause, U.READ_RETRY_PAUSE = U.READ_RETRY_PAUSE, 0
    try:
        be.fails = 1
        assert cam.info()["serial"] == SERIAL
    finally:
        U.READ_RETRY_PAUSE = pause


def test_command_send_timeout_is_not_retried():
    be = _Flaky()
    cam = U.LytroUSBClient(be).connect()
    be.fails, be.on = 1, U.DATA_OUT
    try:
        cam.shell("rficapture", read=False)
    except OSError:
        assert "rficapture" not in be.sent       # sent at most once (here: never)
        return
    raise AssertionError("a failed command send must surface, not be resent")


class _Vanishing(FakeBackend):
    """The handle dies (errno 55) on the next command, like a USB re-enumeration."""
    dead = False

    def scsi(self, c, direction, data=b"", length=0):
        if self.dead:
            raise OSError(55, "SCSI pass-through failed")
        return super().scsi(c, direction, data, length)


def test_lost_handle_reopens_unlocks_and_reports_reset():
    old_be = _Vanishing()
    new_be = FakeBackend()
    cam = U.LytroUSBClient()                         # opened its own backend: the usual case
    cam._backend = old_be
    cam.unlock()
    old_be.dead = True
    real_open = U.open_backend
    U.open_backend = lambda: new_be
    sleep = U.time.sleep
    U.time.sleep = lambda s: None
    try:
        try:
            cam.shell("rfitamron af 900")
            raise AssertionError("expected DeviceReset")
        except U.DeviceReset:
            pass
        assert new_be.unlocked                       # reopened and unlocked again
        assert "rfitamron af 900" not in new_be.sent # the command itself is not resent
        cam.shell("rfibat")                          # and the client works again
        assert new_be.sent[-1] == "rfibat"
    finally:
        U.open_backend = real_open
        U.time.sleep = sleep


def test_lost_handle_on_injected_backend_just_raises():
    be = _Vanishing()
    cam = U.LytroUSBClient(be).connect()
    be.dead = True
    try:
        cam.shell("rfibat")
    except U.DeviceReset:
        raise AssertionError("an injected backend can't be reopened")
    except OSError as e:
        assert e.errno == 55
        return
    raise AssertionError("expected the OSError")


def test_safety_applies_over_usb():
    cam, be = _cam()
    try:
        cam.shell("rfical")
    except safety.BlockedCommand:
        assert "rfical" not in be.sent
        return
    raise AssertionError("rfical must be blocked")


def test_macos_usb_says_use_wifi():
    real = sys.platform
    sys.platform = "darwin"
    try:
        U.open_backend()
        assert False, "should raise"
    except ConnectionError as e:
        assert "Wi-Fi" in str(e) and "macOS" in str(e)
    finally:
        sys.platform = real

if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
