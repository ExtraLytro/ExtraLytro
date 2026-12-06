# re/ — reverse-engineering the stock F01 firmware

Offline, data-only analysis of `firmware/stock/1.0a208-u.bin`. Nothing here talks
to the camera. Committed: our scripts and derived **maps** (addresses, names,
help text). Not committed: carved binaries, the Ghidra project, and anything else
containing Lytro code (`re/build/`, `re/project/` are gitignored).

## Rebuild from scratch

```sh
PY=.venv/Scripts/python.exe
$PY -I re/cmdtable.py firmware/stock/1.0a208-u.bin re/commands.tsv   # monitor command tables
$PY -I re/carve.py    firmware/stock/1.0a208-u.bin                   # ELFs + segment blobs -> re/build/
$PY -I re/labels.py                                                  # -> re/build/labels.tsv
$PY -I re/nametables.py firmware/stock/1.0a208-u.bin                 # Lua lib tables, appends labels
./re/ghidra/run_headless.sh                                          # Ghidra project + function export (~2.5 min)
$PY -I re/funcmap.py                                                 # -> re/functions.tsv (+ summary)
```

After changing a labelling script, `./re/ghidra/rename_only.sh` re-applies labels
and names to the saved project without re-running auto-analysis.

## What the map contains so far (2026-12-06)
- **9,306 functions** in the main program (Ghidra auto-analysis), **~610 named**:
  - **312 monitor-command handlers** `cmd_<name>` (the help text is the function
    comment), from 320 commands across the `rfi*` table (130), the Zoran
    media/NAND table (77), the memory/debug tables, the ThreadX and COP thread
    tables, AE/AWB and IPU.
  - **115 Lua 5.1.4 library functions**, named per the Lua sources (`luaB_print`,
    `str_format`, `io_popen`, `f_write`, …), from their `luaL_Reg` tables.
  - **26 `rfi.*` Lua bindings** `rfi_<name>` (`rfi_saveraw`, `rfi_inputwait`,
    `rfi_setint`, …). Each one was checked against its own error/assert strings.
    The registrations of the rest (e.g. `___monitor`) aren't resolved yet.
  - ~40 named from `Func()` / `RfiFoo:` log prefixes.
- **1,927 functions grouped into per-source-file namespaces** (e.g. `RfiCapture::`,
  `RfiGestures::`, `RfiCF001B::`, the lens driver) from the assert file paths.
  Coverage is biggest in control/modes (297), system/coach (128), metadata (102)
  and widgets (100).
- ThreadX/NetX/Zoran SDK APIs carry **no symbols**. Their names appear only inside
  log messages, so they're still `FUN_*`. A next pass can name them from those
  messages or by matching against the now-open Eclipse ThreadX source.

### Key handlers for the RAM-only prototyping step
| Command | Handler | Args / help |
|---|---|---|
| `rl` / `wl` | `0x807E9A80` / `0x807E9868` | read / write 32-bit address |
| `mf` | `0x807E9A90` | fill memory |
| `dump` / `dumpf` | `0x807EA0F0` / `0x807EA8E4` | dump memory to screen / file |
| `hmpoff` | `0x807EB0E0` | turn off hardware memory protection (0 main, 1 secondary) |
| `fc` | `0x807FDD64` | `<addr> [param]+` call a function |
| `rfilua3` | `0x80140040` | run inline Lua chunk |
| `rficop` | `0x8013C254` | run a monitor command **on the COP CPU** |
| `crash` | `0x803BF298` | force a crash → debug console (`reprintcrash`, `dumpall`, `mfc0`) |
| `rfifwup` | `0x8013D3C4` | firmware update from file |
| `rfiunbrick` | `0x8013873C` | clear the bricked flag |
| `reboot` | `0x807FD1F0` | reboot with a boot config |
| `jtag` | `0x80810F6C` | enable JTAG on mips/cop/arc |
| `flashdump` | `0x8081A5F8` | dump resident flash. Type 2 = `RES_SD_MMC`, with an optional no-ECC flag, **to a file**. This is the full-backup candidate |
| `nandimg` | `0x808187F0` | burn image as-is (dangerous, blocked by our client) |

