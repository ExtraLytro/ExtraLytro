"""ELM: the relocatable module file format the on-camera loader (cfw/ldr) reads.

A module is linked once at LINK_BASE with --emit-relocs. For every relocation
that points *into the module* we record where it is, what kind of field it
patches, and the target's offset from the module start. At load time the
loader only computes  value = load_base + target_off  and writes that into the
field. References to stock firmware (absolute addresses) are left as linked;
jal to stock code stays valid because modules always load in KSEG0, the same
256 MB segment as the firmware.

File layout (little-endian u32s):
  header  magic 'ELM1', version 1, image_size, mem_size, entry_off, nrel,
          checksum (FNV-1a 32 over image + reloc table), reserved 0
  image   image_size bytes (.text .rodata .data), mem_size >= image_size (.bss zeroed)
  relocs  nrel x { (type << 28) | offset, target_off }
          type 1 = 32-bit word, 2 = jal/j 26-bit field, 3 = HI16 (%hi, with carry), 4 = LO16
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build  # noqa: E402

MAGIC = 0x314D4C45          # "ELM1"
VERSION = 1
LINK_BASE = 0x8F000000      # KSEG0, far from any stock symbol, so in-module targets are unambiguous
HDR = struct.Struct("<8I")
R_WORD, R_26, R_HI16, R_LO16 = 1, 2, 3, 4

# ELF MIPS relocation types
_R_MIPS_32, _R_MIPS_26, _R_MIPS_HI16, _R_MIPS_LO16 = 2, 4, 5, 6
_R_MIPS_PC16, _R_MIPS_JALR, _R_MIPS_NONE = 10, 37, 0
_IGNORE = {_R_MIPS_NONE, _R_MIPS_PC16, _R_MIPS_JALR}


def fnv1a(data: bytes, h=0x811C9DC5) -> int:
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def _sext16(v):
    return v - 0x10000 if v & 0x8000 else v


def elf_relocs(path):
    """[(r_offset, type, sym)] from every SHT_REL section, in file order per section."""
    d = open(path, "rb").read()
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    out = []
    for s in secs:
        if s[1] == 4:
            raise RuntimeError("unexpected RELA section (MIPS o32 uses REL)")
        if s[1] != 9:            # SHT_REL
            continue
        rels = []
        for off in range(s[4], s[4] + s[5], 8):
            r_offset, r_info = struct.unpack_from("<II", d, off)
            rels.append((r_offset, r_info & 0xFF, r_info >> 8))
        out.append(rels)
    return out


def make(name, out_dir=None):
    """Build cfw/<name> as an ELM file. Returns (bytes, info dict)."""
    mod = build.build(name, LINK_BASE, out_dir, emit_relocs=True)
    image = bytearray(mod.blob)
    mem_size = len(image)
    # the image on disk stops at the end of initialised data; .bss is zeroed by the loader
    end_init = max((v for k, v in mod.symbols.items() if k in ("_edata",)), default=None)
    image_size = (end_init - LINK_BASE) if end_init else mem_size
    lo, hi = LINK_BASE, LINK_BASE + mem_size

    def u32(off):
        return struct.unpack_from("<I", image, off)[0]

    def inside(v):
        return lo <= v <= hi

    entries = []
    for rels in elf_relocs(mod.elf):
        pending_hi = {}          # sym -> [site offsets] waiting for their LO16
        last_hi = {}             # sym -> hi field, for LO16s that reuse an earlier %hi
        for r_off, typ, sym in rels:
            if typ in _IGNORE:
                continue
            site = r_off - LINK_BASE
            if not 0 <= site < mem_size:
                continue                         # e.g. relocs in discarded/debug sections
            if typ == _R_MIPS_32:
                v = u32(site)
                if inside(v):
                    entries.append((R_WORD, site, v - LINK_BASE))
            elif typ == _R_MIPS_26:
                w = u32(site)
                v = ((r_off + 4) & 0xF0000000) | ((w & 0x03FFFFFF) << 2)
                if inside(v):
                    entries.append((R_26, site, v - LINK_BASE))
            elif typ == _R_MIPS_HI16:
                pending_hi.setdefault(sym, []).append(site)
            elif typ == _R_MIPS_LO16:
                lo16 = _sext16(u32(site) & 0xFFFF)
                his = pending_hi.pop(sym, [])
                if his:
                    last_hi[sym] = u32(his[0]) & 0xFFFF
                if sym not in last_hi:
                    raise RuntimeError(f"LO16 at {r_off:#x} has no HI16 partner")
                v = ((last_hi[sym] << 16) + lo16) & 0xFFFFFFFF
                if inside(v):
                    for h in his:
                        entries.append((R_HI16, h, v - LINK_BASE))
                    entries.append((R_LO16, site, v - LINK_BASE))
            else:
                raise RuntimeError(f"unsupported relocation type {typ} at {r_off:#x}")
        if any(pending_hi.values()):
            raise RuntimeError(f"HI16 without LO16: {pending_hi}")
    entries.sort(key=lambda e: e[1])
    for t, site, _ in entries:
        if site >= image_size:
            raise RuntimeError(f"relocation in .bss at {site:#x}")
        if site >= 1 << 28:
            raise RuntimeError("module too big for the 28-bit reloc offset")
    rel = b"".join(struct.pack("<II", (t << 28) | site, tgt) for t, site, tgt in entries)
    body = bytes(image[:image_size])
    entry_off = mod.symbols["_start"] - LINK_BASE
    hdr = HDR.pack(MAGIC, VERSION, image_size, mem_size, entry_off, len(entries), fnv1a(body + rel), 0)
    data = hdr + body + rel
    info = {"image_size": image_size, "mem_size": mem_size, "entry_off": entry_off,
            "nrel": len(entries), "symbols": {k: v - LINK_BASE for k, v in mod.symbols.items()
                                              if lo <= v <= hi}, "problems": build.check_blob(mod)}
    return data, info


def parse(data: bytes):
    magic, ver, image_size, mem_size, entry_off, nrel, csum, _ = HDR.unpack_from(data)
    if magic != MAGIC or ver != VERSION:
        raise ValueError("not an ELM1 file")
    body = data[HDR.size:HDR.size + image_size]
    rel = data[HDR.size + image_size:HDR.size + image_size + 8 * nrel]
    if len(rel) != 8 * nrel or fnv1a(body + rel) != csum:
        raise ValueError("ELM checksum/size mismatch")
    relocs = [struct.unpack_from("<II", rel, i * 8) for i in range(nrel)]
    return dict(image_size=image_size, mem_size=mem_size, entry_off=entry_off, body=body, relocs=relocs)


def relocate(data: bytes, base: int) -> bytes:
    """Reference loader in Python: the memory image the C loader must produce."""
    m = parse(data)
    img = bytearray(m["body"] + bytes(m["mem_size"] - m["image_size"]))
    for tw, tgt in m["relocs"]:
        t, site = tw >> 28, tw & 0x0FFFFFFF
        v = (base + tgt) & 0xFFFFFFFF
        w = struct.unpack_from("<I", img, site)[0]
        if t == R_WORD:
            w = v
        elif t == R_26:
            w = (w & 0xFC000000) | ((v >> 2) & 0x03FFFFFF)
        elif t == R_HI16:
            w = (w & 0xFFFF0000) | (((v + 0x8000) >> 16) & 0xFFFF)
        elif t == R_LO16:
            w = (w & 0xFFFF0000) | (v & 0xFFFF)
        else:
            raise ValueError(f"bad reloc type {t}")
        struct.pack_into("<I", img, site, w)
    return bytes(img)


if __name__ == "__main__":
    data, info = make(sys.argv[1])
    out = os.path.join(HERE, "build", f"{sys.argv[1]}.elm")
    open(out, "wb").write(data)
    print(f"{out}: {len(data)} bytes, image {info['image_size']}, mem {info['mem_size']}, "
          f"{info['nrel']} relocs, entry +{info['entry_off']:#x}")
    for p in info["problems"]:
        print("PROBLEM:", p)
