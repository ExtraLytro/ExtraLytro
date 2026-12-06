"""Build a RAM module for the stock F01 firmware, linked at a given address.

    python -I cfw/build.py hello 0x80900000      -> cfw/build/hello_80900000.bin (+ .elf, .map)

The module is linked absolute at BASE (the block SysAlloc returned on the
camera), so it has to be rebuilt for every new address; that takes well under
a second. Compiler: Zig's bundled clang (mipsel, MIPS32r1 like the 4KEc-class
main CPU), found at $ZIG or F:/tools/zig/zig.exe.

Flags that matter on this target:
  -G0 / -mno-gpopt   never use $gp-relative data: $gp belongs to the firmware
  -mno-abicalls -fno-pic  plain absolute code, no GOT
  (calls use plain jal, which only reaches the caller's own 256 MB segment, so
   BASE must be in KSEG0 0x80000000-0x8FFFFFFF like the firmware; checked below.
   clang ignored -mlong-calls here.)
  -msoft-float       no FPU use
"""
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ZIG = os.environ.get("ZIG", "F:/tools/zig/zig.exe")
CFLAGS = ["-target", "mipsel-freestanding-none", "-mcpu=mips32", "-Os", "-ffreestanding",
          "-fno-builtin", "-nostdlib", "-fno-pic", "-mno-abicalls", "-G0", "-mno-gpopt",
          "-msoft-float", "-fno-stack-protector", "-fno-unwind-tables",
          "-fno-asynchronous-unwind-tables", "-Wall", "-Werror"]


class Module:
    def __init__(self, name, base, blob, elf, symbols):
        self.name, self.base, self.blob, self.elf, self.symbols = name, base, blob, elf, symbols

    @property
    def words(self):
        b = self.blob + bytes(-len(self.blob) % 4)
        return list(struct.unpack(f"<{len(b) // 4}I", b))


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r.stdout


def elf_symbols(path):
    """{name: value} for defined symbols, read straight from the ELF32-LE file."""
    d = open(path, "rb").read()
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    out = {}
    for s in secs:
        if s[1] != 2:          # SHT_SYMTAB
            continue
        strtab = secs[s[6]]
        for off in range(s[4], s[4] + s[5], 16):
            nm, val, size, info, other, shndx = struct.unpack_from("<IIIBBH", d, off)
            if nm and shndx != 0:
                end = d.index(b"\0", strtab[4] + nm)
                out[d[strtab[4] + nm:end].decode()] = val
    return out


def build(name, base, out_dir=None, emit_relocs=False):
    if base % 16:
        raise ValueError("base must be 16-byte aligned")
    src_dir = os.path.join(HERE, name)
    out_dir = out_dir or os.path.join(HERE, "build")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, f"{name}_{base:08x}")
    srcs = [os.path.join(src_dir, f) for f in sorted(os.listdir(src_dir)) if f.endswith((".c", ".S"))]
    objs = []
    for s in srcs:
        o = os.path.join(out_dir, f"{name}_{os.path.splitext(os.path.basename(s))[0]}.o")
        _run([ZIG, "cc", *CFLAGS, "-I", os.path.join(HERE, "include"), "-c", s, "-o", o])
        objs.append(o)
    # zig cc filters linker flags (no --defsym), so link with its lld directly
    _run([ZIG, "ld.lld", "-m", "elf32ltsmip", "-static", "-nostdlib", "--no-relax",
          "-T", os.path.join(HERE, "link.ld"), "-L", HERE, f"--defsym=BASE={base:#x}",
          *(["--emit-relocs"] if emit_relocs else []),
          f"-Map={stem}.map", *objs, "-o", stem + ".elf"])
    _run([ZIG, "objcopy", "-O", "binary", stem + ".elf", stem + ".bin"])
    blob = open(stem + ".bin", "rb").read()
    syms = elf_symbols(stem + ".elf")
    # the image we upload runs to _end, so .bss arrives zeroed
    blob += bytes(syms["_end"] - base - len(blob))
    if syms.get("_start") != base:
        raise RuntimeError(f"_start is at {syms.get('_start')!r}, expected {base:#x}")
    return Module(name, base, blob, stem + ".elf", syms)


def check_blob(mod):
    """Reject code that would break inside the firmware: any $gp use, or a
    module so big that uploading it word by word is silly."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    text_end = mod.symbols.get("_etext", mod.base + len(mod.blob))
    problems = []
    if not 0x80000000 <= mod.base < 0x90000000:
        problems.append(f"base {mod.base:#x} is outside KSEG0 0x80000000-0x8FFFFFFF (jal can't reach the firmware)")
    for ins in md.disasm(mod.blob, mod.base):
        if ins.address >= text_end:
            break
        if "$gp" in ins.op_str:
            problems.append(f"{ins.address:#x}: {ins.mnemonic} {ins.op_str} (uses $gp)")
    if len(mod.blob) > 64 * 1024:
        problems.append(f"blob is {len(mod.blob)} bytes; use a file loader instead")
    return problems


if __name__ == "__main__":
    m = build(sys.argv[1], int(sys.argv[2], 16))
    probs = check_blob(m)
    print(f"{m.name}: {len(m.blob)} bytes at {m.base:#010x}, _start={m.symbols['_start']:#x}")
    for p in probs:
        print("PROBLEM:", p)
    sys.exit(1 if probs else 0)
