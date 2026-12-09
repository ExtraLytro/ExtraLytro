"""Station-mode helper against a stub camera (no hardware).
Run with: .venv/Scripts/python tests/test_station.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extralytro import protocol as P, safety, station  # noqa: E402

SUB_KEY = {v: k for k, v in station.SETTERS.items()}


class StubCam:
    """Settings in RAM, a UART log, and the Wi-Fi thread's log lines."""

    def __init__(self, transport="usb", join_lines=None, drop=None):
        self.transport = transport
        self.settings = {"ManualESSID": "lytro", "ManualAuthType": "NONE", "ManualAuthToken": ""}
        self.uart = []
        self.sent = []
        self.join_lines = join_lines or []
        self.drop = drop or set()          # keys the camera "forgets" to store

    def _transact(self, msg):
        key = SUB_KEY[msg.cmd_sub]
        assert msg.cmd_class == P.CMD_CTRL and msg.payload.endswith(b"\x00")
        value = msg.payload[:-1].decode()
        self.sent.append((key, value))
        if key not in self.drop:
            self.settings[key] = value
        self.uart.append(f"[COMM]: setting {key} to: <{value}>")

    def shell(self, cmd, allow_dangerous=False, read=True):
        safety.check(cmd, allow_dangerous=allow_dangerous)
        self.sent.append(cmd)
        if cmd.startswith("rfisettings"):
            out = "\n\n".join(f'\x1b[32m{k}\x1b[0m: "{v}"' for k, v in self.settings.items())
            return out if read else ""
        if cmd == "rfiwifimode sync":
            self.uart += self.join_lines
        return self.read_uart() if read else ""

    def read_uart(self):
        out, self.uart = "\n".join(self.uart), []
        return out


def journal_path(d):
    return os.path.join(d, "station", "A100000000.json")


def test_check_follows_the_firmware_rules():
    assert station.check("Home", "WPA2", "correct horse") == []
    assert station.check("Home", "WPA2", "g" * 64) != []           # 64 chars = raw PSK: hex only
    assert station.check("Home", "WPA2", "ab" * 32) == []
    assert station.check("Home", "WPA2", "short") != []
    assert station.check("Home", "WEP", "0123456789") == []
    assert station.check("Home", "WEP", "abcde") == []
    assert station.check("Home", "NONE", "") == []
    assert station.check("Home", "NONE", "pw") != []
    assert station.check("", "WPA2", "password") != []
    assert station.check("x" * 33, "WPA2", "password") != []
    assert station.check("Home", "WPA3", "password") != []
    assert station.check("Ho\nme", "WPA2", "password") != []


def test_configure_journals_sets_and_verifies():
    cam = StubCam()
    with tempfile.TemporaryDirectory() as d:
        old = station.configure(cam, "Home", "WPA2", "correct horse", journal_path(d), "A100000000")
        assert old == {"ManualESSID": "lytro", "ManualAuthType": "NONE", "ManualAuthToken": ""}
        assert cam.settings == {"ManualESSID": "Home", "ManualAuthType": "WPA2",
                                "ManualAuthToken": "correct horse"}
        assert station.read_journal(journal_path(d))["old"] == old
        assert cam.uart == []                       # the password isn't left in the log queue
        station.restore(cam, journal_path(d))
        assert cam.settings == old


def test_configure_puts_the_old_values_back_when_one_doesnt_stick():
    cam = StubCam(drop={"ManualAuthToken"})
    with tempfile.TemporaryDirectory() as d:
        try:
            station.configure(cam, "Home", "WPA2", "correct horse", journal_path(d))
        except station.StationError as e:
            assert "ManualAuthToken" in str(e)
        else:
            raise AssertionError("accepted a value the camera didn't keep")
        assert cam.settings["ManualESSID"] == "lytro" and cam.settings["ManualAuthType"] == "NONE"


def test_bad_details_never_reach_the_camera():
    cam = StubCam()
    with tempfile.TemporaryDirectory() as d:
        try:
            station.configure(cam, "Home", "WPA2", "short", journal_path(d))
        except station.StationError:
            pass
        assert cam.sent == [] and not os.path.exists(journal_path(d))


def test_join_reports_the_address_and_hides_the_password():
    cam = StubCam(join_lines=[
        "[Wifi] turning wifi on in sync mode",
        "[Wifi] connecting to AP [Home]",
        "[Wifi] Using WPA2 with passphrase = 'correct horse'",
        "[Wifi] dynamic address assigned: 192.168.1.57/255.255.255.0"])
    r = station.join(cam, "correct horse", sleep=lambda s: None)
    assert r.ok and r.ip == "192.168.1.57" and r.netmask == "255.255.255.0"
    assert not any("correct horse" in ln for ln in r.log)
    assert "rfiwifimode sync" in cam.sent


def test_join_reports_a_failure_from_the_log():
    cam = StubCam(join_lines=["[Wifi] connecting to AP [Home]",
                              "[Wifi] unable to get dynamic IP assigned: 1"])
    r = station.join(cam, sleep=lambda s: None)
    assert not r.ok and "unable to get dynamic IP" in r.why


def test_join_times_out():
    cam = StubCam(join_lines=["[Wifi] connecting to AP [Home]"])
    t = [0.0]

    def sleep(s):
        t[0] += s
    r = station.join(cam, timeout=10, poll=2, sleep=sleep, clock=lambda: t[0])
    assert not r.ok and "no result" in r.why


def test_join_refuses_wifi_unless_asked():
    cam = StubCam(transport="wifi")
    try:
        station.join(cam)
    except station.StationError as e:
        assert "USB" in str(e)
    else:
        raise AssertionError("switched over Wi-Fi")
    assert cam.sent == []
    r = station.join(cam, allow_wifi=True)
    assert not r.ok and cam.sent == ["rfiwifimode sync"]


def test_mode_commands_are_classed_risky():
    # the research client logs risky commands loudly; ExtraCompanion refuses them
    for cmd in ("rfiwifimode sync", "rfiwifimode share"):
        assert safety.classify(cmd) == "risky"
    assert safety.classify("rfisettings Manual") == "ok"

if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print(f"all {n} station tests passed")
