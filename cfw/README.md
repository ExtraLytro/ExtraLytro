# cfw/ — native code modules that run from the camera's RAM

Step 2 of [OPEN_FIRMWARE.md](../OPEN_FIRMWARE.md) §5: prove that our own MIPS
code runs on the stock firmware, **without writing flash**.

**Confirmed on hardware 2026-12-06** (camera A100000000, fw 1.0a208):
```
loaded at 0x80c69eb0 (block 0x80c69eb0), 148 bytes verified
ExtraLytro: hello from RAM at 0x80c69eb0, arg=1234
Possible return value: 1280902354
returned 0x4c5904d2
hello_ran = 0xc0de04d2
block freed
```
No crash, no reboot. A module is uploaded
into a heap block with monitor commands, called once, and freed. A reboot
always returns the camera to stock.

## Pieces
| File | What |
|---|---|
| `stock.ld` | Addresses of stock functions (fw 1.0a208 only), each with its evidence |
| `include/stock.h` | Their prototypes |
| `link.ld` | Module layout: entry `_start` first, linked at `BASE` |
| `build.py` | `build(name, base)`: Zig clang → absolute MIPS32-LE image padded through `.bss`; `check_blob()` rejects `$gp` use and non-KSEG0 bases |
| `emu.py` | Unicorn MIPS emulator with the stock functions as Python stubs (tests only) |
| `hello/hello.c` | The first module: logs a line, sets `hello_ran`, returns `0x4C59xxxx` |
| `../extralytro/ramload.py` | `RamLoader`: alloc → wl → rl verify → cache sync → fc → free |
| `../scripts/ramrun.py` | CLI around it, with a read-only preflight |
| `../tests/test_ramload.py` | Build, emulator and fake-camera tests (13) |
| `elm.py` | **ELM** relocatable module files: `make(name)`, `parse()`, and a Python reference `relocate()` |
| `ldr/ldr.c` | On-camera loader: `fc <ldr> "I:\XLYTRO\X.ELM"` → open, check, SysAlloc, read, relocate, zero `.bss`, sync caches → entry address |
| `reltest/reltest.c` | Test module using every relocation kind (pointer tables, internal `jal`, `%hi`/`%lo`, `.bss`) |
| `../extralytro/camfiles.py` | `put_file()`: write a file to `I:` through Lua and read it back; `reset_lua()`, `mkdir()`; `list_dir()`, `clean_scratch()` (guarded deletes in `I:\XLYTRO` only) |
| `../scripts/elmrun.py` | Build ELM → preflight → upload → load `ldr` → `ldr` loads the ELM → run → free |
| `../scripts/camclean.py` | List / delete what we left in `I:\XLYTRO` |
| `../tests/test_elm.py` | ELM, C loader (vs. the reference, error paths), upload and cleanup tests (11) |

