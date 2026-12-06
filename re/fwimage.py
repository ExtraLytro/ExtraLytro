"""Load a Lytro F01 firmware update file (e.g. 1.0a208-u.bin) into a virtual memory map.

Data-only analysis helper: parses the JSON header and the embedded MIPS32-LE ELF
images, and exposes the loaded segments by virtual address. Nothing here talks to
the camera.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass


@dataclass
class Segment:
    vaddr: int
    data: bytes
    memsz: int
    flags: int        # ELF p_flags: 1=X 2=W 4=R
    elf_off: int      # file offset of the owning ELF

    @property
    def end(self) -> int:
        return self.vaddr + len(self.data)


class FirmwareImage:
    def __init__(self, path: str):
        self.raw = open(path, "rb").read()
        end = self.raw.index(b"\x00")
        self.header = json.loads(self.raw[:end].decode())
        self.elfs: list[tuple[int, int]] = []          # (file offset, entry)
        self.segments: list[Segment] = []
        self._load_elfs()

    def _load_elfs(self) -> None:
        d = self.raw
        i = 0
        while (i := d.find(b"\x7fELF", i)) >= 0:
            if d[i + 4] == 1 and d[i + 5] == 1:       # ELFCLASS32, little endian
                (entry, phoff) = struct.unpack_from("<II", d, i + 24)
                phentsize, phnum = struct.unpack_from("<HH", d, i + 42)
                if struct.unpack_from("<H", d, i + 18)[0] == 8:   # EM_MIPS
                    self.elfs.append((i, entry))
                    for k in range(phnum):
                        p = i + phoff + k * phentsize
                        ptype, off, va, _pa, fsz, msz, fl, _al = struct.unpack_from("<8I", d, p)
                        if ptype == 1 and fsz:
                            self.segments.append(Segment(va, d[i + off:i + off + fsz], msz, fl, i))
            i += 4
        self.segments.sort(key=lambda s: s.vaddr)

    # --- address helpers -------------------------------------------------
    def seg_at(self, va: int) -> Segment | None:
        for s in self.segments:
            if s.vaddr <= va < s.end:
                return s
        return None

    def read(self, va: int, n: int) -> bytes:
        s = self.seg_at(va)
        if s is None:
            raise KeyError(hex(va))
        o = va - s.vaddr
        return s.data[o:o + n]

    def u32(self, va: int) -> int:
        return struct.unpack("<I", self.read(va, 4))[0]

    def cstr(self, va: int, maxlen: int = 256) -> str | None:
        s = self.seg_at(va)
        if s is None:
            return None
        o = va - s.vaddr
        e = s.data.find(b"\x00", o, o + maxlen)
        if e < 0:
            return None
        b = s.data[o:e]
        if not b or any(c < 0x09 or (0x0d < c < 0x20) or c > 0x7e for c in b):
            return None
        return b.decode("ascii")

    def find_all(self, needle: bytes):
        """Yield virtual addresses of every occurrence of `needle` in loaded segments."""
        for s in self.segments:
            o = 0
            while (o := s.data.find(needle, o)) >= 0:
                yield s.vaddr + o
                o += 1

    def is_mapped(self, va: int) -> bool:
        return self.seg_at(va) is not None
