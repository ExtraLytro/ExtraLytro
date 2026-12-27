# Open-source firmware for the Lytro F01 — feasibility

How we could get to firmware whose source is open: either by open-sourcing the
stock firmware, or by writing a replacement. This is grounded in an offline survey
of `firmware/stock/1.0a208-u.bin`, done 2026-11-20 (data only, nothing run or
flashed). See also [FINDINGS.md](FINDINGS.md) and [ROADMAP.md](ROADMAP.md).

> **Update, 2026-12-09:** the Recover Area this page hoped for almost certainly isn't enabled on
> the F01, and the bootloader has no alternate image ([BRAIN_MAP.md](BRAIN_MAP.md) section 4).
> There is no known way back from a bad flash without JTAG or an external eMMC reader.

**Bottom line:** we can't legally open-source the stock firmware. A full clean-room
replacement would take several people several years, because the SoC and its image
pipeline are undocumented. The realistic route is the **Magic Lantern / CHDK
model**: an open-source loader and modules that hook into the user's own stock
image at run time. We publish only our code and the patch tooling, never Lytro's
binary. Most of that work can start now, with no flashing.

---

## 1. What the stock firmware actually is (new facts from this survey)

| Layer | What's in the image | Licence / status |
|---|---|---|
| Container | 640 B JSON header + payload + **trailing `sha1-<hex>`** | — |
| Integrity | SHA-1 over bytes `[0, 0xE00380)`, **verified to match**. It's a plain checksum with no key, and `<<FWUPDATE>> Computing the checksum` checks it. | Recomputable, so it doesn't stop a modified image |
| Boot stage | ELF @0x940, entry `0x81000C9D` (odd address = MIPS16e/microMIPS), ~7 KB. A "Patch" loader: battery/charger check, UART log, boots main image from SD/MMC | Lytro/Zoran, closed |
| Main app | ELF @0x2940 → `0x80000A00`, 4.0 MB code + 2.4 MB + 1.9 MB + 78 KB data/overlay ELFs | Closed. **No symbols**: section headers are stripped |
| Coprocessor stubs | 4 tiny ELFs at `0xBFC08000` (reset-vector region), 2–4 KB each | Probably the COP/ARC boot images |
| RTOS | **ThreadX** (Express Logic) | 2013 commercial licence; ThreadX is **now MIT** (Eclipse ThreadX) |
| TCP/IP | **NetX** G5.2.5.1 (Express Logic) + mDNS `_lytro._tcp` | NetX Duo is **now MIT** (Eclipse ThreadX) |
| SoC SDK | Zoran COACH SDK: `Os/ImageProcessor, Rtos, Fs, Dcu, Sensor, Usb, Cli, Display` | Proprietary (Zoran → CSR → Qualcomm). **No public datasheet** |
| Wi-Fi | Marvell 88W8787 via the Marvell `mlan`/`moal` driver ported to ThreadX (`net/mthreadx/moal_zcoach.c`) + radio firmware blob | Driver: Marvell SDK. Blob: redistributable (in linux-firmware as `sd8787_uapsta.bin`) |
| Lytro app | `/src/control/modes` (49 files), widgets, ui, `image/lightfield`, `system/lua`, `drivers/*`. 196 source paths are named in strings | Lytro, closed. Lytro shut down in 2018 and who holds the IP now is unclear |
| Scripting | Lua 5.1.4 | MIT |
| Imaging | JasPer 1.900.1 (JPEG 2000), JPEG codec | JasPer licence (permissive) |
| UI assets | ~4.4 MB raw sprite atlas (`0x853000`–`0xC80000`) + JSON manifest (`text-working.png` …) | Lytro artwork |
| USB volume | FAT image with the "Download Lytro Desktop" page, `MODEL.TXT`, MLA calibration JSON | — |

**Board peripherals named in the image** (each needs a driver in any replacement):

| Part | Evidence | Public docs? |
|---|---|---|
| Zoran ZR364246 "COACH" SoC: **3 CPUs**, MIPS main + MIPS "COP" + ARC | `jtag` help: "Main CPU (mips), COP CPU (cop) or ARC CPU (arc)" | **No.** This is the main blocker |
| Aptina MT9F001 14 MP sensor (I²C) | `RfiMt9f001.c`, "Aptina MT9F001 Fuse ID" | Datasheet under NDA. **Paparazzi UAV** has an open driver for the similar MT9F002, which may help |
| ILI9163C LCD | `drivers/lcd/RfiIli9163C.c` | Yes, public datasheet |
| ITE IT7260 touch | `drivers/touch/RfiIte7260.c` | A Linux driver exists |
| Cypress CapSense zoom slider | `RfiFireflyButton.c`, "Cypress cap slider" | Partly |
| TI bq27410 fuel gauge | `drivers/power/RfiBq27x10.c` | Yes |
| Separate power/system **MCU** with its own flash | `RfiMcu.c`, `rfimcuflash`, "MCU version (flash)" | **No.** Its protocol needs RE |
| Lens (zoom/focus motors) | `src/drivers/lens/*` (9 files) | No. Probably driven through the MCU or GPIO/PWM |
| Accelerometer | `src/drivers/accel/*` | Unknown part |
| Samsung 8 GB eMMC | `C:\DEVICES\EMMC.TXT`, boot from SD/MMC | eMMC is a public standard and does its own ECC; the COACH SD/MMC controller is undocumented |

