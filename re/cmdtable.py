"""Find the monitor-command tables in the stock image.

Each command is a 16-byte record {char *name; char *args; char *help; handler fn}.
We scan every 4-byte-aligned word for runs of valid records.
Usage: python -I re/cmdtable.py firmware/stock/1.0a208-u.bin [out.tsv]
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwimage import FirmwareImage  # noqa: E402


def is_code(fw, va):
    s = fw.seg_at(va)
    return s is not None and va % 4 == 0 and (s.flags & 1) and va < 0x81000000


def text(fw, va, maxlen):
    """String at va; "" for NULL or an empty string; None if va isn't text."""
    if va == 0:
        return ""
    try:
        if fw.read(va, 1) == bytes(1):
            return ""
    except KeyError:
        return None
    return fw.cstr(va, maxlen)


def entry(fw, va):
    try:
        n, a, h, f = (fw.u32(va + 4 * k) for k in range(4))
    except KeyError:
        return None
    name = fw.cstr(n, 40)
    if not name or not name.replace("_", "").replace("!", "").replace("?", "").isalnum():
        return None
    args, helps = text(fw, a, 300), text(fw, h, 400)
    if args is None or helps is None or not (f == 0 or is_code(fw, f)):
        return None
    return name, args, helps, f


def flat(s):
    return " ".join(s.split())


def scan(fw):
    tables, seen = [], set()
    for s in fw.segments:
        if s.vaddr >= 0x81000000:
            continue
        va = s.vaddr
        while va + 16 <= s.end:
            if va not in seen and entry(fw, va):
                run, p = [], va
                while (e := entry(fw, p)):
                    run.append((p, e)); seen.add(p); p += 16
                helpful = sum(1 for _, e in run if len(e[2]) > 8 or len(e[1]) > 3)
                # most names longer than one char (filters byte/enum runs) -- but don't
                # judge by the first record alone: the 166-command main table starts
                # with a placeholder {"p","p","p"} and was dropped by that test
                longnames = sum(1 for _, e in run if len(e[0]) > 1)
                if len(run) >= 3 and helpful * 10 >= len(run) * 6 and longnames * 10 >= len(run) * 8:
                    tables.append(run)
                va = p if len(run) >= 3 else va + 4
            else:
                va += 4
    return tables


if __name__ == "__main__":
    fw = FirmwareImage(sys.argv[1])
    tables = scan(fw)
    out = open(sys.argv[2], "w", encoding="utf-8") if len(sys.argv) > 2 else sys.stdout
    out.write("table\trecord_va\tname\thandler\targs\thelp\n")
    for t in tables:
        for va, (n, a, h, f) in t:
            out.write(f"{t[0][0]:#010x}\t{va:#010x}\t{n}\t{f:#010x}\t{flat(a)}\t{flat(h)}\n")
    print(f"{len(tables)} tables, {sum(map(len, tables))} commands", file=sys.stderr)
    for t in tables:
        print(f"  table {t[0][0]:#x}: {len(t)} cmds, first={t[0][1][0]} last={t[-1][1][0]}", file=sys.stderr)
