"""Station ("sync") mode: have the camera join an existing Wi-Fi network.

What the firmware does (1.0a208, decompiled 2026-12-09, see BRAIN_MAP section 2):

* `rfiwifimode sync` only posts a mode request to the Wi-Fi thread
  (RfiWifi.c FUN_80333bbc). The mode is a RAM variable: no settings key stores
  it, so a restart comes back in the normal state.
* Sync mode reads ManualESSID (default "lytro"), ManualAuthType ("WPA2" or
  "WEP"; anything else means an open network) and ManualAuthToken (WPA2: a
  passphrase, or a raw PSK if exactly 64 characters; WEP: 10/26 hex digits or
  5/13 characters). DHCP unless DHCPEnabled is false. DHCP hostname
  lytro.camera.<serial>.
* If the join or DHCP fails there is **no fallback** to the camera's own access
  point: the thread logs the error, drops the station link and starts the
  Wi-Fi idle timer, which turns Wi-Fi off after a fixed 300 s (FUN_80180da4
  returns 300). Success also starts that timer; a client connecting cancels it.
* The setters for the three keys (CTRL 0x08/0x0A/0x0B, `RfiCommCdbCtrl`) write
  the RAM settings DB. They reach flash only when the camera saves its settings
  (it does so when the UI changes mode). Neither the keys nor the mode affect
  share mode (the camera's own access point).
* The camera logs the network password in clear text to its UART buffer when
  a setter runs and when it joins, and stores it in the settings DB. Anyone
  connected to the camera can read both.

So the guarded path is: over USB (the link survives the switch and the
camera's log shows the result), journal the old values, set the new ones,
check them, and put the old ones back on any failure. `leave()` returns to the
camera's own access point. NEEDS-HW: nothing here has run on the camera yet.
"""
from __future__ import annotations

import json
import os
import re
import string
import time
from dataclasses import dataclass, field

from . import protocol as P

KEYS = ("ManualESSID", "ManualAuthType", "ManualAuthToken")
AUTH_TYPES = ("WPA2", "WEP", "NONE")
SETTERS = {"ManualESSID": P.CTRL_SET_SYNC_SSID,
           "ManualAuthToken": P.CTRL_SET_SYNC_PASS,
           "ManualAuthType": P.CTRL_SET_SYNC_AUTH}
IDLE_OFF_SECONDS = 300          # Wi-Fi turns itself off this long after a failed join
JOIN_TIMEOUT = 150              # association plus DHCP (the firmware waits up to ~100 s for DHCP)

# Camera log lines that end a join attempt (RfiWifi.c strings).
_OK = re.compile(r"\[Wifi\] dynamic address assigned: ([0-9.]+)/([0-9.]+)")
_OK_STATIC = "[Wifi] DHCP client disabled; using manual configuration"
_FAIL = ("[Wifi] unable to get dynamic IP assigned",
         "[Wifi] error getting dynamic address from dhcp client",
         "[Wifi] error enabling DCHP client",
         "[Wifi] failed to initialize module",
         "[Wifi] error setting dummy ip/netmask")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*):\s?(.*?)\s*$")
_PRINTABLE = set(string.printable) - set("\t\n\r\x0b\x0c")
_HEX = set(string.hexdigits)


class StationError(RuntimeError):
    pass


def check(ssid: str, auth: str, secret: str) -> list[str]:
    """Problems with these network details, as the firmware would use them."""
    out = []
    if not (1 <= len(ssid.encode("utf-8")) <= 32):
        out.append("the network name must be 1 to 32 bytes")
    if not set(ssid) <= _PRINTABLE:
        out.append("the network name has control characters")
    if auth not in AUTH_TYPES:
        out.append(f"security must be one of {', '.join(AUTH_TYPES)}")
    if not set(secret) <= _PRINTABLE:
        out.append("the password has control characters")
    if auth == "WPA2":
        if len(secret) == 64:
            if not set(secret) <= _HEX:
                out.append("a 64-character WPA2 key must be hex (it is used as a raw PSK)")
        elif not (8 <= len(secret) <= 63):
            out.append("a WPA2 password must be 8 to 63 characters")
    elif auth == "WEP":
        if len(secret) in (10, 26):
            if not set(secret) <= _HEX:
                out.append("a 10- or 26-character WEP key must be hex")
        elif len(secret) not in (5, 13):
            out.append("a WEP key must be 5 or 13 characters, or 10 or 26 hex digits")
    elif secret:
        out.append("an open network takes no password")
    return out


def redact(text: str, *secrets: str) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "****")
    return text


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return v[1:-1]
    return v


