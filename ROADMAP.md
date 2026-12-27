# ExtraLytro — roadmap

What's worth doing next with the access we have (unlocked first-gen Lytro F01, stock
firmware). Current state is in [STATUS.md](STATUS.md); the firmware map in
[BRAIN_MAP.md](BRAIN_MAP.md). App work lives in ExtraStudio and
ExtraCompanion, in their own repos.

## Done
- Control client over Wi-Fi and USB, byte-exact downloads, resumable full backup with
  the per-unit calibration.
- Calibrated colour decode → refocus → depth → all-in-focus → x2 LF super-resolution
  (CUDA / DirectML / CPU). Output matches or beats the camera JPG.
- `rfi.*` Lua API mapped live; native code runs from RAM and from module files.
- Wire protocol, command tables, events, upload path, compressed RAW, station mode,
  bootloader, 9-image update package and the Zburn flasher mapped from the firmware.

## Launch model (decided 2026-11-19)
A companion on the camera's Wi-Fi (ExtraCompanion on a phone, or ExtraStudio) sends
`rfilua2 i:/lua/<name>.lua`; the script then runs on the camera and reads the buttons.
Stock firmware has no app launcher and no boot autorun.

## First alpha
Prepared 2026-12-26 (source only). What's left before going public is in
[docs/RELEASING.md](docs/RELEASING.md).

## Next — needs the camera, no flashing
Run `scripts/hwcheck.py` (it covers 1–4, safest first; 5 has its own steps):
1. **Wi-Fi file upload** (`camfiles.put_file_native`) into `I:\XLYTRO`, read back,
   clean up. Unblocks fast "deploy script to camera".
2. **Push events** on 5677 while pressing PLAY; a parallel read on port 5679.
3. **Compressed RAW** of one picture vs its full RAW (`craw.py`).
4. **Lua tools** in `extralytro/lua/`: deploy, then run the dark frame, intervalometer and
   bracketing scripts with small counts (`--physical`).
5. **Station mode** (`rfiwifimode sync` with a home network), **over USB**: follow the test in
   [STATION_MODE.md](STATION_MODE.md) with `extralytro/station.py` (journal, verify, restore).
   A failed join turns Wi-Fi off after 300 s; a restart clears the mode.

## Next — offline
6. **Flash safety, remaining piece: the mask ROM.** The update file, payload format, burner paths
   and bootloader are read (BRAIN_MAP section 4; `fwfile.risks()`). There is no fallback in the
   image: no Recover Area on the F01 (inferred), no alternate image in the bootloader. Whether the
   on-chip ROM has a USB/SD recovery mode is the one thing that would make a flash recoverable.
   Until then, no flashing.
7. **Name more of the firmware** by matching ThreadX/NetX/FileX (now open source as
   Eclipse ThreadX) by call order, the way `luainfer.py` did for Lua.
8. **On-screen HUD:** not possible in Lua on stock firmware (`rfi.layer` isn't in 1.0a208);
   it would need native code.
9. **Flat field** on the PC side: the T1CALIB white image into decode. Dark frames are
   **done** in ExtraStudio (2026-12-07: `rfidarkframe` keeps the shutter shut, no lens
   cap; decode uses a smoothed black level + live hot pixels). Its notes say the flat
   field is blocked on a matching white image.
10. Small unknowns: the two dir-list fields (QUERY 0x05 and photo-record 0x2C are solved);
    reverse the 4 COP kernels (audio codec, low value).

## Bigger — custom firmware (real risk; only with a proven way back)
Install path: `I:/FIRMWARE.BIN` + `rfifwup`, checked only by an unkeyed SHA-1. Before
trusting it: finish item 6, take a raw eMMC image (needs a streaming transport or an
external reader), and re-flash **stock** once as a test. Only then:
11. **Boot-autorun hook** → power on straight into your own program.
12. **Permanent custom UI**, new sensor/capture modes, faster transfers.

## Honest framing
Items 1–9 add real capability with no brick risk. Custom firmware is only worth it for a
camera that boots into your own UI with nothing attached. Resolution is capped by the
microlens count (~325 px per view); learned LF super-resolution is the answer there, not
firmware.

_Last updated 2026-12-26._