---

## 2. "Open-sourcing" the stock firmware: no

- We don't own it. Lytro's assets went elsewhere when the company closed in 2018.
  Without the rights holder, publishing the binary, a decompilation or a
  "cleaned-up" source tree is redistribution of copyrighted code.
- Even if the Lytro code were released, the **Zoran COACH SDK** and the 2013-era
  **Marvell driver** belong to third parties, so the result could never be fully
  open.
- The legitimate version of this idea: ask whoever holds the Lytro IP to release the
  F01 firmware source or grant permission. This is a long shot, but it costs only
  an email. Separately, the **ThreadX/NetX** parts are already open now (MIT, as
  Eclipse ThreadX), so a replacement can use them freely.

What we **can** publish: our documentation, Lua scripts, RE notes (function maps,
register notes), and patch tooling that operates on a stock image the user
supplies.

---

## 3. Three routes to open firmware, ranked

### Route A: Open userland on stock firmware (Lua). Status: works today
Everything in `rfi.*` (capture, lens, settings, buttons, files, monitor
commands; no drawing) is scriptable now. An open-source script collection plus the
phone/Studio launcher already counts as "open firmware features". The gaps are
no boot autorun and no access to anything `rfi.*` doesn't bind.
**Risk: none. Effort: ongoing.**

### Route B: Magic Lantern-style open CFW (patch + loader). **Recommended**
Keep Lytro's bootloader, RTOS, SDK and drivers. Add an **open-source loader** that
starts at boot and runs our own C modules, which call stock functions at known
addresses. That's how Magic Lantern (Canon DIGIC) and CHDK work.

What it takes:
1. **Toolchain:** `mipsel-elf-gcc` with `-mips32 -EL`, linking against a stub
   table of stock function addresses (`stubs.S`, as CHDK does). Standard and free.
2. **Function map:** identify ThreadX APIs (`tx_thread_create`,
   `tx_queue_send`…), the file API, the monitor-command table, `rfi.*` C bindings,
   the UI draw primitives and the capture pipeline entry points. The 196 source
   paths and many `%s():%d` assert strings make this tractable in
   Ghidra (MIPS32 LE, base `0x80000A00`, overlay ELFs at their own addresses).
3. **Runtime prototyping with no flash.** `wl` (write memory) + `hmpoff` (disable
   memory protection) + `fc` (call function) already let us **load native code
   into RAM and run it**, and a reboot wipes it. So the whole loader and every
   module can be developed and tested over Wi-Fi first. **This is the key enabler
   and the next concrete step** (see §5).
4. **Persistence (the only step that flashes):** a one-instruction hook in the
   boot path or the Lua init that does `rfilua2 I:/lua/autoexec.lua` or loads
   `I:/extralytro.bin`. The user's own stock image gets patched, its trailing SHA-1
   recomputed, and the result installed via `I:/FIRMWARE.BIN` + `rfifwup`. The
   patch is a few bytes, so the shipped tool is a byte-diff and contains no Lytro
   code.
5. **Gates before any flash** (from ROADMAP):
   - **Full backup:** ~~calibration~~ **file-level backup done 2026-12-06**
     (every per-unit calibration and device file on `A:`/`B:`/`C:`, verified by
     a second read; see STATUS.md). Still missing: a **raw eMMC image** (boot
     area, Recover Area). `flashdump` can't write one, because the 8 GB eMMC
     doesn't fit in `I:`'s free space. This needs a USB transport or an external
     eMMC reader.
   - ~~Reverse-engineer the Recover Area fallback trigger~~ **Done 2026-12-09: there is
     no fallback.** Whether the on-chip mask ROM has a recovery mode is still unknown.
   - **Find UART/JTAG pads** on the board (teardown). `jtag` can enable JTAG on all
     three CPUs from software, so a cheap FT2232/J-Link + OpenOCD (MIPS EJTAG)
     becomes a real unbrick path, since EJTAG can rewrite flash.
   - **Re-flash test:** repack stock with only the visible version string changed
     + SHA-1 fixed, then flash. This proves the update path accepts modified images
     and that we can recover, before any real patch.

Result: boot-to-our-UI, permanent custom modes, new capture features, all open
source. Lytro's code stays as an unshipped dependency.
**Risk: a bad flash is a brick until JTAG or an external eMMC reader is proven. Effort: weeks to a first hook, months to a
polished framework.**

### Route C: Clean-room replacement (no Lytro or Zoran code)
Possible in principle, but large. What it would take, per layer:

