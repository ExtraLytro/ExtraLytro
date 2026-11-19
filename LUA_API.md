# On-camera Lua API (`rfi.*`) — mapped live

First-gen Lytro F01, firmware 1.0a208. **Lua 5.1.4**, verified on the real unit
(serial A100000000) via `rfilua3 <chunk>`. This is the camera's built-in scripting
API — enough to write standalone on-camera programs (intervalometer, auto-bracket,
custom capture modes, on-screen UI) with no flashing and no exploit.

## Running Lua
- `rfilua3 <chunk>` — run an inline chunk in the lua thread (what we use remotely).
- `rfilua2 <path>` — run a script file (e.g. in `I:\lua\`).
- `rfilua [<path>]` — Lua console, or run a file.
- `rfiluagui` — runs `menu.lua` (the on-camera menu UI).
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
| `rfi.capture` | table | still/raw capture (below) |
| `rfi.lens` | table | zoom / focus / info / offset |
| `rfi.settings` | table | setint / setbool / setdouble |
| `rfi.file` | table | open / read / write / close |
| `rfi.input` | table | buttons & events |
| `rfi.inspect` | table | on-screen overlay / drawing |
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
- **`rfi.inspect`**: `overlay`, `drawer`, `crosshairs`, `modes`, `dcf`, `pending`
  — on-screen drawing / custom UI
- **`rfi.uart`**: `read`, `write`, `flush`

## What this enables (no flashing)
- **Intervalometer / timelapse**: loop `rfi.sleep` + capture, standalone.
- **Auto-bracketing (HDR / focus stack)**: loop `rfi.settings.set*` / `rfi.lens.focus`
  + capture.
- **Custom capture modes** bound to the physical buttons via `rfi.input`.
- **On-screen UI** via `rfi.inspect` + `menu.lua`.
- **On-camera logging / results** via `rfi.file`.
- Anything the monitor can do, via `rfi.monitor(cmd)`.

## Not yet exercised (physical actions — do on request)
`rfi.capture.saveraw` (takes a photo), `rfi.lens.zoom`/`focus` (moves optics).
Mapped and ready; not fired during this read-only mapping pass.

_Verified 2026-11-19 over Wi-Fi (`lytro.camera.<nnn>`, 10.100.1.1:5678)._
