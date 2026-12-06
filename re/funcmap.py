"""Merge the Ghidra function exports into re/functions.tsv and print coverage stats.

Inputs (from re/ghidra/run_headless.sh): re/build/functions_main.tsv,
re/build/functions_boot.tsv. Output: re/functions.tsv (address, program, name,
name_source, size, src_file). String samples are dropped from the committed map.
"""
import collections
import csv
import os

here = os.path.dirname(os.path.abspath(__file__))
rows = []
for prog in ("main", "boot"):
    p = os.path.join(here, "build", f"functions_{prog}.tsv")
    if not os.path.exists(p):
        continue
    for r in csv.DictReader(open(p, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        r["program"] = prog
        rows.append(r)

with open(os.path.join(here, "functions.tsv"), "w", encoding="utf-8", newline="") as f:
    f.write("address\tprogram\tname\tname_source\tsize\tsrc_file\n")
    for r in rows:
        f.write(f"{r['address']}\t{r['program']}\t{r['name']}\t{r['name_source']}\t{r['size']}\t{r['src_file']}\n")

for prog in ("main", "boot"):
    rs = [r for r in rows if r["program"] == prog]
    if not rs:
        continue
    how = collections.Counter(r["name_source"] for r in rs)
    named = sum(1 for r in rs if not r["name"].startswith("FUN_"))
    print(f"[{prog}] functions={len(rs)} named={named} ({100 * named / len(rs):.1f}%) by_source={dict(how)}")
    print(f"[{prog}] with src file tag: {sum(1 for r in rs if r['src_file'])}")
    dirs = collections.Counter("/".join(r["src_file"].split("/")[:4]) for r in rs if r["src_file"])
    for d, n in dirs.most_common(15):
        print(f"    {n:4d}  {d}")
