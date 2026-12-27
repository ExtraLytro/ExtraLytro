# On-camera Lua API (`rfi.*`) — mapped live

First-gen Lytro F01, firmware 1.0a208. **Lua 5.1.4**, verified on the real unit
via `rfilua3 <chunk>`. This is the camera's built-in scripting
API — enough to write standalone on-camera programs (intervalometer, auto-bracket,
custom capture modes) with no flashing and no exploit. It can't draw on the screen.

## Running Lua
- `rfilua3 <chunk>` — run an inline chunk in the lua thread (what we use remotely).
- `rfilua2 <path>` — run a script file (e.g. in `I:\lua\`).
- `rfilua [<path>]` — Lua console, or run a file.
- `rfiluagui` — meant to run `menu.lua`, but no stock screen accepts it (see below).
- Output from `print()` goes to the UART/monitor stream.
- `LUA_PATH` = `/?.lua;/usr/local/share/lua/5.1/?.lua;...;.../init.lua`.

## Script storage (persistence)
- `rfi.scripts(false)` -> `a:/lua/` — **builtin** scripts (firmware volume).
- `rfi.scripts(true)`  -> `i:/lua/` — **user** scripts (the `I:\` user volume).
  Currently **empty**. Drop a `.lua` here (via `rfi.file.write`, or push the file)
  and run it with `rfilua2 i:/lua/<name>.lua`. This is the persistence path.

## The `rfi` table (top level)
| name | kind | notes |
|---|---|---|
| `rfi.capture` | table | capture flags; it doesn't take pictures (below) |
| `rfi.lens` | table | zoom / focus / info / offset |
| `rfi.settings` | table | setint / setbool / setdouble |
| `rfi.file` | table | open / read / write / close |
| `rfi.input` | table | buttons & events |
| `rfi.inspect` | table | read-only UI state (no drawing) |
| `rfi.uart` | table | read / write / flush |
| `rfi.main` | table | `mlacalibrated()` -> true |
| `rfi.monitor(cmd)` | function | run ANY of the ~300 monitor commands from Lua (verified `rfi.monitor('ver')`) |
| `rfi.scripts(user)` | function | script dir (false=builtin a:/lua, true=user i:/lua) |
| `rfi.dir(path)` | function | directory listing -> Lua table |
| `rfi.sleep(...)` | function | delay |
| `rfi.clock()` | function | uptime seconds (float), e.g. 97.6 |
| `rfi.rtc()` | function | real-time clock -> year, month, day (e.g. 2026, 11, 19) |
| `rfi.bat()` | function | battery CSV: volts,current,charge%,temp,?,uptime (e.g. 3.95,-0.598,89,39.68,...) |

## Sub-namespaces (verified)
- **`rfi.capture`**: `saveraw`, `calibration`, `darkframe`, `getPending`
- **`rfi.lens`**: `zoom`, `focus`, `offset`, `info` — `info()` -> focalLen(mm),
  fNumber, focusPos, zoomPos (live e.g. 7.14, 1.93, -7041.85, 1.11)
- **`rfi.file`**: `open`, `read`, `write`, `close` — file I/O (logging, writing
  scripts/results on-camera)
- **`rfi.input`**: `wait`, `mask`, `unmask`, `clear`, and tables `btn`, `act`
  - `btn` = { POWER=1, PLAY=2, MENU=3, SHUTTER=4 }
  - `act` = { PRESS=0, RELEASE=1 }
- **`rfi.settings`**: `setint`, `setbool`, `setdouble` (set a named setting by type)
- **`rfi.inspect`** (decompiled 2026-12-09): **read-only queries of the UI state; nothing
  draws.** Every one but `dcf` and `modes` takes **no arguments: passing one asserts and
  reboots the camera**.
  - `pending()` → two integers: a pending-capture count and a DCF counter (`RfiDcf`).
  - `crosshairs()` → booleans from the viewfinder's crosshair state (5 pushed, 3 returned).
  - `overlay()` → whether the pull-up menu is up. `drawer()` → whether its drawer is closed.
  - `dcf()` → the number of pictures. `dcf(i)` → 9 values for picture i: two integers (its
    folder and file numbers), five booleans (which of its files exist: kinds 1, 2, 0, 3, 6),
    liked, and one more flag.
  - `modes()` → up to 31 strings: the UI mode history, newest first (raises a Lua error, not
    an assert, if given arguments).
- **`rfi.uart`**: `read`, `write`, `flush`

## Exact signatures (decompiled from RfiLua.c, 2026-12-09)

The firmware builds `rfi` from a Lua chunk embedded in the image (`rfi = {}`,
`rfi.lens.zoom = ___zoom`, …); the C functions are registered by `FUN_8067be74`.
**ASSERT** below means the binding calls `RfiAssertFailed` on a bad argument, which
**reboots the camera**. "error" means an ordinary Lua error the script can `pcall`.

| call | arguments → returns | bad args |
|---|---|---|
| `rfi.monitor(cmd)` | one string; only **queues** the console command and returns nothing at once. **Bypasses safety.py.** | error |
| `rfi.sleep(n)` | one number: sleeps `n+1` OS ticks (rate unknown; the tools measure it against `rfi.clock()`) | error |
| `rfi.clock()` | → uptime in seconds (float) | error if args |
| `rfi.rtc()` | → year, month, day | **ASSERT** if args |
| `rfi.bat()` | → CSV string `volts,current,charge%,temp,…` | |
| `rfi.lens.zoom([pos])` | none → current motor position (int); one number → move there, wait ≤ 3 s, → reached position | **ASSERT** |
| `rfi.lens.focus([pos])` | same as zoom, for focus | **ASSERT** |
| `rfi.lens.info()` | → focal length mm, f-number, focus, zoom (4 floats) | error if args |
| `rfi.lens.offset([x])` | none → lens-mount offset; one number → **writes the calibration** (`RfiCalibrationSetLensMountOffset`) | **ASSERT**. Never call with an argument. |
| `rfi.lens.lambda` | **nil** — named in the Lua chunk, but `___lensgetchartlambda` is never registered | |
| `rfi.capture.saveraw([bool])` | none → flag; bool → set the "save RAW" flag. **Does not take a picture.** | **ASSERT** unless a real boolean |
| `rfi.capture.darkframe([bool])` | same, for the dark-frame flag — the same RfiCapture field (+0xC) as `rfidarkframe N`. While set, every capture keeps the shutter shut (no lens cap) and is tagged `darkFrame: true` (verified by ExtraStudio 2026-12-07) | **ASSERT** |
| `rfi.capture.calibration([bool])` | same, for calibration capture mode (also flips another flag to `not value`) | **ASSERT** |
| `rfi.capture.getPending()` | → number of captures still in the pipeline | error if args |
| `rfi.input.wait([ticks])` | none = wait forever; → `button, 1` for a press / `button, 0` for a release; nothing on timeout | error |
| `rfi.input.mask(id, …)` / `unmask(id, …)` | 1–4 button ids; masked buttons go to the script, not the stock UI | error |
| `rfi.settings.setint/setbool/setdouble(key, v)` | exactly 2 args; writes the settings DB and saves it | error |
| `rfi.file.open(path, mode)` | → handle (light userdata) or nil | error |
| `rfi.file.read(h)` | → up to 1024 bytes, or nil at the end | error |
| `rfi.file.write(h, s)` | → bytes written | error |

**`rfi.argstr`** (string): `rfilua2 <line>` runs the first word of `<line>` as the script
and, before it, executes `rfi.argstr = "<line>"` — the whole line, pasted in with a plain
`%s` (`cmd_rfilua2` → `FUN_8067b928` → `FUN_8067be74`). So scripts can take launch
arguments; the tools read `key=value` words from it (`xly.config`). A quote in the line
would break out of the string, so senders must restrict the characters
(`luatools.launch_command`, ExtraCompanion's `safety.dart`). Not yet seen live.

There is **no capture function**: take a picture with `rfi.monitor("rficapture")`, then poll
`rfi.capture.getPending()`.

## Ready-made tools (`lua/`)
`extralytro/lua/tools/*.lua` + the shared `extralytro/lua/lib/xly.lua`, packed into one file each by
`extralytro/luatools.py`, which also lints them: `rfi.monitor` only with allowlisted literal
commands, never `rfi.lens.offset`, calibration captures or settings writes. Each tool
checks every argument before an asserting call, and restores the focus, flags and button masks
on any exit path. Tested offline under Lua 5.1 against `tests/lua/mock_rfi.lua`.
- `probe` — read-only: tick rate, battery, lens, flags.
- `intervalometer` — `interval`, `count`, `delay`, `min_battery`; MENU stops it.
- `focusbracket` — `positions` (or `count`/`step`), `min_pos`/`max_pos`, `max_span`, `settle`; restores focus.
- `darkframes` — `count`, `delay`; shutter stays shut, no lens cap; restores the flag.
Deploy: `luatools.deploy(cam, "intervalometer", {"count": 30}, run=True)` writes
`I:\LUA\INTERVALOMETER.LUA` and starts it with `rfilua2`. Logs go to `i:/lua/<tool>.log`.

## How scripts are launched ("in the wild")

Stock firmware has **no app-launcher button and no boot autorun** for Lua (checked
the firmware: `init.lua` appears only in `LUA_PATH` for `require`, not as a startup
hook; `rfiluagui` is a monitor command, not bound to a physical button;
`a:/lua/` is empty and the `menu.lua` helpers are nil outside that menu). The
`rfilua*` commands come in over the command channel (USB / Wi-Fi TCP 5678), so
*something* has to send the launch command. Options, honestly:

1. **Companion device on the camera's Wi-Fi (the practical field setup).** The
   camera is its own AP (`lytro.camera.<nnn>`). A phone (ExtraCompanion), a
   Raspberry Pi Zero, or an ESP32 joins it and sends `rfilua2 i:/lua/<name>.lua`
   — at power-on or on a timer. No PC, but one tiny always-on controller.
2. **The launched script then runs standalone and reads the buttons.** Once
   started, a script uses `rfi.input.wait`/`mask` + the `btn` table (SHUTTER,
   MENU, PLAY, POWER) to respond to the physical controls — e.g. launch an
   intervalometer that loops, or a handler that starts a bracket on a long MENU
   press. So "the button" works, but only while a script is already running.
3. **True no-companion standalone needs a firmware mod.** To have a script
   auto-run at power-on (or bind `rfiluagui`/a script to a button combo) with
   *nothing* on the network, you'd add a boot hook to the firmware. This is the
   one capability Lua alone can't give — and the clearest reason to consider the
   custom-firmware path. There is no known way back from a bad flash, though
   (BRAIN_MAP section 4).

So: it does **not** add a UI button today. "In the wild" = camera + a small
companion that fires the one launch command; the script then runs on-camera and
can react to the buttons. Boot-autorun = firmware mod.

## Updatable config & UI (what else we can change)

- **Settings DB — fully readable & writable.** `rfisettings <substr>` prints the
  settings DB; `rfigetsetting <type> <key>` / `rfisetsetting` / `rfiresetsetting`
  read/write/reset any setting (also `rfi.settings.setint/setbool/setdouble` from
  Lua). So camera behaviour (defaults, timeouts, quality, Wi-Fi) is tunable.
- **`rfiidle 0` = disable the idle / auto-power-off timeout** (firmware:
  "Can be used to disable the idle timeout"). This is the fix for the Wi-Fi keeps
  dropping problem — run it after unlock to hold the connection. `rfiidle 1`
  restores auto-off.
- **Custom UI: not on stock firmware.** The firmware holds an example script using
  `rfi.layer.new(a,r,g,b)` / `rfi.layer.fill(screen,a,r,g,b)` / `rfi.layer.size()`
  to draw full-screen colour UI, `rfi.input.mask(btn.PLAY,btn.MENU,btn.POWER,
  btn.SHUTTER)` + an event loop to handle all four buttons. Plus `rfi.inspect`
  (overlay/crosshairs/drawer) for overlays. **Corrected 2026-12-09: a HUD is not possible on
  1.0a208.** `rfi.inspect` only reads UI state. The image contains **no `rfi.layer`
  implementation at all**: no binding name for `new`/`text2`/`hline`/`show` anywhere, while all
  six `___inspect*` names are there. The charge script and `menu.lua` that call it are
  leftovers. ExtraStudio also found (2026-12-07) that `rfiluagui`'s Lua path isn't accepted by
  any stock UI mode. On-camera drawing needs custom firmware that adds the drawing functions.
- **Custom firmware install path:** `I:/FIRMWARE.BIN` + `rfifwup` ("Upgrades from
  a file") — drop a firmware image on the user volume and burn it. There is no signature
  check, but **also no fallback**: the F01 almost certainly has no Recover Area, and the
  bootloader has no alternate image (BRAIN_MAP section 4, 2026-12-09). A bad image is a brick
  unless the mask ROM has a recovery mode. Not a path to take yet.
- Dark frames (`rfidarkframe 1` / `rfi.capture.darkframe(true)`): closed-shutter
  frames at the normal exposure, no lens cap. ExtraStudio uses them in decode
  (smoothed black level + live hot pixels, `extralytro/darkframe.py` there).

Launch model decision (2026-11-19): **a companion PHONE APP** on the camera's
Wi-Fi fires scripts (`rfilua2 i:/lua/<name>.lua`); the script then runs on-camera
and reads the buttons. (ExtraStudio is the separate app repo.)

## What this enables (no flashing)
- **Intervalometer / timelapse**: loop `rfi.sleep` + capture, standalone.
- **Auto-bracketing (HDR / focus stack)**: loop `rfi.settings.set*` / `rfi.lens.focus`
  + capture.
- **Custom capture modes** bound to the physical buttons via `rfi.input`.
- ~~On-screen UI via `rfi.inspect` + `menu.lua`~~: not on stock 1.0a208 (no `rfi.layer`); see above.
- **On-camera logging / results** via `rfi.file`.
- Anything the monitor can do, via `rfi.monitor(cmd)`.

## Not yet exercised (physical actions — do on request)
`rfi.lens.zoom`/`focus` with an argument (moves the optics) and pictures taken from Lua
(`rfi.monitor("rficapture")`). The decompile shows `rfi.capture.saveraw` only sets a flag; it
was wrongly listed here as taking a photo. `scripts/hwcheck.py` step 9 tries them.

_Verified 2026-11-19 over Wi-Fi (`lytro.camera.<nnn>`, 10.100.1.1:5678)._
