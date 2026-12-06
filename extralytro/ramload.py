"""Load native code into the camera's RAM and run it, without touching flash.

Uses only stock monitor commands (verified offline in the 1.0a208 image):
  fc <addr> [args]   call a function; prints "Possible return value: %d"
  wl <addr> <val>    write a 32-bit word (address hex, value 0x../0b../decimal)
  rl <addr>          read a 32-bit word; prints "0x<addr> = 0x<val>"
Sequence for a module:
  1. SysAlloc a block from the firmware's own heap (so nothing else is using it)
  2. build the module linked at that address (cfw/build.py)
  3. wl every word, then rl every word back and compare
  4. write back the D-cache and invalidate the I-cache over the block
  5. fc <entry> [args]
  6. SysFree the block (unless the caller keeps it)
A reboot clears all of it. Every write is confined to a block this loader
allocated; anything else raises before a command is sent.
"""
from __future__ import annotations

import logging
import re
import time

log = logging.getLogger("extralytro.ramload")

# stock 1.0a208 addresses: keep in step with cfw/stock.ld (tests check that)
SYS_ALLOC = 0x801C739C
SYS_FREE = 0x801C7A68
DCACHE_WB_INV_RANGE = 0x803C6EBC
ICACHE_INV_RANGE = 0x803C6BD0
# SysAlloc/SysFree record a source file + line for leak tracking. Point it at a
# string that already lives in the firmware so it stays valid after we return.
ALLOC_FILE = 0x807F55FC          # "Zcam/Zmisc/Monitor/Basic.c"
ALLOC_FILE_TEXT = "Zcam/Zmisc/Monitor/Basic.c"
ALLOC_LINE = 0xE1C0              # distinctive, so our blocks are recognisable in heap dumps

LDR_ERRORS = {-1: "open failed", -2: "short header", -3: "not an ELM1 file", -4: "bad sizes",
              -5: "SysAlloc failed", -6: "short read", -7: "checksum mismatch", -8: "bad relocation"}

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_LOGMSG = re.compile(r"\[\d{8}\.\d{6}\][^\n]*\n?")
_RET = re.compile(r"Possible return value:\s*(-?\d+)")
_FC_ERR = re.compile(r"No parameters were specified|Wrong number of arguments|Function matching '.*' was not found")


class RamLoadError(RuntimeError):
    pass


def clean(text: str) -> str:
    return _LOGMSG.sub("", _ANSI.sub("", text))