### The boot stage (ELF @0x940) is a "Patch" loader that boots from MMC
Its section-name strings survive (`-ffunction-sections`), although the section
headers themselves are overwritten by the next ELF. Those names give all 28
functions:
`main PatchMain PatchMmcBoot PatchMmcReadBytes PatchSdRead PatchSdBuildCmd
PatchGetClkDivider PatchAdc{Init,Uninit,ReadValueAvg,GetEvtVersion,GetBatteryVoltage}
PatchSmb136{Init,WriteReg,ReadReg,Set100MaMode,Verify} PatchUart{Init,Write,WriteVarStr}
i2c{Delay,SetScl,SetSda,GetSda,Start,Stop,GetAck,WriteByte}`.
It checks battery voltage and VBUS and sets up the Summit SMB136 charger over
bit-banged I²C. It logs to a **UART** ("Battery normal, VBUS, booting normally at
270"), then reads the main image from **SD/MMC**. So the "NAND" is an MMC-type
device (also `flashdump` type `RES_SD_MMC`). If it's eMMC/SD on the board, the
firmware can in principle be read and rewritten externally, as an unbrick path
independent of JTAG. Confirm on the PCB.

Tooling (installed 2026-12-06, portable, under `F:\tools`):
- Ghidra 12.2 (`F:\tools\ghidra_12.2_PUBLIC`), from the NSA GitHub releases, SHA-256 verified.
- Temurin JDK 25 (`F:\tools\jdk25`). Ghidra 12.2 **requires Java 25**.
- Ghidra settings live in `F:\tools\ghidra-home`. The runner overrides
  `APPDATA`/`LOCALAPPDATA` because Ghidra's OSGi (Felix) script cache failed to
  initialise under the normal `AppData\Roaming` here.

Open the project in the GUI: run `F:\tools\ghidra_12.2_PUBLIC\ghidraRun.bat`, then
use File → Open Project → `F:\ExtraLytro\re\project\lytro_f01.gpr`. Launch it with
`JAVA_HOME=F:\tools\jdk25` and the same `APPDATA` override if it complains.

## Files
| File | What |
|---|---|
| `fwimage.py` | Loads the update file: JSON header, 9 ELFs, segments by virtual address |
| `cmdtable.py` | Finds monitor-command tables (16-byte records `{name, args, help, handler}`) → `commands.tsv` |
| `carve.py` | Writes each ELF and the main app's extra segments to `re/build/` |
| `nametables.py` | Finds `{name, fn}` registration tables (the Lua 5.1 libs) → `nametables.tsv` + labels |
| `labels.py` | `commands.tsv` → Ghidra labels (`cmd_<name>` handlers, `rec_<name>` records) |
| `ghidra/AddSegments.java` | Pre-analysis: maps the 3 extra data/overlay ELFs into the main program |
| `ghidra/LabelCommands.java` | Pre-analysis: creates the command-handler functions with help text as comments |
| `ghidra/NameLuaBindings.java` | Post-analysis: names `rfi.*` C bindings from their `___<name>` registrations |
| `ghidra/rename_only.sh` | Re-applies labels/names to the saved project, no re-analysis |
| `ghidra/NameFromStrings.java` | Post-analysis: names functions from their `__func__` log strings, tags source files, exports TSV |
| `ghidra/run_headless.sh` | Runs all of the above headless |
| `funcmap.py` | Merges the Ghidra export into `functions.tsv` and prints coverage stats |
| `commands.tsv` | **The monitor command map**: every command, handler address, args, help |
| `functions.tsv` | **The function map**: address, name, how it was named, source file |

## Memory map (main program)
| VA | Size | From | Notes |
|---|---|---|---|
| `0x80000180` | 416 B | ELF@0x2940 | exception vectors |
| `0x80000600` | 360 B | ELF@0x2940 | entry `0x80000608` |
| `0x80000A00` | 4.0 MB | ELF@0x2940 | main code + rodata (RWX) |
| `0x803FF280` | 2.4 MB | ELF@0x420540 | data (incl. Lua, ThreadX, NetX) |
| `0x80657780` | 1.9 MB | ELF@0x678A14 | more code/data |
| `0x8081F600` | 78 KB | ELF@0x840868 | R-X, Zoran SDK drivers (NAND/media commands) |
| `0x80832780` | 384 B | ELF@0x840868 | R-- |
| `0xBFC08000` | 3.2 KB | ELF@0x2940 | KSEG1 reset/boot stub |

Separate programs (overlapping addresses): MMC "Patch" boot stage ELF@0x940 at `0x81000400`
(entry `0x81000C9D`, odd = MIPS16e/microMIPS), and 4 coprocessor stubs at
`0xBFC08000` (ELFs @0xCA8740/0xCAC740/0xCB0740/0xCB4740).
