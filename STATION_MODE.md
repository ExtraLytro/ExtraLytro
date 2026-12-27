# Station mode: safety review (2026-12-09)

Station ("sync") mode makes the camera join your home Wi-Fi instead of running its own access
point. This review uses the 1.0a208 decompile (`RfiWifi.c FUN_80333bbc`, `cmd_rfiwifimode`,
`RfiCommCdbCtrl`). The helper is [`extralytro/station.py`](extralytro/station.py), with tests in
`tests/test_station.py`. **Nothing here has run on the camera yet.**

## What can go wrong, and the way back

| Risk | What the firmware does | Way back |
|---|---|---|
| The join fails (wrong password, out of range, no DHCP) | It logs the error and drops the station link. It does **not** fall back to its own access point. The Wi-Fi idle timer then turns Wi-Fi off after a fixed **300 s**. | Over USB: `leave()` (`rfiwifimode share`). Otherwise: wait for Wi-Fi to go off, then use the camera's own Wi-Fi switch or restart it. |
| The camera stays in sync mode | The mode is a RAM variable. No settings key stores it (the firmware has no such key name). | A restart. |
| The new network settings persist | The setters (CTRL 0x08/0x0A/0x0B) write `ManualESSID`, `ManualAuthType` and `ManualAuthToken` to the RAM settings DB. They reach flash when the camera next saves its settings. Only sync mode reads them; share mode uses `ShareMode*`. | `restore()` writes back the values the journal saved. |
| A value the firmware mishandles | The firmware uses them as C strings. `check()` limits them to what the connect code handles: SSID 1–32 bytes; WPA2 password 8–63 characters, or 64 hex digits used as a raw PSK; WEP 5/13 characters or 10/26 hex digits; no control characters. | Never sent. |
| The home password leaks | The camera logs it in clear text to its UART buffer: the setter (`[COMM]: setting Sync mode pass phrase to: <…>`) and the join (`[Wifi] Using WPA2 with passphrase = '…'`). It also keeps it in the settings DB. Any client connected to the camera can read both. | The helper drains the log after setting and redacts the password from what it returns. The camera itself still holds it; `restore()` clears it. |
| Over Wi-Fi, the switch drops our own link | The switch is immediate, so the result can't be seen. | `join()` refuses Wi-Fi unless `allow_wifi=True`. Use USB. |
| `rfiwifimode off` | It turns Wi-Fi off and drops the link. | Not used. It's blocked in ExtraCompanion and logged as risky here. Studio's Console refuses it. |

Nothing in this path writes flash directly or touches calibration or firmware. The worst case
found is that Wi-Fi stays off until a restart.

## The guarded sequence (`station.py`)
1. `check(ssid, auth, password)`: bad details never reach the camera.
2. `configure()`:
   - read the current three keys (`rfisettings Manual`, read-only);
   - write them to a journal file, readable by the owner only;
   - send the new values and read them back;
   - on any mismatch or error, send the old values back and raise.
3. `join()`, over USB:
   - send `rfiwifimode sync`;
   - poll the camera log for `dynamic address assigned: <ip>/<mask>` or one of the failure lines;
   - stop after 150 s (the firmware waits up to about 100 s for DHCP);
   - return the address and the `[Wifi]` lines, with the password removed.
4. `leave()` (`rfiwifimode share`) brings back the camera's own access point.
5. `restore(journal)` puts the old network settings back.

## First hardware test (when the camera is here)
1. Connect over **USB**. Note the battery and that the camera's own Wi-Fi works.
2. Run `configure()` with the home network. Check `rfisettings Manual` by eye.
3. Run `join()`. If it reports an address, ping it from the PC and try `LytroClient(host=<ip>)`
   on the home network. This also tests whether 5678 answers on the station interface, which
   isn't known yet.
4. Run `leave()`, then `restore()`. Restart the camera and check its own Wi-Fi comes back as
   before.
5. Optional, separately: a deliberately wrong password, to watch the failure path and the
   300 s Wi-Fi-off timer.

## Still unknown
- Which mode the camera's own Wi-Fi switch requests. It's expected to be share; the UI's
  caller wasn't traced.
- Whether the command server and events listen on the station interface. The same NetX IP
  instance is used, so probably yes.
- Whether mDNS (`_lytro._tcp`) advertises in station mode, which would let the apps find the
  camera without knowing its address.