Toolchain: Zig 0.17.1 at `F:\tools\zig` (official zip, SHA-256 checked against
ziglang.org's index). `zig cc -target mipsel-freestanding-none -mcpu=mips32`,
linked with `zig ld.lld`. Override the path with `$ZIG`.

## What we verified offline (stock image, `re/disasm.py`)
- **`fc <addr|name> [args]`** (handler `0x807FDD64`, table `0x807FAB20`): up to 10
  args. **Argument parsing is a trap:** `0x…` goes through `sscanf("%li")`, which
  is *signed*, so any value ≥ `0x80000000` (every KSEG0 address) saturates to
  `0x7FFFFFFF`. `0b…` is summed bit by bit and is exact. A bare decimal token is
  looked up as a *symbol name*, not parsed as a number. Quoted strings are copied
  into a SysAlloc'd buffer and passed as a pointer. The target itself is parsed
  with `%lX` (unsigned) and is fine. `RamLoader.fc_arg` sends `0x…` below
  `0x80000000` and `0b…` above. Calls with o32 conventions
  (args 5+ on the stack) and prints `Possible return value: %d` via LogPrintf.
- **`wl <addr> <val>`** (`0x807E9868`): address via `%lX`; value `0x…`/`0b…`/decimal;
  silent on success. **`rl <addr>`** prints `0x<addr> = 0x<val>`.
- **SysAlloc** `0x801C739C (pool, size, flags, file, line)`: what `fc` itself uses for
  string args, with pool 0. **SysFree** `0x801C7A68 (pool, ptr, file, line)`.
- **Cache helpers** at `0x803C68D8…0x803C6EBC`, identified by their `cache`
  instructions: D-cache Hit_Writeback_Inv range, I-cache Hit_Invalidate range,
  I-cache index-invalidate all. `wl` writes through the D-cache, so without these
  the CPU could fetch stale bytes.

## Camera session (≈10 minutes, Wi-Fi)
Prereqs: camera on, Wi-Fi joined (10.100.1.1), battery reasonably charged.

1. **Preflight, read-only.** Checks the firmware version, then compares the first
   4 words of every stock function in `stock.ld` (and the allocator's file
   string) between the camera's RAM and the image. Nothing is written or called.
   ```
   .venv/Scripts/python scripts/ramrun.py hello --check-only
   ```
   Any `MISMATCH` → stop; the map doesn't match this camera.
2. **Hello world.**
   ```
   .venv/Scripts/python scripts/ramrun.py hello 1234 -v
   ```
   Expected:
   ```
   loaded at 0x8xxxxxx0 (block …), 148 bytes verified
   ExtraLytro: hello from RAM at 0x8xxxxxx0, arg=1234
   Possible return value: 1280902354
   returned 0x4c5904d2
   hello_ran = 0xc0de04d2
   block freed
   ```
3. If anything goes wrong the worst case is a crash/reboot back to stock (the
   same recovery seen with the calibration-blob crash). Note what was printed
   and the CRASH*.LOG it leaves on I:.

### First attempt: what went wrong (2026-12-06)
The first run executed the module correctly, then **halted the camera** on the
SysFree call (`CRASH005.LOG`: `***Allocator - pool not found ***`, line 57792 =
our `0xE1C0` marker). Cause: the pointer arguments were sent as `0x…` and
clamped to `0x7FFFFFFF` (see above). The cache calls had targeted the wrong
address too; the code only ran because the freshly allocated block had no stale
cache lines. The camera rebooted to stock on its own in ~5 s. Fixed by the
`0b…` encoding; `tests/test_ramload.py` now models `fc`'s real parser and
reproduces the halt with the old encoding.

### Still unverified
- Heap blocks so far: `0x80aa8ef0`, `0x80c69eb0` (KSEG0, 16-byte aligned).
- Output can lag a command; the loader polls `read_uart` until the expected
  line appears (tested with the fake camera's lag mode).
- LogPrintf's format support beyond `%x`/`%u`/`%d`/`%s` is unverified, so modules
  stick to those.

## Step 3: modules from files (ELM + ldr), confirmed on hardware 2026-12-06
```
.venv/Scripts/python scripts/elmrun.py reltest 10            # upload + load + run
.venv/Scripts/python scripts/elmrun.py reltest 3 --no-upload  # file already on I:
```
Result on the camera, identical to the emulator for both runs:
`reltest: n=10 last=xor counter=10 v=0x8f4c5b88`, returned `0x9d783c0b`.

**ELM format** (`elm.py`): modules are linked once at `0x8F000000` with
`--emit-relocs`. For each relocation that points inside the module, the build
records the site, the field kind (32-bit word / `jal` / `%hi` with carry / `%lo`)
and the target's offset, pairing `%hi` with its `%lo` the way the linker does.
The loader only adds the block address. References to stock code stay absolute
(`jal` reaches them because modules always load in KSEG0). A FNV-1a checksum
covers image and relocations. `tests/test_elm.py` checks that relocating gives
byte-identical output to linking directly at 4 different addresses, for every
module.

**ldr** (`ldr/ldr.c`, 1.5 KB, uploaded with `wl` once per boot) uses the Lua
port's C-library shim (`l_fopen/l_fread/l_fseek/l_fclose` in `stock.ld`).
Errors come back as negative return values (`-1` open … `-8` bad relocation,
see `ramload.LDR_ERRORS`); on error it frees its block and closes the file.

**Writing files to I: through Lua** (`extralytro/camfiles.py`), measured:
- Commands over ~500 chars are split, leaving the Lua console waiting for the
  rest of a chunk (`>>` prompt) and corrupting later commands. `rfilua3 ]] )`
  clears it (closes any long string, then a real syntax error drops the buffer).
  Uploads cap commands at 400 chars (~100 bytes of data each).
- `f:seek()` always "fails" (`nil, "No error"`): the shim's fseek returns the new
  position, which Lua's `f_seek` treats as an error code.
- Reopening a file in `"ab"` failed (`DirectFsFileOpen: uiStatus = 0x6`) while
  another handle was open. So the upload keeps one handle in a Lua global
  across commands (`XLYF`): open `"wb"`, write chunks, close; then the file is
  downloaded and compared byte for byte.
- Firmware log lines can be spliced into the middle of our output lines.

**Cleaning up** (`scripts/camclean.py`, `camfiles.clean_scratch()`): uploads go
to `I:\XLYTRO` and stay there (so `--no-upload` works). This Lua build has no
`os` library, so the only way to delete is the monitor's `del`, which
`safety.py` blocks in general. The wrappers allow it in exactly one case: a
plain file directly in `I:\XLYTRO` (8.3 name, no wildcards), or that folder once
it is empty. Each delete is preceded by a `dir` showing the target is a file of
ours, and followed by a `dir` showing it gone. (`dir` of a missing folder prints
"Can't change to …" and then lists the *current* folder, so that case is
treated as "not there".) Run on 2026-12-06: removed `RELTEST.ELM`, `T.BIN` and
the folder; no new `CRASH*.LOG`.
```
.venv/Scripts/python scripts/camclean.py            # list
.venv/Scripts/python scripts/camclean.py --delete   # delete files, then the folder
```

## Next
- A bigger first real module: e.g. one that adds a monitor command or a Lua
  function (the `luaL_Reg`/`lua_pushcclosure` addresses are already mapped).
- Load `ldr` itself from a file through Lua? Not possible (Lua can't call native
  code), so `ldr` stays a word-by-word upload (~2 min) until the persistence step.
