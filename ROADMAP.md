# ExtraLytro — roadmap & ideas

What's worth building next with the access we have (unlocked first-gen Lytro F01).
Detail lives in [LUA_API.md](LUA_API.md) and [FINDINGS.md](FINDINGS.md); current
state in [STATUS.md](STATUS.md). The Studio app is a separate repo
(`F:\ExtraLytroStudio`).

## Done (this project)
- Full control client, byte-exact downloads, resumable backup.
- Calibrated colour decode → refocus → depth → all-in-focus → x2 light-field
  super-resolution (on the 9070XT via DirectML / CUDA / CPU). Output matches/beats
  the camera JPG. **x2 is the keeper**; x4 is "go big" but grainier.
- On-camera Lua API (`rfi.*`) mapped live; firmware extension surface documented.

## Key decision
- **Launch model = companion PHONE APP** on the camera's Wi-Fi. It fires
  `rfilua2 i:/lua/<name>.lua`; the script then runs on-camera and reads the
  buttons (POWER/PLAY/MENU/SHUTTER). No app-launcher in stock UI, no boot autorun.

## Do now — Lua + settings, no flashing, zero brick risk
1. **`rfiidle 0` on connect** — disable the idle/auto-power-off timeout that keeps
   dropping Wi-Fi. Wire into the client right after unlock. (`rfiidle 1` restores.)
2. **Phone app** (separate repo): controller + live-view viewer + script launcher.
3. **On-camera automation scripts** (store in `I:\lua\`): intervalometer/timelapse,
   HDR + focus-stack bracketing (`rfi.lens.focus` + `rfi.settings` + `rfi.capture`),
   motion-triggered capture, **dark-frame subtraction** (`rfi.capture.darkframe`,
   cuts the sensor noise we fight in SR).
4. **Runtime UI / HUD** in Lua (`rfi.layer` draw + `rfi.inspect` overlays +
   `rfi.input` buttons): focus peaking, live histogram, custom capture menu.
5. **Faster transfer** — request bigger chunks per `Read` (not 64 KB); big speedup,
   client-side only.
6. **Persistent Wi-Fi** — try the settings DB (`rfisettings`/`rfisetsetting`) to make
   the camera auto-join a home network (old community TODO), simplifying the app link.

## Research — reboot-safe
7. Map the settings DB fully (what each key does).
8. On-camera dark-frame / flat-field pipeline to feed cleaner raws into decode/SR.
9. Fully RE the `rfi.*` C bindings (exact args/returns per sub-function).

## Bigger — custom firmware (higher risk, real safety net)
Install path: drop `I:/FIRMWARE.BIN`, burn via `rfifwup`. No signature check found;
a **Recover Area** dual-bank fallback exists (RE the trigger + do a stock re-flash
test before trusting it). Only worth it for what Lua can't do alone:
10. **Boot-autorun hook** → truly standalone (power on straight into your program).
11. **Permanent custom UI** (replace stock capture/review screens).
12. New sensor/capture modes; protocol-level transfer speed.

## Honest framing
Items 1–6 add a lot of genuinely new capability with no brick risk and are exactly
what the Studio app orchestrates. Custom firmware (10–12) is only worth it once you
want the camera to boot into your own UI with nothing attached. Resolution ceiling
is the microlens count (~325 px/view); x2 LF-SR is the practical answer, true gains
beyond that need better/learned models, not firmware.

_Last updated 2026-11-20._