| Component | Difficulty | Notes |
|---|---|---|
| Boot | Low | Keep the stock bootloader and replace only the main ELF. It already does DDR and clock init |
| RTOS + TCP/IP | Low | Eclipse ThreadX + NetX Duo (MIT). Needs a MIPS32 port (ThreadX has had MIPS ports) |
| Console/UART, timers, IRQs, GPIO | Medium | Pure RE of COACH registers from the stock binary + JTAG poking |
| LCD, touch, fuel gauge, accel | Low–Med | Public datasheets or open drivers exist; the bus controllers (SPI/I²C) still need RE |
| MCU protocol (power, buttons, maybe lens) | Medium | RE from `RfiMcu.c` call sites. Getting it wrong could mishandle power or charging |
| Lens motors | Medium–High | Drive and limit logic need care. A bad move can strain the zoom mechanism |
| SDIO + 88W8787 Wi-Fi | High | Port Marvell's driver or Linux `mwifiex` logic + the redistributable blob. Also needs the COACH SDIO controller RE'd |
| eMMC + FAT | High | Undocumented SD/MMC controller. **A bug here can destroy the filesystem or the calibration** |
| USB device (mass storage) | High | Undocumented USB core |
| Sensor readout → RAM (the light field itself) | **Very high** | MT9F001 setup may be doable (Paparazzi has the similar MT9F002), but the COACH sensor interface, DMA and ISP (`Dcu`, `ImageProcessor`, ARC/COP firmware) are undocumented and partly run on the other two CPUs |
| Light-field processing, UI, modes | Medium | Ours, and we already do the processing on the PC |

Realistic minimum version: boot → init the sensor → dump a 12-bit RAW to storage →
serve it over Wi-Fi. Even that needs the sensor, eMMC and SDIO paths RE'd from
scratch, which is roughly a person-year or more, with JTAG as a prerequisite. There
is also no emulator for COACH. Building a partial QEMU machine, like Magic
Lantern's DIGIC QEMU, would be a project of its own but would de-risk everything
else.

**Verdict:** only worth it as a long-term research goal after Route B exists.
Route B will also produce the function and register map that Route C would need.

---

## 4. Legal / licensing notes
- Interoperability RE of hardware you own is broadly accepted (and protected in
  the EU and US for interoperability). Distributing Lytro's or Zoran's code isn't.
- So: ship **patches, loaders, stubs, docs**. The user supplies `1.0a208-u.bin`
  (still mirrored in the Lytro community archive). That's the same model as
  Magic Lantern.
- Licence for our code: GPL-3.0-or-later, like the rest of this repo. MIT code such as
  ThreadX/NetX can be combined with it. Linux's `mwifiex` is GPL-2.0, so check each file
  before importing any: GPL-2.0-only code can't be combined with GPL-3.0.

---

## 5. Concrete next steps (in order, no flashing until step 6)
1. ~~**Ghidra project** for the stock image~~ **started 2026-12-06** (see
   [re/README.md](re/README.md)): 9,386 functions (906 named), all 486 monitor
   commands mapped to handlers, the Lua libraries and 26 `rfi.*` bindings named, 1,927
   functions grouped by source file. New: the first ELF is an MMC "Patch" boot
   stage with UART logging, so the firmware lives on SD/MMC-type storage
   (a possible external-reflash unbrick path), and `flashdump` type 2 can dump
   it to a file for a full backup.
2. **RAM "hello world"** over Wi-Fi: build a tiny blob, write it with `wl`, run
   it with `fc`, and have it call a stock printf/log function. This proves native
   code execution and the toolchain. **Offline part done 2026-12-06** (see
   [cfw/README.md](cfw/README.md)): Zig/clang toolchain, stock stubs, `hello`
   module, `RamLoader` (SysAlloc'd block → wl → rl verify → cache sync → fc →
   SysFree), a read-only preflight, and tests on an emulator + fake camera.
   **Confirmed on the camera the same day:** our module ran from a heap block,
   logged through the stock logger and returned the expected value; the block
   was freed cleanly. Native code execution on stock firmware works, no flash
   involved. (First attempt halted on SysFree because `fc` clamps `0x…`
   arguments ≥ `0x80000000`; fixed, see cfw/README.md.)
3. **RAM loader:** load a module from `I:/` with a stock file API, then run it.
   Develop the CFW entirely this way, since a reboot always recovers.
   **Done and confirmed on the camera 2026-12-06:** relocatable ELM module files
   written to `I:\XLYTRO\` through Lua, loaded by the on-camera `ldr` (stock
   file shim, relocation, cache sync); results match the emulator exactly. See
   [cfw/README.md](cfw/README.md).
4. ~~**Finish the backups**~~ **File-level backup done 2026-12-06.** The
   `calibration.bin` command crashes the camera and isn't needed; the raw eMMC
   image is still open (see gates).
5. ~~Read the bootloader for the Recover Area fallback~~ **done 2026-12-09: there is none.**
   Still to do: find UART/JTAG on the PCB.
6. **Stock re-flash test** with a repacked image (version string + SHA-1 only).
7. **Persistence hook**, which gives an open CFW, Route B.
8. (Optional, long-term) Route C components, starting with the easiest and
   best-documented: the ThreadX port, LCD, gauge, touch.

_Written 2026-11-20._