def parse_settings(dump: str) -> dict:
    """`rfisettings Manual` output -> {key: value} for the station keys."""
    out = {}
    for ln in _ANSI.sub("", dump).splitlines():
        m = _LINE.match(ln)
        if m and m.group(1) in KEYS:
            out[m.group(1)] = _unquote(m.group(2))
    return out


def read_current(cam) -> dict:
    """The station keys as the camera has them now (read-only command)."""
    cam.read_uart()                                 # drop older log text
    vals = parse_settings(cam.shell("rfisettings Manual"))
    missing = [k for k in KEYS if k not in vals]
    if missing:
        raise StationError(f"couldn't read {', '.join(missing)} from the camera")
    return vals


def _set(cam, key: str, value: str):
    payload = value.encode("utf-8") + b"\x00"
    cam._transact(P.Message(P.CMD_CTRL, SETTERS[key], payload=payload))


def _write(cam, values: dict):
    for k in KEYS:
        _set(cam, k, values[k])
    cam.read_uart()                 # the setters log the password: don't leave it queued


def write_journal(path: str, serial: str, old: dict):
    """Old values, so they can be put back even after Studio restarts. Holds the
    old password (usually empty); written readable by the owner only."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = {"serial": serial, "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "old": old}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def read_journal(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    old = data.get("old", {})
    if set(old) != set(KEYS) or not all(isinstance(v, str) for v in old.values()):
        raise StationError(f"{path} is not a station-mode journal")
    return data


def configure(cam, ssid: str, auth: str, secret: str, journal: str, serial: str = "") -> dict:
    """Store the network to join. Journals the old values first, checks the new
    ones by reading them back, and puts the old ones back on any failure.
    Doesn't switch modes. Returns the old values."""
    problems = check(ssid, auth, secret)
    if problems:
        raise StationError("; ".join(problems))
    old = read_current(cam)
    write_journal(journal, serial, old)
    new = {"ManualESSID": ssid, "ManualAuthType": auth, "ManualAuthToken": secret}
    try:
        _write(cam, new)
        got = read_current(cam)
        if got != new:
            bad = [k for k in KEYS if got.get(k) != new[k]]
            raise StationError(f"the camera didn't keep {', '.join(bad)}")
    except Exception:
        _write(cam, old)            # if this fails too, the journal still has them
        raise
    return old


def restore(cam, journal: str) -> dict:
    """Put back the values saved by configure(). The journal is kept."""
    old = read_journal(journal)["old"]
    _write(cam, old)
    got = read_current(cam)
    if got != old:
        raise StationError("the camera didn't take the old values back")
    return old


@dataclass
class JoinResult:
    ok: bool
    ip: str = ""
    netmask: str = ""
    log: list[str] = field(default_factory=list)   # [Wifi] lines, passwords removed
    why: str = ""


def _transport(cam) -> str:
    return getattr(cam, "transport", "wifi")


def join(cam, secret: str = "", *, timeout: float = JOIN_TIMEOUT, poll: float = 2.0,
         allow_wifi: bool = False, sleep=time.sleep, clock=time.monotonic) -> JoinResult:
    """Switch to station mode and wait for the camera's log to say how it went.

    Over USB only, unless allow_wifi: over Wi-Fi the switch drops this link, the
    result can't be read, and a failed join leaves the camera's Wi-Fi off after
    300 s (the camera's own Wi-Fi switch or a restart brings it back)."""
    if _transport(cam) != "usb" and not allow_wifi:
        raise StationError("switch to station mode over USB: over Wi-Fi the link drops "
                           "and the result can't be seen")
    cam.read_uart()
    cam.shell("rfiwifimode sync", allow_dangerous=True, read=False)
    if _transport(cam) != "usb":
        return JoinResult(False, why="sent over Wi-Fi; the link has dropped")
    lines: list[str] = []
    end = clock() + timeout
    while clock() < end:
        sleep(poll)
        text = redact(_ANSI.sub("", cam.read_uart()), secret)
        new = [ln.strip() for ln in text.splitlines() if "[Wifi]" in ln]
        lines += new
        for ln in new:
            m = _OK.search(ln)
            if m:
                return JoinResult(True, m.group(1), m.group(2), lines)
            if _OK_STATIC in ln:
                return JoinResult(True, log=lines, why="fixed address (DHCP off)")
            for f in _FAIL:
                if f in ln:
                    return JoinResult(False, log=lines, why=ln)
    return JoinResult(False, log=lines, why=f"no result after {timeout:.0f} s")


def leave(cam):
    """Back to the camera's own access point (share mode)."""
    cam.shell("rfiwifimode share", allow_dangerous=True, read=False)
