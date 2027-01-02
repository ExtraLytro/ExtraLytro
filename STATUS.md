# ExtraLytro — status & resume guide

_Last updated: 2026-12-26 (first alpha prep)._

One-stop "where are we / how to continue" doc. The firmware and wire-protocol map is in
[BRAIN_MAP.md](BRAIN_MAP.md), the on-camera Lua API in [LUA_API.md](LUA_API.md), the
ranked next steps in [ROADMAP.md](ROADMAP.md), older hardware notes in
[FINDINGS.md](FINDINGS.md), and code layout in [docs/DEVELOPING.md](docs/DEVELOPING.md).
The desktop app is **ExtraStudio** (its own repo), the phone app **ExtraCompanion**
(also its own); both carry their own copy of the `extralytro` package.

## TL;DR

An unlocked first-gen Lytro (model F01, stick camera, **stock firmware 1.0a208**) is
fully driveable over Wi-Fi **and USB**: unlock, run console commands and Lua, browse,
download, delete, back up, and run our own native code from RAM. Captures decode into a
calibrated colour light field with refocus, depth, all-in-focus and x2 AI upscaling that
matches or beats the camera's JPG. The firmware's wire protocol, command tables, boot
chain, update package and on-device flasher are mapped from the image. Nothing has been
flashed; every experiment so far is undone by a reboot.

## What works (verified on the test camera, fw 1.0a208)

- **Control** — `extralytro/client.py`: unlock (SHA1(serial+" please")), monitor
  console, inline Lua (`rfilua3`), file download, keep-alive, `rfiidle 0/1` (idle
  power-off off/on), clock (`rfigettimestamp`/`rfisettimestamp`), battery (`rfibat`).
- **Transfer.** Wi-Fi: byte-exact (the `Read` command needs a 4-byte LE offset at frame
  byte 15 — upstream lytroctrl omitted it). Read size matters: 64 KB = 0.5 MB/s,
  1 MB = 1.5 MB/s, 4 MB cap; **one 16 MB read hangs the camera's network** until a
  power cycle. **USB** (verified in ExtraStudio 2026-12-06): the camera's virtual CD drive
  takes the vendor SCSI commands through ordinary pass-through, no driver, no admin —
  info, unlock, console, Lua, photo list, downloads at 7.3 MB/s. One USB download is
  capped at 16 MiB (one-byte chunk index).
