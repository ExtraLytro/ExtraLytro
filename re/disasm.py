"""Disassemble MIPS32-LE code from the stock image, with labels and strings.

Usage: python -I re/disasm.py <va|name> [count=64]
  <va>   hex address, e.g. 0x807fdd64
  <name> a function name from re/functions.tsv (e.g. cmd_fc)
Annotates jal targets with names from re/functions.tsv and lui/addiu pairs that
point at strings with the string text. Offline only.
"""
import csv
import os
import sys

import capstone

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from fwimage import FirmwareImage  # noqa: E402

FW = os.path.join(os.path.dirname(here), "firmware", "stock", "1.0a208-u.bin")


def names():
    out = {}
    p = os.path.join(here, "functions.tsv")
    for r in csv.DictReader(open(p, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("program", "main") in ("main", "") and not r["name"].startswith("FUN_"):
            out[int(r["address"], 16)] = r["name"]
    return out


def disasm(fw, va, count, nm=None):
    nm = nm or {}
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    code = fw.read(va, count * 4)
    hi = {}
    lines = []
    for ins in md.disasm(code, va):
        note = ""
        ops = ins.op_str
        if ins.mnemonic == "lui":
            reg, imm = ops.split(", ")
            hi[reg] = int(imm, 0) << 16
        elif ins.mnemonic in ("addiu", "ori", "lw", "sw", "lbu", "lhu", "lb", "sb", "sh", "lh"):
            a = None
            try:
                if ins.mnemonic in ("addiu", "ori"):          # rt, rs, imm
                    _, base, imm = [p.strip() for p in ops.split(",")]
                    imm = int(imm, 0)
                    if base in hi:
                        a = hi[base] | (imm & 0xFFFF) if ins.mnemonic == "ori" else hi[base] + imm
                else:                                         # rt, imm(base)
                    _, mem = ops.split(", ", 1)
                    imm, base = mem.rstrip(")").split("(")
                    if base in hi:
                        a = hi[base] + int(imm, 0)
            except ValueError:
                a = None
            if a is not None:
                a &= 0xFFFFFFFF
                note = f"-> {a:#010x}"
                if a in nm:
                    note += f" {nm[a]}"
                elif fw.is_mapped(a):
                    s = fw.cstr(a, 80)
                    if s and len(s) >= 3 and s.isprintable():
                        note += f' "{s}"'
        if ins.mnemonic in ("jal", "j", "b", "beq", "bne", "beqz", "bnez", "bgez", "bltz", "blez", "bgtz"):
            tgt = int(ops.split(", ")[-1], 0)
            if tgt in nm:
                note = nm[tgt]
        lines.append(f"{ins.address:08x}  {ins.mnemonic:8s} {ops:32s} {note}")
        if ins.mnemonic == "jr" and ops == "$ra":
            lines.append("          (return; next is delay slot)")
    return lines


def main():
    fw = FirmwareImage(FW)
    nm = names()
    arg = sys.argv[1]
    if arg.lower().startswith("0x"):
        va = int(arg, 16)
    else:
        va = next((a for a, n in nm.items() if n == arg), None)
        if va is None:
            sys.exit(f"no function named {arg}")
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    print(f"; {nm.get(va, '')} @ {va:#010x}")
    print("\n".join(disasm(fw, va, count, nm)))


if __name__ == "__main__":
    main()
