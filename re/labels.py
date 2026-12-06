"""Turn re/commands.tsv into re/build/labels.tsv for LabelCommands.java.

Keeps the real command tables; record runs that are really other structures
(month names, Lua keywords, image-type enums) are dropped. Pipeline and event
callback tables are kept with a cb_ prefix.
"""
import csv
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
NOT_TABLES = {"January", "nil", "UNINITIALIZED"}
CALLBACKS = {"RfiPipelinePreRaw", "HeartbeatTick"}

rows = list(csv.reader(open(os.path.join(here, "commands.tsv"), encoding="utf-8"), delimiter="\t",
                       quoting=csv.QUOTE_NONE))[1:]
first = {}
for r in rows:
    first.setdefault(r[0], r[2])
out = open(os.path.join(here, "build", "labels.tsv"), "w", encoding="utf-8")
n = 0
for table, rec, name, handler, args, helps in rows:
    head = first[table]
    if head in NOT_TABLES:
        continue
    prefix = "cb_" if head in CALLBACKS else "cmd_"
    safe = prefix + re.sub(r"[^A-Za-z0-9_]", "_", name.replace("!", "bang_"))
    kind = "monitor command" if prefix == "cmd_" else "callback-table entry"
    comment = f"{kind} '{name}' {args}".strip() + (f" -- {helps}" if helps else "")
    comment = comment.replace("\t", " ")
    out.write(f"{rec[2:]}\trec_{safe[len(prefix):]}\tdata\t\n")
    if int(handler, 16):
        out.write(f"{handler[2:]}\t{safe}\tfunc\t{comment}\n")
    n += 1
print(n, "commands labelled", file=sys.stderr)

# hand-curated names and the Lua C API inferred by re/luainfer.py (same 4-column
# format), applied last
for fname in ("curated_labels.tsv", "lua_api_labels.tsv"):
    p = os.path.join(here, fname)
    if not os.path.exists(p):
        continue
    k = 0
    for line in open(p, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            out.write(line if line.endswith("\n") else line + "\n")
            k += 1
    print(k, "labels from", fname, file=sys.stderr)