- **Backup** — `scripts/backup.py`, resumable. Complete in `backups/<camera>/`
  (1.1 GB, 525 files, `SHA256SUMS.txt`): every capture, every `I:\` log, and the 47
  `A:`/`B:`/`C:` system files that exist on this unit, including **the per-unit
  calibration** (`C:/T1CALIB` white image + MLA calibration, `C:/T2CALIB` hot pixels,
  `B:/T2CALIB/BIPOS.BIN`, `C:/L50CALIB`, `C:/DEVICES/*.TXT`). Storage is a Samsung 8 GB
  eMMC. The camera-wide `calibration.bin` request **crashes the firmware** (it tries to
  create a file on `C:\`); the code refuses to send it.
- **Decode** — `extralytro/pipeline.py`: raw + `.TXT` → calibrated colour light field
  (unpack, metadata calibration, FFT origin refinement, BGGR demosaic, camera WB/CCM/gamma,
  sub-aperture slicing).
- **Effects** — refocus, depth (Depth Anything v2 fused with LF disparity), all-in-focus,
  wiggle GIF, anaglyph (`scripts/capture_decode.py`, `depth.py`, `effects.py`).
- **Upscaling** — `scripts/upscale.py`: x2/x4 light-field SR with DistgSSR on CUDA,
  DirectML (9070 XT, `.venv-dml`) or CPU. x2 is the keeper.
- **Native code on stock firmware** — `fc` runs a function, `wl` writes memory:
  `scripts/ramrun.py` ran a hello-world from a heap block (2026-12-06), and
  `scripts/elmrun.py` + `cfw/` load relocatable modules from files on the camera.
  A reboot undoes all of it.
- **ExtraStudio on hardware** (2026-12-08): auto-rotate, exposure compensation
  (`rfievcomp`), auto bracketing, delete-from-camera, and the reused-name Library fix.
- **Wi-Fi checks on the camera** (2027-01-01, fw 1.0a208):
  - **File upload** (`camfiles.put_file_native`): 77 KB in 1.8 s, read back identical.
  - **Push events** on TCP 5677 (`client.iter_events`): a shutter press, then the new
    picture's id 2.4–3.1 s later, 5 of 5, next to an open command link.
  - **Compressed RAW** (`capture.download_raw_compressed` + `craw.py`): 4.6 MB in 8 s
    against 16.1 MB in 18 s, mean error 11 of 4095. One picture.
  - **Native photo and folder lists** read correctly.
  - **Second command port 5679** answers while 5678 is open. Two transfers at once: untested.
  - **Closing the event connection drops the command link** within 0.2 s, 3 of 3 tries.

## Mapped from the firmware, not yet tried on the camera

All in [BRAIN_MAP.md](BRAIN_MAP.md); code is in the client, waiting for hardware.

- **UDP live view** on 224.0.0.100:10101: works in ExtraStudio, not run from this client.
- **Station mode** — `ManualESSID`/`ManualAuthType`/`ManualAuthToken` then
  `rfiwifimode sync` makes the camera join a router. Safety review and guarded helper:
  [STATION_MODE.md](STATION_MODE.md), `extralytro/station.py` (USB only; a failed join turns
  Wi-Fi off after 300 s; a restart clears the mode).
- **Launch settings** — `rfilua2 <path> k=v …` sets `rfi.argstr` before the script runs, so the
  tools take settings at launch. ExtraCompanion starts the installed tools this way.
- **Command-finished counter** — QUERY 0x05 (`commands_done()`/`wait_command()`) instead of
  sleeping after a monitor command. Photo-record 0x2C is `lastLambda` (f32).
- **Studio auto-import** of photos taken with the camera's own shutter (event port 5677).
- **On-camera Lua tools** in [`extralytro/lua/`](extralytro/lua/) (2026-12-09): intervalometer, bracketing,
  dark frames. Tested offline against a mock `rfi`; not run on the camera yet.
- **Hardware checklist** — `scripts/hwcheck.py` runs the checks above in order of risk.

Settled offline on 2026-12-09:
- **No HUD on stock firmware.** `rfi.inspect` only reads UI state, and `rfi.layer` isn't in
  1.0a208 at all.
- **No unbrick path in the image.** The F01 has no Recover Area enabled (inferred from the stock
  update's own checks), and the bootloader has no alternate image. `fwfile.risks()` judges a
  package. Only the mask ROM is still unknown.
- **ThreadX services are named**, with 121 NetX/FileX functions mapped by object ID.

## Firmware map, in one paragraph

The update file is a JSON header + 9 MIPS ELF images + a trailing **unkeyed SHA-1**
(no signature). Images: main app, USB/camcmd, **Zburn** on-device flasher, calibration/
manufacturing, the second-stage bootloader, and 4 audio-codec kernels for the COP processor.
Zburn burns eMMC/NOR/NAND and can keep a **Recover Area**, but the F01 almost certainly has it off.
`rfifwup`'s file checks are fully decoded (2026-12-09) and repeated offline by
`extralytro/fwfile.check()`. Model and version are never compared. The
bootloader has no alternate image, so treat any flash as unrecoverable. 857 of 9,386 functions
are named. lytroctrl's opcodes for
RAW, crash logs and dir listing are wrong; ours are read from the handlers.

## How to connect the camera

1. **USB** (fastest): plug in; Windows shows a CD drive "Lytro 8GB Camera". `extralytro/usb.py`
   drives it (`scripts/probe.py --usb`); taking pictures over USB is in ExtraStudio only. Switching between USB and Wi-Fi reboots the camera.
2. **Wi-Fi**: wake the camera, enable Wi-Fi, join `lytro.camera.<nnn>`
   (camera = `10.100.1.1:5678`, PC gets `10.100.1.x`). Send `rfiidle 0` after unlock,
   or the camera powers Wi-Fi off about a minute after the keep-alive stops.

Common commands (always a venv Python). `backup.py` copies only the photo folders you name
(100PHOTO and 101PHOTO if you name none), so list every folder in `I:\DCIM`:
```
.venv/Scripts/python scripts/backup.py --out backups/<camera> --system --folders 100PHOTO 101PHOTO
.venv/Scripts/python scripts/capture_decode.py --raw captures/IMG_0024.RAW --out out/
.venv-dml/Scripts/python scripts/upscale.py --raw captures/<IMG>.RAW --out out/ --prefer directml
.venv/Scripts/python scripts/hwcheck.py --list
```

## First alpha (2026-12-26)

- **Source only.** Users are pointed to ExtraStudio; this repo has just the simple USB client
  (info, console, Lua, downloads), which station mode needs.
- **Safety list** merged with ExtraStudio's: `repeat` and `rfisfc` got around the old one. Raw
  flash reads, media mounting and fake USB events are blocked too. Inline Lua that calls
  `rfi.monitor` is allowed but logged as risky.
- **Not run on hardware since:** the station-mode setters over USB (`LytroUSBClient._transact`).
- **Git history** was rewritten to remove the test camera's details, so commit IDs in older
  notes no longer match.
- **Before publishing:** [docs/RELEASING.md](docs/RELEASING.md).

## Gotchas (learned the hard way)

- **Never create or write a file on `C:`** — the firmware asserts and reboots.
- **Never read 16 MB in one go over Wi-Fi** — the network side hangs until power-cycled.
- `fc` parses `0x…` arguments as signed: values ≥ 0x80000000 clamp to 0x7FFFFFFF (that
  crashed the camera once). Pass big values as `0b…` binary (`RamLoader.fc_arg`).
- Lua over `rfilua3`: keep commands ≤ 400 chars; longer ones can stick the Lua console
  (send `rfilua3 ]]` to recover). Lua has `io` but not `os`; only the monitor `del`
  deletes files.
- The monitor console keeps a current directory; always use full `I:\…` paths. Wrong
  shell escaping gives `ContentLength=0` (file not found), not an error.
- Old RAW downloads carry a ~49.5 KB tail; the image is the first 16,137,600 bytes
  (3280×3280×12-bit). Bayer is **BGGR**.
- Depth at room scale is poor (1–2 px baseline). Use close-ups.
- Not captured yet: a **raw eMMC image** (boot area, Recover Area). `flashdump` writes
  to the same eMMC and 8 GB doesn't fit in `I:`'s free space; it needs a streaming
  transport or an external reader.

## Data on disk (all gitignored)

- `captures/` — working captures (IMG_0020 room, IMG_0024 close-up, IMG_0025 cat).
- `backups/<camera>/` — full camera backup. Keep a second copy on another drive.
- `firmware/stock/1.0a208-u.bin` — stock firmware for offline analysis.
- `re/project/` — Ghidra project; `out/` — rendered results.

## Git

Branch `master`, tracking `origin/master` at github.com/ExtraLytro/ExtraLytro.git.
