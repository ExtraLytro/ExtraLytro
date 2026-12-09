"""Find ThreadX / NetX / FileX functions by the magic IDs their control blocks carry.

Every ThreadX object stores an ID word when created (TX_MUTEX_ID = 'MUTE', ...);
the create function writes it, the delete function clears it, and the error-checking
wrappers (_txe_*) compare against it. NetX and FileX do the same. This scans the
main app (MIPS32-LE) with capstone, rebuilding lui/ori|addiu constants, and lists
for each function the IDs it uses, the calls it makes, and the small constants it
loads (ThreadX error codes are small integers).

Usage: python re/rtos_ids.py [--tsv out.tsv]
"""
import struct
import sys
from collections import defaultdict

import capstone

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])
from fwimage import FirmwareImage  # noqa: E402

IDS = {
    0x54485244: "TX_THREAD", 0x4154494D: "TX_TIMER", 0x51554555: "TX_QUEUE",
    0x53454D41: "TX_SEMAPHORE", 0x4456444E: "TX_EVENT_FLAGS", 0x424C4F43: "TX_BLOCK_POOL",
    0x42595445: "TX_BYTE_POOL", 0x4D555445: "TX_MUTEX",
    0x49502020: "NX_IP", 0x5041434B: "NX_PACKET_POOL", 0x55445020: "NX_UDP_SOCKET",
    0x54435020: "NX_TCP_SOCKET", 0x44484350: "NX_DHCP",
    0x4D454449: "FX_MEDIA", 0x46494C45: "FX_FILE",
}


def functions(path="re/functions.tsv"):
    out = []
    for ln in open(path, encoding="utf-8"):
        f = ln.rstrip("\n").split("\t")
        if len(f) >= 3 and f[1] == "main":
            out.append((int(f[0], 16), f[2]))
    out.sort()
    return out


def scan(fw, funcs):
    seg = next(s for s in fw.segments if s.vaddr == 0x80000a00)
    seg2 = next(s for s in fw.segments if s.vaddr == 0x80657780)
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    info = {}
    for i, (start, name) in enumerate(funcs):
        end = funcs[i + 1][0] if i + 1 < len(funcs) else start + 0x400
        end = min(end, start + 0x4000)
        s = seg if seg.vaddr <= start < seg.vaddr + len(seg.data) else (
            seg2 if seg2.vaddr <= start < seg2.vaddr + len(seg2.data) else None)
        if s is None:
            continue
        code = s.data[start - s.vaddr:end - s.vaddr]
        hi = {}
        ids, calls, small = set(), [], []
        for ins in md.disasm(code, start):
            ops = ins.op_str.replace("$", "").split(", ")
            if ins.mnemonic == "lui":
                hi[ops[0]] = int(ops[1], 0) << 16
            elif ins.mnemonic in ("ori", "addiu") and len(ops) == 3 and ops[1] in hi:
                imm = int(ops[2], 0)
                v = (hi[ops[1]] | (imm & 0xFFFF)) if ins.mnemonic == "ori" else (hi[ops[1]] + imm) & 0xFFFFFFFF
                if v in IDS:
                    ids.add(IDS[v])
            elif ins.mnemonic in ("addiu", "ori") and len(ops) == 3 and ops[1] == "zero":
                v = int(ops[2], 0)
                if 0 < v < 0x100:
                    small.append(v)
            elif ins.mnemonic == "jal":
                calls.append(int(ops[0], 0))
        info[start] = {"name": name, "ids": ids, "calls": calls, "small": small}
    return info


if __name__ == "__main__":
    fw = FirmwareImage("firmware/stock/1.0a208-u.bin")
    funcs = functions()
    info = scan(fw, funcs)
    by = defaultdict(list)
    for a, v in info.items():
        for t in v["ids"]:
            by[t].append(a)
    for t in sorted(by):
        print(t, len(by[t]), " ".join(f"{a:08x}" for a in sorted(by[t])[:40]))
    if "--tsv" in sys.argv:
        out = sys.argv[sys.argv.index("--tsv") + 1]
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write("address\tname\tobject_ids\n")
            for a in sorted(info):
                if info[a]["ids"]:
                    ids = ",".join(sorted(info[a]["ids"]))
                    f.write(f"{a:08x}\t{info[a]['name']}\t{ids}\n")
