# ExtraLytro — status & resume guide

_Last updated: 2026-11-16 (overnight offline session). Camera resting._

One-stop "where are we / how to continue" doc. Details in [FINDINGS.md](FINDINGS.md),
code layout and how-to in [docs/DEVELOPING.md](docs/DEVELOPING.md).

## TL;DR

An unlocked first-gen Lytro (model F01, stick camera) is fully driveable over
Wi-Fi: unlock, run Lua, browse the filesystem, download captures, and decode them
into a **colour light field** with **refocus** and **depth**. The one real win is
**post-capture refocus on close-ups**; colour now matches the camera JPG; depth is
limited by the tiny baseline (Depth Anything carries the dense depth, the light
field confirms near/far).

## What works (all verified on the real unit, serial A100000000, fw 1.0a208)

- **Connect / control** — `extralytro/client.py`: unlock (SHA1(serial+" please")),
  monitor shell, inline Lua (`rfilua3`), file download, keep-alive.
- **Download** — fixed the offset bug (the `Read` cmd needs a 4-byte LE offset at
  byte 15; lytroctrl omitted it). Downloads are byte-exact.
- **Backup** — `scripts/backup.py`, resumable. **Complete as of 2026-12-06**
  in `backups/A100000000/` (1.1 GB, 525 files, `SHA256SUMS.txt` manifest):
  every capture, every `I:\` root log (incl. CRASH000–004, ERR.LOG), and
  `--system`: the 74 `A:`/`B:`/`C:` files the firmware names, 47 of which exist
  on this unit, kept under `system/<drive>/`. That covers **the per-unit
  calibration**: `C:/T1CALIB/MOD_0002.RAW` (white image) + `MLACALIBRATION.TXT`,
  `C:/T2CALIB/HOTPIXEL.*` + `BIPOS.TXT`, `B:/T2CALIB/BIPOS.BIN`, `C:/L50CALIB`,
  and `C:/DEVICES/*.TXT` (colour, MLA, sensor, lens, eMMC…). The 8 calibration
  files were re-downloaded and are byte-identical.
  - The camera-wide **`calibration.bin` request (LOAD_CALIBRATION) crashes this
    firmware**: `RfiCommOpenCalibration` tries to create a file on `C:\`, which
    asserts "File Create on C:\ drive is not allowed" (RfiCoachFile.c:126,
    CRASH004/ERR.LOG) and the camera reboots. It's now opt-in
    (`--calib-blob`); don't use it. The file copies above replace it.
  - Storage is a **Samsung 8 GB eMMC** (7,983,595,520 bytes, `C:/DEVICES/EMMC.TXT`).
- **Decode pipeline** — `extralytro/pipeline.py`: raw + its `.TXT` ->
  calibrated colour light field in one call (unpack, metadata calibration,
  FFT origin refinement, BGGR demosaic, WB/CCM/gamma, sub-aperture slicing).
- **Refocus / depth** — `scripts/capture_decode.py`, `scripts/depth.py` (with
  `--mono-model` Depth Anything v2 fusion).
- **Tests** — 29 offline, all passing (`.venv/Scripts/python tests/<name>.py`).

## How to connect the camera (when ready)

1. Wake the camera and enable Wi-Fi; it broadcasts `lytro.camera.<nnn>`.
2. Join that network on the PC (camera = `10.100.1.1:5678`, PC gets `10.100.1.x`).
3. **Idle-timeout gotcha:** once a script's keep-alive stops, the camera powers
   Wi-Fi off within ~a minute and the PC disconnects. Keep `keepalive=True` while
   working, and expect to re-wake + reconnect between separate runs.

Common commands (always the venv Python):
```
.venv/Scripts/python scripts/backup.py --out backups/A100000000
.venv/Scripts/python scripts/capture_decode.py --raw captures/IMG_0024.RAW --out out/
.venv/Scripts/python scripts/depth.py --raw captures/IMG_0024.RAW --mono-model small --out out/
```

## Open items / next steps

- **Backup:** done (see above). Still not captured: a **raw eMMC image**
  (boot area, Recover Area, partition table). `flashdump` can't do it here
  because it writes to a file on the same eMMC, and the 8 GB device doesn't fit
  in `I:`'s ~5.6 GB free. A raw image needs a USB transport or an external eMMC
  reader. Copy `backups/A100000000` to a second drive too.
- Over USB the camera only exposes a read-only virtual CD (`Lytro.htm`); all
  commands go over Wi-Fi. `md5file` ignores drive letters (only checks `I:`).
- **Light-field effects (offline, done this session — `extralytro/lffx.py`):**
  all-in-focus / extended depth of field (focal stack + per-pixel sharpness),
  depth-from-focus index, wiggle/parallax animation, and red-cyan anaglyph. Run
  via `scripts/effects.py`.
- **Light-field upscaling (working):** `extralytro/superres.py` +
  `scripts/upscale.py` do x2 LF super-resolution with BasicLFSR's **DistgSSR**
  (pure 2D-conv, DirectML-friendly). Setup done: `vendor/BasicLFSR` (model code,
  gitignored), `models/DistgSSR_2xSR_5x5.pth.tar` (weights, gitignored),
  `einops` installed. The model takes the central **5x5** Y channel, SR's it,
  bicubic-upscales Cb/Cr. Denoise views first (chroma; weights are bicubic-trained
  and amplify sensor noise) — the all-in-focus of the SR light field is clean +
  sharp (~3.5x the detail of bicubic). **x2 is the keeper** (clean, matches the
  camera JPG); x4 adds resolution but amplifies grain — use it only to "go big".
  Recommended run (9070XT, x2):
  `.venv-dml/Scripts/python scripts/upscale.py --raw captures/<IMG>.RAW --out out/ --prefer directml`
  CPU ~7 min/frame; the 9070XT did a full x4 frame in 100s (x2 is faster still).
  Re-get weights from
  github.com/ZhengyuLiang24/BasicLFSR/releases/download/v1.0/DistgSSR_2xSR_5x5.pth.tar
  Device selection is handled by `extralytro/device.py` — `get_device()` picks
  CUDA (the NVIDIA Pascal servers, Linux) -> DirectML (the Radeon 9070XT on
  Windows) -> CPU. GPU install (the base venv here is torch **+cpu**, CPU-only):
  - NVIDIA/CUDA (recommended, on the Pascal servers): a CUDA torch build, e.g.
    `pip install torch --index-url https://download.pytorch.org/whl/cu121`
    (Pascal is sm_61, fine with modern CUDA torch).
  - AMD 9070XT on Windows: `pip install torch-directml` (then `get_device()`
    returns the DirectML device).
  The decoded light field is `L[U,V,H,W,3]`; crop to the central 5x5 for the
  models. A plain shift-and-add SR only sharpens one focal plane, so it is not
  worth it — the learned models are the real win.
- **Download speedup:** requesting bigger chunks per `Read` (not 64 KB) would cut
  the ~30 s/RAW transfer a lot — fewer round-trips. Easy change in
  `protocol.read_chunk` / `client._read_stream`.
- **Lua persistence:** `io`/`os` are present, so a `.lua` written to the card could
  run via `rfilua <path>` / `menu.lua`. Unexplored.

## Gotchas (learned the hard way)

- RAW downloads carry a ~49.5 KB tail; the image is the **first 16,137,600 bytes**
  (3280x3280x12-bit). The pipeline already slices this.
- Bayer is **BGGR**, not GRBG.
- Camera paths use backslashes; wrong shell escaping -> `ContentLength=0`
  (file-not-found), not an error.
- Depth at room scale is inherently poor (1-2 px baseline). Use close-ups.

## Data on disk

- `captures/` — working captures: IMG_0020 (room) & IMG_0024 (close-up), each
  RAW+TXT+JPG. (gitignored)
- `backups/A100000000/` — full camera backup. (gitignored)
- `firmware/stock/1.0a208-u.bin` — stock firmware for offline analysis. (gitignored)
- `out/` — rendered results. (gitignored)

## Git

Branch `master`, tracking `origin/master` at github.com/ExtraLytro/ExtraLytro.git
(in sync at 37ea407 as of 2026-12-08). Recent commits: Zburn recover-area entry
points (37ea407), 9-image package + COP kernels + Zburn flasher (ec35659),
second-stage bootloader (514fdc1), CTRL sub-commands verified (528fe7f), wire
protocol + firmware map (6cd6e7a).