class RamLoader:
    def __init__(self, cam, *, poll=0.15, tries=20):
        self.cam = cam
        self.poll, self.tries = poll, tries
        self.blocks: dict[int, int] = {}       # raw pointer -> size
        self.last_output = ""                  # cleaned UART text of the last command

    # ---- monitor primitives -------------------------------------------------
    def _drain(self):
        self.cam.read_uart()

    def _until(self, cmd: str, pattern: re.Pattern, fail: re.Pattern | None = None) -> re.Match:
        """Send cmd, then keep reading UART until pattern shows up."""
        self._drain()
        text = self.cam.shell(cmd)
        for _ in range(self.tries):
            t = self.last_output = clean(text)
            if fail is not None and (e := fail.search(t)):
                raise RamLoadError(f"{cmd!r}: {e.group(0)}")
            if m := pattern.search(t):
                return m
            time.sleep(self.poll)
            text += self.cam.read_uart()
        raise RamLoadError(f"no answer to {cmd!r}; got {clean(text)[-200:]!r}")

    @staticmethod
    def fc_arg(v) -> str:
        """Encode one fc argument so it arrives intact.

        cmd_fc parses a "0x.." argument with sscanf("%li"): signed, so anything
        >= 0x80000000 (every KSEG0 address!) saturates to 0x7FFFFFFF. Learned
        the hard way on 2026-12-06 (SysFree got 0x7FFFFFFF -> "Allocator - pool
        not found" halt). Plain decimal isn't a number at all (it's looked up as
        a symbol name). "0b.." is summed bit by bit, unsigned, so it is exact.
        The call target itself is parsed with %lX and is fine as hex.
        """
        if isinstance(v, str):
            # fc copies a quoted argument into a temporary buffer and passes a pointer
            if not v or any(c in v for c in "\"' \t\r\n"):
                raise RamLoadError(f"can't pass {v!r} through fc (no quotes or whitespace)")
            return f'"{v}"'
        v &= 0xFFFFFFFF
        return f"0x{v:X}" if v < 0x80000000 else f"0b{v:b}"

    def fc(self, addr: int, *args: int) -> int:
        """Call a function; returns its v0 as an unsigned 32-bit value."""
        argv = " ".join(self.fc_arg(a) for a in args)
        cmd = f"fc 0x{addr:X}" + (f" {argv}" if argv else "")
        m = self._until(cmd, _RET, _FC_ERR)
        return int(m.group(1)) & 0xFFFFFFFF

    def rl(self, addr: int) -> int:
        pat = re.compile(rf"0x0*{addr:X}\s*=\s*0x([0-9A-Fa-f]+)")
        return int(self._until(f"rl 0x{addr:X}", pat).group(1), 16)

    def _owned(self, addr: int, n: int = 4) -> bool:
        return any(p <= addr and addr + n <= p + s for p, s in self.blocks.items())

    def wl(self, addr: int, value: int):
        if addr % 4 or not self._owned(addr):
            raise RamLoadError(f"refusing to write {addr:#x}: not inside a block this loader allocated")
        self._drain()
        self.cam.shell(f"wl 0x{addr:X} 0x{value & 0xFFFFFFFF:X}")

    # ---- heap -------------------------------------------------------------
    def alloc(self, size: int) -> int:
        p = self.fc(SYS_ALLOC, 0, size, 0, ALLOC_FILE, ALLOC_LINE)
        if p == 0 or not 0x80000000 <= p < 0x90000000:
            raise RamLoadError(f"SysAlloc({size}) returned {p:#x}")
        self.blocks[p] = size
        log.info("allocated %d bytes at %#x", size, p)
        return p

    def free(self, p: int):
        if p not in self.blocks:
            raise RamLoadError(f"{p:#x} was not allocated by this loader")
        self.fc(SYS_FREE, 0, p, ALLOC_FILE, ALLOC_LINE)
        del self.blocks[p]
        log.info("freed %#x", p)

    def free_all(self):
        for p in list(self.blocks):
            self.free(p)

    # ---- modules ----------------------------------------------------------
    def upload(self, base: int, words: list[int], verify=True):
        for i, w in enumerate(words):
            self.wl(base + 4 * i, w)
        if verify:
            bad = [(base + 4 * i, w, got) for i, w in enumerate(words)
                   if (got := self.rl(base + 4 * i)) != w]
            if bad:
                a, want, got = bad[0]
                raise RamLoadError(f"{len(bad)} word(s) did not stick, first {a:#x}: wrote {want:#x}, read {got:#x}")

    def sync_caches(self, base: int, size: int):
        self.fc(DCACHE_WB_INV_RANGE, base, size)
        self.fc(ICACHE_INV_RANGE, base, size)

    def load(self, build_fn, name: str):
        """Allocate, build at the block's address, upload, verify, sync caches.
        build_fn(name, base) -> object with .blob/.words/.base/.symbols (cfw.build.build)."""
        size = len(build_fn(name, 0x80000000).blob)     # size doesn't depend on base
        p = self.alloc(size + 32)
        base = (p + 15) & ~15
        mod = build_fn(name, base)
        if base + len(mod.blob) > p + size + 32:
            raise RamLoadError("module grew when relinked")
        self.upload(base, mod.words)
        self.sync_caches(base, len(mod.blob))
        mod.block = p
        return mod

    def load_elm(self, ldr, path: str):
        """Have the on-camera ldr module (already loaded with load()) read an ELM
        file from storage, relocate it into a fresh block, and sync caches.
        Returns a namespace with block/base/entry/mem_size."""
        from types import SimpleNamespace
        r = self.fc(ldr.base, path)
        if r >= 0xFFFFFF00:
            code = r - (1 << 32)
            raise RamLoadError(f"ldr failed on {path}: error {code} ({LDR_ERRORS.get(code, '?')})")
        info = [self.rl(ldr.symbols["ldr_info"] + 4 * i) for i in range(6)]
        if info[0] != 1 or info[3] != r:
            raise RamLoadError(f"ldr_info inconsistent: {[hex(x) for x in info]}")
        self.blocks[info[1]] = info[4] + 32
        mod = SimpleNamespace(path=path, block=info[1], base=info[2], entry=info[3],
                              mem_size=info[4], nrel=info[5])
        log.info("ldr loaded %s at %#x (entry %#x, %d relocs)", path, mod.base, mod.entry, mod.nrel)
        return mod

    def run_entry(self, entry: int, *args) -> int:
        if not self._owned(entry):
            raise RamLoadError(f"refusing to call {entry:#x}: not inside a block this loader allocated")
        return self.fc(entry, *args)

    def run(self, mod, *args: int) -> int:
        if not self._owned(mod.base):
            raise RamLoadError(f"refusing to call {mod.base:#x}: not inside a block this loader allocated")
        return self.fc(mod.base, *args)
