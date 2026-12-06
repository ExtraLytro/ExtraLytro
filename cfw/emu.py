"""Run a RAM module in a MIPS32-LE emulator (Unicorn) with the stock firmware
functions from cfw/stock.ld replaced by Python stubs. Offline testing only: it
checks that the module calls what it should, with sane arguments, and returns;
it says nothing about the real firmware's behaviour.
"""
import re
import struct

import unicorn as uc
from unicorn import mips_const as M

RAM_BASE, RAM_SIZE = 0x80000000, 0x01000000 * 2     # 32 MB of KSEG0 for the module + stack
STACK_TOP = 0x81F00000
RETURN_TRAP = 0x81FFF000                            # $ra for the top-level call


def stock_addresses(ld_path):
    """{name: address} from the PROVIDE(...) lines of cfw/stock.ld."""
    out = {}
    for m in re.finditer(r"PROVIDE\((\w+)\s*=\s*(0x[0-9a-fA-F]+)\)", open(ld_path).read()):
        out[m.group(1)] = int(m.group(2), 16)
    return out


def _cstr(mu, addr, limit=512):
    b = bytes(mu.mem_read(phys(addr), limit))
    return b.split(b"\0", 1)[0].decode("latin-1")


def c_format(mu, fmt, args):
    """Minimal printf: %d %u %x %X %s %c %% with optional width/flags/l."""
    out, it = [], iter(args)

    def conv(m):
        spec, kind = m.group(0), m.group(2)
        if kind == "%":
            return "%"
        v = next(it)
        if kind == "s":
            return _cstr(mu, v)
        if kind == "c":
            return chr(v & 0xFF)
        if kind == "d" or kind == "i":
            v = v - (1 << 32) if v & 0x80000000 else v
        pyspec = "%" + m.group(1).replace("l", "") + ("d" if kind in "iu" else kind)
        return pyspec % v
    out.append(re.sub(r"%([-0 #+]*\d*l?)([diuxXsc%])", conv, fmt))
    return "".join(out)


def phys(va):
    """Unicorn's MIPS CPU translates KSEG0/KSEG1 like the real one (strip the
    top 3 bits), so memory is mapped and accessed at the physical address."""
    return va & 0x1FFFFFFF


