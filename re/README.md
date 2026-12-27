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
$PY -I re/candidates.py                                              # name-bearing strings -> re/build/candidates.tsv
./re/ghidra/run_headless.sh                                          # Ghidra project + naming passes + export (~3 min)
$PY -I re/luainfer.py                                                # Lua C API by call-order -> re/lua_api_labels.tsv
$PY -I re/labels.py && ./re/ghidra/rename_only.sh                    # fold curated + Lua API labels back in
$PY -I re/funcmap.py                                                 # -> re/functions.tsv (+ summary)
$PY -I re/cmddoc.py                                                  # -> re/MONITOR_COMMANDS.md
./re/ghidra/callgraph.sh                                             # -> re/build/callgraph_main.tsv (read-only)
```

After changing a labelling script, `./re/ghidra/rename_only.sh` re-applies labels
and names to the saved project without re-running auto-analysis.

## What the map contains so far (counted 2026-12-26)
- **9,386 functions** in the main program (Ghidra auto-analysis). The committed
  `functions.tsv` has **857 named (9.1%)**; its `name_source` column says which pass named
  each one:
  | Source | Count | How |
  |---|---|---|
  | `command` | 470 | monitor-command handlers `cmd_<name>`, help text as comment (486 commands; see `MONITOR_COMMANDS.md`) |
  | `name_table` | 115 | Lua 5.1.4 library functions (`luaB_print`, `str_format`, …) from their `luaL_Reg` tables |
  | `lua_api` | 69 | Lua C API / lauxlib (`lua_setfield`, `luaL_checkinteger`, …) by `luainfer.py`: callee-order templates from the Lua 5.1.4 libs, voting, a source-order (LIS) check, then gap fill. Each checked against its own callees |
  | `calls` | 58 | `NameFromCalls.java`: the call just before a `"Foo failed"` log whose return value (v0, delay-slot aware) feeds the branch, by majority vote; plus ThreadX/NetX services that carry their own name string (`_tx_queue_send`, `nx_tcp_socket_delete`, …) |
  | `lua_binding` | 26 | `rfi.*` Lua bindings `rfi_<name>` from `___<name>` registrations (`___monitor` etc. still unresolved) |
  | `func_string` / `log_prefix` | 24 / 10 | `NameFromStrings.java`: `__func__` strings and `RfiFoo():` log prefixes, filtered by a function-name shape check |
  | `curated` | 57 | `curated_labels.tsv`, hand-checked with evidence: `LogPrintf` (634 format strings), `RfiAssertFailed` (793 sites), `SdkAssertFailed` (332), `strlen`, `strcmp`, Lua internals (`luaS_newlstr`, `luaG_runerror`, `luaH_new`, `luaC_step`, …) |
  | `rtos_file` | 19 | ThreadX services, from the source file names they assert with (`rtos_names.py`) |
  | `callback_table` / other | 9 | event callback tables |
- **1,943 functions grouped into per-source-file namespaces** (e.g. `RfiCapture::`,
  `RfiGestures::`, `RfiCF001B::`, the lens driver) from the assert file paths.
  Coverage is biggest in control/modes (297), system/coach (128), metadata (102)
  and widgets (100).
- **Scanner fix (2026-12-06):** `cmdtable.py` dropped any table whose *first*
  record had a one-letter name. The Zoran SDK's main debug table (`0x807FAB20`,
  166 commands: `fc`, `sym`/`dis`, `md5sum`, `reboot`, `jtag`, `gpioset`, DDR
  tests, calibrations…) starts with a placeholder `p`, so it was missing. It now
  judges the whole run; the new dangerous ones are in `extralytro/safety.py`.
- **Call graph**: 50,998 call sites exported to `re/build/callgraph_main.tsv`.
- **The four COP ELFs** (`0xBFC08000`, with symbol tables) are Green Hills-built
  audio-codec kernels (psychoacoustic masking, NMR, DCT/FFT). They aren't part of
  the imaging path and can be ignored for CFW work.
- **Symbol-file lead:** the monitor's `sym`/`dis` commands and `!dumpstack` read an
  nm-style map from `A:\Main.sort.txt` (`.adr`/`.oft`/`.str`) or
  `\RESOURCE\main.sort.txt`. Those files aren't on this unit's A: drive, but a dev
  unit or another firmware dump that has them would give the full symbol table.
- Most ThreadX/NetX/Zoran SDK functions carry **no symbols** and are still `FUN_*`.
  The next pass is matching against the now-open Eclipse ThreadX/NetX source
  (same call-order technique as `luainfer.py`).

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

Tooling (portable; `<tools>` is wherever you unpack it):
- Ghidra 12.2 (`<tools>\ghidra_12.2_PUBLIC`), from the NSA GitHub releases, SHA-256 verified.
- Temurin JDK 25 (`<tools>\jdk25`). Ghidra 12.2 **requires Java 25**.
- Ghidra settings live in `<tools>\ghidra-home`. The runner overrides
  `APPDATA`/`LOCALAPPDATA` because Ghidra's OSGi (Felix) script cache failed to
  initialise under the normal `AppData\Roaming`.

Open the project in the GUI: run `<tools>\ghidra_12.2_PUBLIC\ghidraRun.bat`, then
use File → Open Project → `re\project\lytro_f01.gpr`. Launch it with
`JAVA_HOME=<tools>\jdk25` and the same `APPDATA` override if it complains.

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
| `candidates.py` | Finds name-bearing strings (own-name literals, `"Foo failed"`, assert/format strings, `lua_strings.tsv`) → `re/build/candidates.tsv` |
| `lua_strings.tsv` | Reviewed Lua 5.1.4 error message → function table used by `candidates.py` |
| `ghidra/NameFromCalls.java` | Post-analysis: names functions from `candidates.tsv` (own-name strings, failed-call callees) and reports logger/assert targets |
| `luainfer.py` | Infers Lua C API / lauxlib names from library call-order templates → `lua_api_labels.tsv` |
| `curated_labels.tsv` | Hand-verified names with evidence (loggers, asserts, libc, Lua internals) |
| `ghidra/ExportCallGraph.java`, `ghidra/callgraph.sh` | Read-only call-graph export → `re/build/callgraph_main.tsv` |
| `ghidra/run_headless.sh` | Runs all of the above headless |
| `funcmap.py` | Merges the Ghidra export into `functions.tsv` and prints coverage stats |
| `disasm.py` | `python -I re/disasm.py <addr or name> [n]`: capstone disassembly with function names and string targets |
| `cmddoc.py` | Generates `MONITOR_COMMANDS.md` with each command's safety class from `extralytro/safety.py` |
| `MONITOR_COMMANDS.md` | **The monitor command reference**, grouped by table |
| `threads.tsv`, `mmio.tsv` | Thread names by creation site; peripheral base histogram (see `BRAIN_MAP.md`) |
| `ghidra/decompile.sh`, `jumptables.py`, `callargs.py`, `findimm.py`, `strings_near.py`, `mmio.py`, `xref.py` | Offline helpers used for `BRAIN_MAP.md` |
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
