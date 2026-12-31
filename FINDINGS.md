# ExtraLytro — findings

Target hardware: **first-generation Lytro ("stick"/tube camera), model F01.** Zoran
ZR364246 "COACH" MIPS32-LE SoC, 1 GB DDR2, Samsung eMMC (8 GB on the test camera), Marvell
88W8787 Wi-Fi. Sensor Aptina MT9F001 (the name in the firmware), firmware crops to 3280x3280 @ 12-bit. Hexagonal
microlens array ~13.89 um pitch, ~10x10 angular samples per microlens.

Builds on the unlock from https://github.com/ea/lytro_unlock (client:
https://github.com/ea/lytroctrl). Unlock = SHA1(serial + " please") sent as
EXEC_CMD (class 0xC0, sub 0xFF) over Wi-Fi (TCP 10.100.1.1:5678) or USB (SCSI).

## Live hardware session (the test camera, fw 1.0a208 / v1.2.2)

First real-camera session. Everything below is verified on the device over Wi-Fi
(AP `lytro.camera.<nnn>`, camera at 10.100.1.1:5678).

- **Unlock works** with SHA1(serial + " please").
- **Inline Lua confirmed:** `rfilua3 print("sum",2+3)` -> `sum 5`,
  `print(_VERSION)` -> `Lua 5.1`, and `print(type(io),type(os))` -> `table table`.
  So Lua can read/write files on the camera — the persistence lever is real.
