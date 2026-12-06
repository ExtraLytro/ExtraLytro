"""Find {char *name; void (*fn)()} 8-byte registration tables (e.g. Lua luaL_Reg,
rfi.* bindings, dispatch tables) and emit Ghidra labels for the functions.

Usage: python -I re/nametables.py firmware/stock/1.0a208-u.bin
Writes re/nametables.tsv (committed map) and appends to re/build/labels.tsv.
"""
import os
import re
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwimage import FirmwareImage  # noqa: E402
from cmdtable import is_code  # noqa: E402

# Lua 5.1.4 libraries, keyed by first entry -> prefix following the Lua sources' own
# naming (lbaselib.c luaB_*, ldblib.c db_*, liolib.c io_*/f_*, lmathlib.c math_*,
# lstrlib.c str_*, ltablib.c tab_*). io and file-methods both start with "close".
LUA_PREFIX = {"create": "luaB_co_", "assert": "luaB_", "debug": "db_", "abs": "math_",
              "byte": "str_", "concat": "tab_"}


def prefix_for(t):
    names = [r[0] for _, r in t]
    if names[0] == "close":
        return "io_" if "popen" in names else "f_"
    return LUA_PREFIX.get(names[0], "reg_")


IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{1,47}$")


def rec(fw, va):
    try:
        n, f = fw.u32(va), fw.u32(va + 4)
    except KeyError:
        return None
    name = fw.cstr(n, 48)
    if not name or not IDENT.match(name) or not is_code(fw, f):
        return None
    if fw.cstr(f, 64) is not None:      # code segment is RWX and holds rodata too:
        return None                     # a pointer to text is a string, not a function
    return name, f


def scan(fw):
    tables, seen = [], set()
    for s in fw.segments:
        if s.vaddr >= 0x81000000:
            continue
        va = s.vaddr
        while va + 8 <= s.end:
            if va in seen or not rec(fw, va):
                va += 4
                continue
            run, p = [], va
            while (r := rec(fw, p)):
                run.append((p, r)); seen.add(p); p += 8
            # a real table: >=3 entries, distinct handlers, mostly multi-char names
            if len(run) >= 3 and len({r[1] for _, r in run}) == len(run) and sum(len(r[0]) > 2 for _, r in run) >= len(run) - 1:
                tables.append(run)
                va = p
            else:
                va += 4
    return tables


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    fw = FirmwareImage(sys.argv[1])
    tables = scan(fw)
    known = {}
    lp = os.path.join(here, "build", "labels.tsv")
    for line in open(lp, encoding="utf-8"):
        a, n, k, _ = line.rstrip("\n").split("\t", 3)
        if k == "func":
            known[int(a, 16)] = n
    with open(os.path.join(here, "nametables.tsv"), "w", encoding="utf-8") as out, open(lp, "a", encoding="utf-8") as lab:
        out.write("table\ttable_first\tname\thandler\n")
        added = 0
        for t in tables:
            head = t[0][1][0]
            pre = prefix_for(t)
            for _, (name, f) in t:
                out.write(f"{t[0][0]:#010x}\t{head}\t{name}\t{f:#010x}\n")
                if f not in known:
                    safe = re.sub(r"[^A-Za-z0-9_]", "_", name)
                    lab.write(f"{f:08x}\t{pre}{safe}\tfunc\tregistered as '{name}' in name table @{t[0][0]:#x} (first entry '{head}')\n")
                    known[f] = safe
                    added += 1
    print(f"{len(tables)} tables, {sum(map(len, tables))} entries, {added} new function labels")
    for t in tables:
        print(f"  {t[0][0]:#x} n={len(t):3d}  " + ", ".join(r[0] for _, r in t[:7]))
