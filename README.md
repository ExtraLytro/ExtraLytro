# ExtraLytro

Tools for doing more with a **first-generation Lytro** (the stick/tube camera,
model **F01**), building on the Wi-Fi unlock from
[ea/lytro_unlock](https://github.com/ea/lytro_unlock).

See [FINDINGS.md](FINDINGS.md) for the hardware notes and the firmware analysis
(including the verified Lua 5.1.4 interpreter and how to run code without
flashing).

## Layout

- `extralytro/` — the client package
  - `protocol.py` — message framing and command IDs
  - `safety.py` — blocks brick/wipe commands (`format`, `nanderase`, …)
  - `client.py` — `LytroClient`: unlock, shell, Lua, file download, keep-alive
  - `capture.py` — shoot (`rficapture`), list/pull files, calibration
  - `rawfmt.py` — unpack the 12-bit packed sensor frame (exact inverse packer)
  - `decode.py` — demosaic → sub-aperture views → shift-and-add refocus
  - `depth.py` — light-field disparity, and affine fusion with a mono depth model
  - `monodepth.py` — Depth Anything v2 wrapper (lazy torch) + an offline stub
  - `lfp_meta.py` — parse a capture's `.TXT` into grid + colour calibration
  - `calib_refine.py` — lock the grid origin to the lenslet lattice (FFT phase)
  - `color.py` — the camera's colour pipeline (black/WB/CCM/gamma)
  - `pipeline.py` — one call: raw + metadata -> calibrated colour light field
- `scripts/backup.py` — resumable full-camera backup (photos, logs, calibration)
- `scripts/probe.py` — safe first-contact probe for the real camera
- `scripts/capture_decode.py` — capture (or decode a `.raw`) → center + refocus PNGs
- `scripts/depth.py` — raw → disparity/depth map, optional fuse with a mono depth
- `scripts/effects.py` — all-in-focus, depth-from-focus, wiggle GIF, anaglyph
  (`extralytro/lffx.py`)
- `scripts/upscale.py` — x2 light-field super-resolution (`extralytro/superres.py`,
  DistgSSR) on CUDA/DirectML/CPU (`extralytro/device.py`)
- `tests/` — offline tests + a fake camera (no hardware needed)

`capture.py`/`protocol.py`/`safety.py`/`client.py` are stdlib-only. The decode and
depth side (`rawfmt.py`, `decode.py`, `depth.py`) needs numpy + Pillow; the
Depth Anything fusion (`monodepth.py`) also needs torch + transformers. A project
venv at `.venv/` already has them all.

### Decode a capture (colour + refocus)

```bash
.venv/Scripts/python scripts/capture_decode.py --raw captures/IMG_0024.RAW --out out/
```

The `.TXT` beside the `.RAW` drives everything automatically: hex grid, origin
refinement, BGGR demosaic, and the camera's white balance / colour matrix / gamma.

### Depth and metric fusion

```bash
.venv/Scripts/python scripts/depth.py --raw captures/IMG_0024.RAW --mono-model small --out out/
```

`--mono-model` runs Depth Anything v2 on the decoded centre view and fuses its
sharp (but relative) depth onto the light field's real scale; weights download
from the Hugging Face hub on first use. The microlens grid is configurable for the
real hexagonal array via `GridSpec(pitch, oy, ox, ny, nx, samples, rotation=,
hexgrid=True, row_pitch=)` — feed measured calibration once pulled from the camera.
- `firmware/stock/1.0a208-u.bin` — stock v1.2.2 firmware, kept for offline
  analysis only (never flashed)
- `vendor/` — upstream `lytro_unlock` and `lytroctrl` clones for reference

## Quick start

Offline (no camera):

```bash
python -I tests/test_client.py
```

```bash
.venv/Scripts/python tests/test_decode.py
```

```bash
.venv/Scripts/python tests/test_depth.py
```

```bash
.venv/Scripts/python tests/test_monodepth.py
```

With the camera on and this PC joined to its Wi-Fi (default `10.100.1.1`):

```bash
python scripts/probe.py
```

```python
from extralytro import LytroClient
with LytroClient() as cam:
    cam.unlock()
    print(cam.info())
    print(cam.shell("ver"))
    print(cam.lua('print(_VERSION)'))   # -> "Lua 5.1"
```

## Safety

The first-gen Lytro has **no known recovery that does not need JTAG**. The client
refuses destructive monitor commands unless you pass `allow_dangerous=True`, and
logs every command to `extralytro.log`. Do not flash firmware before the backup +
re-flash-stock checks in FINDINGS.md.
