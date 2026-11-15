# ExtraLytro — findings

Target hardware: **first-generation Lytro ("stick"/tube camera), model F01.** Zoran
ZR364246 "COACH" MIPS32-LE SoC, 1 GB DDR2, Samsung NAND (8/16 GB), Marvell 88W8787
Wi-Fi. Sensor Aptina MT9F002, firmware crops to 3280x3280 @ 12-bit. Hexagonal
microlens array ~13.89 um pitch, ~10x10 angular samples per microlens.

Builds on the unlock from https://github.com/ea/lytro_unlock (client:
https://github.com/ea/lytroctrl). Unlock = SHA1(serial + " please") sent as
EXEC_CMD (class 0xC0, sub 0xFF) over Wi-Fi (TCP 10.100.1.1:5678) or USB (SCSI).

## Firmware analysis — stock v1.2.2 (1.0a208-u.bin)

Downloaded from the Lytro Meltdown archive for **offline, data-only analysis**
(never executed). File: `firmware/stock/1.0a208-u.bin`, 14,681,005 bytes.

- **Header is plain JSON**, 640 bytes, then a flat payload.
  - `dataOffset: 640`, `dataSize: 14680256`, `fullBurn: false`, `model: "F01"`,
    `version: "1.0a208"` / `v1.2.2`, built 2013-09-04.
  - **No signature or hash field in the header.** Whether the bootloader checks a
    checksum elsewhere (trailing, or per-ELF) is still unverified — do not assume
    unsigned until the re-flash-stock test proves it.
- **Payload = 9 ELF images** (MIPS32) mapped to fixed addresses. First two at
  file offset 0x940 and 0x2940 — 0x2940 is the bootloader stage ("2940.so").
  ELF here is used for memory mapping/loading, not Linux.

### Lua (verified from binary strings)
- Full **Lua 5.1.4 (PUC-Rio, 1994-2008)** interpreter is in the firmware.
- Standard libs present: io, os, string, table, math, debug, package, coroutine,
  loadfile, dofile, loadstring, require, collectgarbage. `popen` string appears.
  **`io` means a Lua chunk can write files on the camera.**
- `LUA_PATH` = `/?.lua;/usr/local/share/lua/5.1/?.lua;...` (POSIX-style paths).
- Monitor command help (exact args):
  - `rfilua [ <optionalScriptPath> ]` — Lua console, or run a script file
  - `rfilua2 <scriptPath>` — run a script file in the monitor thread
  - `rfilua3 <chunk>` (empty = start the thread) — **run an inline Lua chunk**
  - `rfiluagui` — runs `menu.lua`
- `menu.lua` referenced → a Lua script already lives on the camera filesystem.
- The `autorun` hit was just a Windows `autorun.inf` on the USB mass-storage
  volume (opens "Download Lytro Desktop.htm") — **not** a camera-side autorun.

### Running code without flashing (preferred, reboot-recoverable)
- `rfilua3 <chunk>` — inline Lua. First test: `rfilua3 print(_VERSION)` → "Lua 5.1".
- `fc` ("Call a function"), `wl` (write 32-bit mem), `hmpoff` (disable mem
  protection) — native code from RAM via built-ins, no exploit, wiped on reboot.
- `dumpf` (dump memory to file) + `wl` — a way to materialise a file on storage.

## Recovery (important)
- **No non-JTAG recovery method is known.** No documented power-on button combo,
  USB recovery mode, or backup firmware bank.
- Relevant commands exist: `rfifwup` (update from file), `rfiunbrick` (clear the
  bricked flag), `jtag` (enable JTAG on mips/cop/arc), `reboot <config>`.
- Archived stock firmware (for re-flash-stock test / diffing) lives under
  optics.miloush.net .../Firefly/ ; final is 1.0a208-u.bin (have it).

## Dangerous monitor commands — client blocks these by default
nanderase, format, nandimg, nandwritep, ssfdcwritep, sdwrite, cfwrite, atawrite,
rfimcuflash, rfibatwf, rfibatwritedfi, rfiprotect, rfifwup, del, delall, ren.

## lytroctrl bugs noticed (reimplemented in our client)
- `utils.keep_alive` builds a `GetCameraInfoTransact` but never calls `.transact()`
  — it never actually sends, so it does not keep the camera awake.
- One socket shared across threads with no lock.