- **Filesystem:** `I:\` has `DCIM\`, `RTCERROR.LOG`, `CRASH000.LOG`, ~5.6 GB free.
  Captures live in `I:\DCIM\10xPHOTO\`.
- **Per-capture files** (e.g. IMG_0020): `.RAW` (16,137,600 B = 3280x3280x12-bit),
  `.JPG` (~3.3 MB processed), `.TXT` (~13 KB JSON metadata), `.128`/`.133`/`.048`
  thumbnails, `.INF`, `.STK`.

### Download protocol bug FIXED (also affects upstream lytroctrl)
The `Read` command (0xC4/0x00) takes a **4-byte little-endian file offset at byte
15 of the frame**. lytroctrl (and our first cut) sent none, so every read returned
offset 0 and multi-chunk downloads came back as the first 65535-byte chunk
repeated N times (single-chunk files like the .TXT happened to work). Fixed in
`protocol.read_chunk(offset,size)` + `client._read_stream` (offset = bytes so far);
regression test in test_client. Downloads now byte-exact (verified: JPG 3292710,
RAW 16137600). `ContentLength` (0xC6/0x00) returns the true size. Note: a path with
the wrong backslash escaping returns `ContentLength=0` (file not found).

### Real microlens calibration (from IMG_0020.TXT, parsed by lfp_meta.py)
`devices.mla`: `tiling=hexUniformRowMajor`, `lensPitch=14 um`, `rotation=0.00331
rad`, `scaleFactor=(1.0, 1.0003)`, sub-pixel `sensorOffset`. `devices.sensor`:
`pixelPitch=1.4 um` -> **grid pitch = 10.000 px exactly**; `bitsPerPixel=12`;
`mosaic upperLeftPixel=b` -> **Bayer is BGGR** (decoder default GRBG must be
overridden for colour). Lens: f/1.9, focal 6.46 mm.

### Decode validated on real data
`rawfmt` msb packing confirmed (lsb shows column striping). With the metadata grid
(pitch 10, rotation 0.00331, hex, row_pitch 8.66) the grayscale centre view
reconstructs the real scene and shift-and-add refocus shifts the focal plane. The
earlier streaked decode was entirely the download bug, not grid error.

### Colour pipeline (from the capture metadata, parsed by lfp_meta.parse_color)
The grey-world decode looked flat; the metadata carries the camera's ISP:
`black=168`, `white=4095`, `whiteBalanceGain` (r 1.0 / g 1.043 / b 1.328),
`ccmRgbToSrgbArray` (3x3 RGB->sRGB), `gamma=0.4167`. Applying them (`color.py`:
linearize -> demosaic -> WB -> CCM -> auto-exposure -> gamma) matches the camera
JPG's tone. Order: black-subtract (pre-demosaic) -> demosaic BGGR -> WB -> CCM ->
exposure -> gamma. The grid origin is refined from the capture by FFT phase
demodulation (`calib_refine.py`, after Dansereau CVPR 2013). _ExtraStudio found on
2026-12-08 that this lands up to ~5 px off on real photos and replaced it with folding onto
one lattice cell. This repo still has the old method._

### Capability verdict (room scene IMG_0020 + close-up IMG_0024)
- **Refocus** is the standout, and it only shines on **close-ups**: on IMG_0024
  (orange object / pens / speakers) the focal plane sweeps front->back clearly.
- **Colour** now matches the JPG, but our centre view is ~325 px and noisier (one
  angular sample of a dim, high-ISO raw; the CCM amplifies chroma noise). The
  JPG is the full-res processed frame — our value is refocus/depth, not a better
  flat photo.
- **Depth**: the ~1-2 px baseline means light-field depth is reliable only at
  edges / close range; Depth Anything v2 gives the clean dense depth and the
  light field confirms near/far. Metric fusion stays near pass-through even on
  close-ups. Matches the up-front research prediction.

### Backup (test camera)
`scripts/backup.py` saved all 45 RAWs + most side-files (~797 MB,
`backups/<camera>/`). 7 small files (5 .TXT, 2 .JPG) failed on an ANSI-garbled
dir listing (parser fixed) and the camera-wide calibration/settings
timed out. A later run completed the backup, including the system files (see STATUS.md).

## Extension & exploit surface (firmware analysis 2026-11-19)

Grounded in the stock 1.0a208 binary. The biggest untapped capability is
**on-camera Lua**, reachable with no flashing and no exploit.

### On-camera Lua API — `rfi.*` (the real lever)
The firmware registers a Lua table `rfi` (17 functions, bound to C as `___name`):
`rfi.capture`, `rfi.lens`, `rfi.settings`, `rfi.file`, `rfi.dir`, `rfi.input`
(buttons/touch), `rfi.layer` (screen draw; **not implemented in 1.0a208**, see LUA_API), `rfi.monitor` (run any monitor
command from Lua), `rfi.scripts`, `rfi.rtc`, `rfi.clock`, `rfi.sleep`, `rfi.bat`,
`rfi.uart`, `rfi.main`, `rfi.inspect`, `rfi.argstr`. Lua 5.1.4, standard
`LUA_PATH` (`/?.lua;/usr/local/share/lua/5.1/...;.../init.lua`).
- **Persistent script DB:** "Config file loaded (%d active scripts)", a scripts
  DB with create/remove, and Lua helpers `getBuiltinScripts()` /
  `getUserScripts()` over `rfi.scripts(false|true)` -> builtin vs USER scripts.
  The `!script` monitor command creates/removes stored scripts.
- **UI:** not from Lua. `menu.lua` and `rfi.layer` are named, but 1.0a208 has no
  `rfi.layer` (checked 2026-12-09, see LUA_API), so scripts can't draw on the screen.
- So standalone on-camera programs (intervalometer, auto-bracket HDR/focus stack,
  custom capture modes, button-triggered actions) are the INTENDED
  extension path — run via `rfilua2 <path>` / `rfilua3 <chunk>`, store in the
  user script DB for persistence. No flashing, reboot-safe.

### Custom firmware — lower risk than first thought
- **No cryptographic signature check found.** The FWUPDATE code parses the JSON
  (dataOffset/dataSize/fullBurn/version) only; the "signature" strings are FAT
  filesystem boot-block checks, not firmware signing. So a modified image is
  loadable in principle.
- **Recover Area = dual-bank recovery.** Strings: "Recover Area Enabled/disabled",
  "Start Burn from Recover Area", "Upgrade/Do not upgrade Recover Area", "Use old
  Recover area configuration", "Recover Area Configuration: MainLoadAddr/
  MainRomAddr". The updater can leave the Recover Area intact while burning the
  main area -> a bad MAIN flash may recover from the Recover Area. Plus the
  software `bricked` flag (`rfiunbrick`). This is a real safety net, but the exact
  bootloader fallback trigger is not yet RE'd — verify before trusting it.
  **Superseded 2026-12-09:** the stock update has the Recover Area off, and its upgrade
  path refuses to run on a camera that has it on. So the F01 almost certainly has no
  Recover Area, and the bootloader has no alternate image. Not a safety net (BRAIN_MAP
  section 4).
- Verdict: custom firmware buys little BEYOND the Lua API for the features we'd
  want (capture/lens/settings/filesystem/monitor are all in Lua already; drawing isn't), and
  bandwidth (USB2/WiFi) caps streaming gains regardless. Pursue only for deep
  changes (sensor readout modes, protocol-level transfer speed, on-camera
  pipelines), and only once there is a proven way back from a bad flash.

### Low-hanging, no exploit needed
- Faster tethered transfer: **done.** 1 MB per `Read` instead of 64 KB is 3x faster over
  Wi-Fi. Never ask for more than 4 MB: one 16 MB read hung the camera's network.
- Direct Aptina control via I2C (`rfisenwr`/`rfisenrd`) for custom gain/exposure.
  (Full-sensor readout is outside the microlens area, so no light-field gain.)

## Firmware analysis — stock v1.2.2 (1.0a208-u.bin)

Downloaded from the Lytro Meltdown archive for **offline, data-only analysis**
(never executed). File: `firmware/stock/1.0a208-u.bin`, 14,681,005 bytes.

- **Header is plain JSON**, 640 bytes, then a flat payload.
  - `dataOffset: 640`, `dataSize: 14680256`, `fullBurn: false`, `model: "F01"`,
    `version: "1.0a208"` / `v1.2.2`, built 2013-09-04.
  - **No signature or hash field in the header.** The file instead ends with a
    trailing `sha1-<hex>` = plain SHA-1 of bytes `[0, 0xE00380)` (verified
    2026-11-20). That's an unkeyed integrity check, so a modified image only needs
    it recomputed. Still prove acceptance with the re-flash-stock test. Runtime
    stack: ThreadX + NetX (Express Logic), Zoran COACH SDK, Marvell mlan/moal.
    Full survey in [OPEN_FIRMWARE.md](OPEN_FIRMWARE.md).
- **Payload = 9 ELF images** (MIPS32) mapped to fixed addresses. First two at
  file offset 0x940 and 0x2940 — 0x2940 is the bootloader stage ("2940.so").
  ELF here is used for memory mapping/loading, not Linux.

### Lua (verified from binary strings)
- Full **Lua 5.1.4 (PUC-Rio, 1994-2008)** interpreter is in the firmware.
- Standard libs present: io, string, table, math, debug, package, coroutine,
  loadfile, dofile, loadstring, require, collectgarbage. `popen` string appears.
  The `os` library isn't usable: `type(os)` printed `table` on the camera, but the image
  has no `os` functions, so scripts can't delete files.
  **`io` means a Lua chunk can write files on the camera.**
- `LUA_PATH` = `/?.lua;/usr/local/share/lua/5.1/?.lua;...` (POSIX-style paths).
- Monitor command help (exact args):
  - `rfilua [ <optionalScriptPath> ]` — Lua console, or run a script file
  - `rfilua2 <scriptPath>` — run a script file in the monitor thread
  - `rfilua3 <chunk>` (empty = start the thread) — **run an inline Lua chunk**
  - `rfiluagui` — runs `menu.lua`
- `menu.lua` is referenced, but no such script is on the test camera (`a:/lua/` is empty).
- The `autorun` hit was just a Windows `autorun.inf` on the USB mass-storage
  volume (opens "Download Lytro Desktop.htm") — **not** a camera-side autorun.

### Running code without flashing (preferred, reboot-recoverable)
- `rfilua3 <chunk>` — inline Lua. First test: `rfilua3 print(_VERSION)` → "Lua 5.1".
- `fc` ("Call a function"), `wl` (write 32-bit mem), `hmpoff` (disable mem
  protection) — native code from RAM via built-ins, no exploit, wiped on reboot.
- `dumpf` (dump memory to file) + `wl` — a way to materialise a file on storage.

## Picture quality: detail and colour (2026-12-30)

Worked out from our own photos, public samples and test charts, by comparing pictures.
Nothing comes from Lytro's code.

### 3x from the sensor pixels (`extralytro/direct.py`)
- Lytro Desktop exports 1080x1080, but that is an output size, not the detail in the picture.
- Each sensor pixel saw a spot between the lenslet centres: lens centre + focus x offset from it.
  Placing every pixel there, then undoing the lenslet blur, gives about 990x990. On test charts it
  resolves about 430 lines across the picture, against about 250 for one pixel per lenslet.
- Detail is kept only where opposite halves of the main lens agree on it, and it stands well clear of
  the noise. A looser noise limit keeps more wood grain but puts dark specks in a cat's fur.
- There is nothing to gain at focus 0, where all views saw the same spots, or above about 1.1, where
  the pixels cover the picture unevenly. Lytro Desktop is sharper on such close subjects.
- **Open:** edges can look slightly dotted up close, and the cause isn't known. Simulated scenes don't
  show it, with or without a focus error. Gentler sharpening only hides it.
- **How it is scored:** hide a tenth of the sensor pixels, render, and see how well the picture
  predicts them.

### Colour (`extralytro/look.py`)
- The capture metadata holds white balance, a colour matrix, gamma, and black and white levels. Lytro
  Desktop's contrast (a black point and gain) and corner brightening aren't in it, so they were measured.
- The camera's white balance often leaves white paper yellow (67 checkerboard photos). The right setting,
  and Lytro Desktop's, lie on one line from cool to warm light; the point on it is picked from the photo.
- Colour strength is a compromise at 0.9: Lytro Desktop 5 exports of rooms fit 0.7 to 0.8, older flower
  and bee photos get worse below 0.9.
- **Open:** Lytro Desktop makes most ordinary rooms 1.2 to 1.8 times brighter, by no simple rule found.

## Recovery (important)
- **No non-JTAG recovery method is known.** No documented power-on button combo,
  USB recovery mode, or backup firmware bank.
- Relevant commands exist: `rfifwup` (update from file), `rfiunbrick` (clear the
  bricked flag), `jtag` (enable JTAG on mips/cop/arc), `reboot <config>`.
- Archived stock firmware (for re-flash-stock test / diffing) lives under
  optics.miloush.net .../Firefly/ ; final is 1.0a208-u.bin (have it).

## Dangerous monitor commands — client blocks these by default
About 80 commands: the full list, with the reason for each, is `BLOCKED` in
`extralytro/safety.py`. **Not on it yet, so take care:** `rfilenslambda` and `rfilensconv`
(overwrite the lens calibration), `rfibat w` (writes the battery gauge), `rfifsck`,
`rfisetsetting`, `rfiresetsetting`, and the MCU tests (`rfimcutest`, `rfimcutestpin`,
`rfimcutestalive`, `rfimcudump`).

## lytroctrl bugs noticed (reimplemented in our client)
- `utils.keep_alive` builds a `GetCameraInfoTransact` but never calls `.transact()`
  — it never actually sends, so it does not keep the camera awake.
- One socket shared across threads with no lock.
