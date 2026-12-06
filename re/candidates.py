"""Find strings that reveal function names, for re/ghidra/NameFromCalls.java.

Writes re/build/candidates.tsv: <string va hex> \t <kind> \t <name> \t <string>
  self    the function that references the string is <name>
          (ThreadX/NetX wrappers embed their own name, "Func()" literals)
  callee  the call just before the reference is <name>
          ("nx_tcp_socket_delete error %d", "moal_register failed", "Foo() failed")
  assert  the call right after the reference is the assert handler
  fmt     the call right after the reference takes a printf format
Strings are found in every loaded segment, including literal pools inside code.
"""
import os
import re
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwimage import FirmwareImage  # noqa: E402

SELF = [re.compile(r"^[<'$]?(_?(?:tx|txe|nx|nxe)_[a-z0-9_]{3,})$"),
        re.compile(r"^([A-Za-z_]\w{4,})\(\)$")]
CALLEE = [re.compile(r"%s\(\) - (\w+) (?:error|failed)"),
          re.compile(r"\b([A-Za-z_]\w{4,})\(\)\s*(?:failed|error|returned|fail)", re.I),
          re.compile(r"(?:^|[\s:\]>])((?:[a-z]+_)+[a-z0-9]+|[a-z]+[A-Z]\w+|[A-Z][a-z]+[A-Z]\w+)\s+(?:failed|error|fail|returned)\b")]
STOP = {"Create", "Delete", "Allocation", "Initialization", "Memory"}

here = os.path.dirname(os.path.abspath(__file__))
# reviewed Lua 5.1.4 error-message -> function table (re/lua_strings.tsv)
LUA = []
for line in open(os.path.join(here, "lua_strings.tsv"), encoding="utf-8"):
    if line.strip() and not line.startswith("#"):
        match, fn, _src = line.rstrip("\n").split("\t")
        LUA.append((match[0], match[1:], fn))
lua_hits = {}


def lua_name(t):
    for mode, text, fn in LUA:
        if (mode == "=" and t == text) or (mode == "^" and t.startswith(text)):
            lua_hits[fn] = lua_hits.get(fn, 0) + 1
            return fn
    return None


fw = FirmwareImage(sys.argv[1])
out = open(os.path.join(here, "build", "candidates.tsv"), "w", encoding="utf-8")
counts = {}
for s in fw.segments:
    if s.vaddr >= 0x81000000:
        continue
    for m in re.finditer(rb"[\x20-\x7e\t\n]{5,}\x00", s.data):
        va = s.vaddr + m.start()
        t = m.group()[:-1].decode()
        # a stray leading byte (literal pool padding) can precede the real string
        for off, tt in ((0, t), (1, t[1:])):
            kind = name = None
            if off == 0 and (ln := lua_name(tt)):
                kind, name = "self", ln
            for p in ([] if kind else SELF):
                if (mm := p.match(tt)):
                    kind, name = "self", mm.group(1)
                    break
            if not kind:
                for p in CALLEE:
                    if (mm := p.search(tt)) and mm.group(1) not in STOP:
                        kind, name = "callee", mm.group(1)
                        break
            if not kind and off == 0 and "Failed assertion" in tt:
                kind, name = "assert", "AssertFail"
            if not kind and off == 0 and re.search(r"%[-0-9.]*[dsxuclfp]", tt):
                kind, name = "fmt", ""
            if kind:
                flat = " ".join(tt.split())[:80]
                out.write(f"{va + off:08x}\t{kind}\t{name}\t{flat}\n")
                counts[kind] = counts.get(kind, 0) + 1
                break
print(counts)
missing = sorted({fn for _, _, fn in LUA} - set(lua_hits))
print(f"lua_strings: {len(lua_hits)} functions matched; not found in image: {missing}")