class Emu:
    def __init__(self, stock, image=None):
        """stock: {name: addr}. image: optional re/fwimage.FirmwareImage whose
        main-CPU segments are copied in, so reads of firmware memory (rl) see
        the real bytes. Stock functions never run either way: the hook handles
        the call and returns straight to $ra."""
        self.mu = uc.Uc(uc.UC_ARCH_MIPS, uc.UC_MODE_MIPS32 + uc.UC_MODE_LITTLE_ENDIAN)
        self.mu.mem_map(phys(RAM_BASE), RAM_SIZE)
        self.stock = stock
        self.by_addr = {a: n for n, a in stock.items()}
        self.log = []          # LogPrintf output
        self.calls = []        # (name, args)
        self.heap = 0x81000000
        self.allocs = set()
        self.cache_ops = []
        self.files = {}        # fake storage: "I:\X.ELM" (case-insensitive) -> bytes
        self.handles = {}      # FILE* -> [name, pos, mode]
        self.next_handle = 0x81F80000
        self.alloc_skew = 8    # SysAlloc results are 8-aligned, not 16, like many allocators
        if image is not None:
            for seg in image.segments:
                if RAM_BASE <= seg.vaddr and seg.vaddr + len(seg.data) <= 0x81000000:
                    self.mu.mem_write(phys(seg.vaddr), bytes(seg.data))
        self.mu.mem_write(phys(RETURN_TRAP), struct.pack("<II", 0x03E00008, 0))
        self.mu.hook_add(uc.UC_HOOK_CODE, self._on_code)

    def _arg(self, i):
        if i < 4:
            return self.mu.reg_read((M.UC_MIPS_REG_A0, M.UC_MIPS_REG_A1, M.UC_MIPS_REG_A2, M.UC_MIPS_REG_A3)[i])
        sp = self.mu.reg_read(M.UC_MIPS_REG_SP)
        return struct.unpack("<I", self.mu.mem_read(phys(sp + 4 * i), 4))[0]

    def _on_code(self, mu, addr, size, _):
        if addr == RETURN_TRAP:
            mu.emu_stop()
            return
        name = self.by_addr.get(addr)
        if name is None:
            return
        args = [self._arg(i) for i in range(8)]
        self.calls.append((name, args[:5]))
        ret = 0
        if name == "LogPrintf":
            fmt = _cstr(mu, args[0])
            self.log.append(c_format(mu, fmt, args[1:]))
        elif name == "SysAlloc":
            ret = self.heap + self.alloc_skew
            self.heap += (args[1] + self.alloc_skew + 63) & ~31
            self.allocs.add(ret)
        elif name == "SysFree":
            self.allocs.discard(args[1])
        elif name == "strlen":
            ret = len(_cstr(mu, args[0], 4096))
        elif name == "l_fopen":
            path, mode = _cstr(mu, args[0]).upper(), _cstr(mu, args[1])
            if mode[:1] == "r" and path not in self.files:
                ret = 0
            else:
                if mode[:1] == "w":
                    self.files[path] = b""
                ret = self.next_handle
                self.next_handle += 0x40
                self.handles[ret] = [path, 0, mode]
        elif name == "l_fread":
            h = self.handles[args[3]]
            data = self.files[h[0]]
            n = args[1] * args[2]
            chunk = data[h[1]:h[1] + n]
            mu.mem_write(phys(args[0]), chunk)
            h[1] += len(chunk)
            ret = len(chunk) // args[1] if args[1] else 0
        elif name == "l_fseek":
            h = self.handles[args[0]]
            off = args[1] - (1 << 32) if args[1] & 0x80000000 else args[1]
            h[1] = {0: 0, 1: h[1], 2: len(self.files[h[0]])}[args[2]] + off
            ret = h[1]
        elif name == "l_fclose":
            self.handles.pop(args[0])
        elif name.startswith(("DCache", "ICache")):
            self.cache_ops.append((name, args[0], args[1]))
        mu.reg_write(M.UC_MIPS_REG_V0, ret)
        mu.reg_write(M.UC_MIPS_REG_PC, mu.reg_read(M.UC_MIPS_REG_RA))   # return to caller

    def load(self, addr, blob):
        self.mu.mem_write(phys(addr), bytes(blob))

    def call(self, addr, *args, max_insns=200000):
        regs = (M.UC_MIPS_REG_A0, M.UC_MIPS_REG_A1, M.UC_MIPS_REG_A2, M.UC_MIPS_REG_A3)
        sp = STACK_TOP - 0x100
        for i, v in enumerate(args):
            if i < 4:
                self.mu.reg_write(regs[i], v & 0xFFFFFFFF)
            else:
                self.mu.mem_write(phys(sp + 4 * i), struct.pack("<I", v & 0xFFFFFFFF))
        self.mu.reg_write(M.UC_MIPS_REG_SP, sp)
        self.mu.reg_write(M.UC_MIPS_REG_RA, RETURN_TRAP)
        self.mu.reg_write(M.UC_MIPS_REG_GP, 0xDEAD0000)   # module must not use $gp
        self.mu.emu_start(addr, RETURN_TRAP + 8, count=max_insns)
        if self.mu.reg_read(M.UC_MIPS_REG_PC) != RETURN_TRAP:
            raise RuntimeError(f"module did not return (pc={self.mu.reg_read(M.UC_MIPS_REG_PC):#x})")
        return self.mu.reg_read(M.UC_MIPS_REG_V0)

    def u32(self, addr):
        return struct.unpack("<I", self.mu.mem_read(phys(addr), 4))[0]
