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

## Next (step 3): a file loader
Uploading word by word is fine for a few hundred bytes. The next module should
open `I:\extralytro\<module>.bin` with the stock file API and copy it into a
block itself, so larger modules load in one `fc`.
