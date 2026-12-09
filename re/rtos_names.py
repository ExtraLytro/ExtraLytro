"""Name ThreadX and FileX services from the 8.3 source-file names in the image.

The F01's ThreadX/FileX port asserts with __FILE__, so each service's function
carries its file name ("Os/Rtos/Tx/tx_qc.c"), and re/functions.tsv already has
it in the src column. Express Logic's 8.3 names map one file to one service
(tx_qc.c = _tx_queue_create). Where a file holds a single attributed function,
that function is the service; two multi-function files are settled by hand
(see PICK). Cross-checks: the control-block IDs from re/rtos_ids.py, and the
calls already seen in decompiles (tx_qc(queue, "Hash Manage", 3, buf, 0x60)
is _tx_queue_create's signature; fx_mc closes the media at the end of a burn).

Writes the names into re/functions.tsv (method "rtos_file") and appends them to
re/curated_labels.tsv so the next Ghidra labelling pass applies them.
Usage: python re/rtos_names.py [--dry-run]
"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))

SERVICES = {
    # ThreadX
    "tx_efc": "_tx_event_flags_create", "tx_efd": "_tx_event_flags_delete",
    "tx_efg": "_tx_event_flags_get", "tx_efig": "_tx_event_flags_info_get",
    "tx_efs": "_tx_event_flags_set",
    "tx_mc": "_tx_mutex_create", "tx_md": "_tx_mutex_delete", "tx_mg": "_tx_mutex_get",
    "tx_mig": "_tx_mutex_info_get", "tx_mp": "_tx_mutex_put", "tx_mpri": "_tx_mutex_prioritize",
    "tx_qc": "_tx_queue_create", "tx_qd": "_tx_queue_delete", "tx_qf": "_tx_queue_flush",
    "tx_qig": "_tx_queue_info_get", "tx_qr": "_tx_queue_receive", "tx_qs": "_tx_queue_send",
    "tx_sc": "_tx_semaphore_create", "tx_sd": "_tx_semaphore_delete", "tx_sg": "_tx_semaphore_get",
    "tx_sig": "_tx_semaphore_info_get", "tx_sp": "_tx_semaphore_put",
    # FileX
    "fx_fc": "_fx_file_close", "fx_fo": "_fx_file_open", "fx_fw": "_fx_file_write",
    "fx_ma": "_fx_media_abort", "fx_mc": "_fx_media_close", "fx_mfmt": "_fx_media_format",
    "fx_mo": "_fx_media_open_ex",   # the port's name: the function uses that string
}
# Files with more than one attributed function: the service, checked by hand.
PICK = {
    "fx_mc": 0x80388838,     # called with the media handle when a burn ends (Burn FUN_807e81b4)
    "fx_fc": 0x8038C03C,     # the one that checks FX_FILE_ID ('FILE')
}


def main(dry=False):
    path = os.path.join(HERE, "functions.tsv")
    rows = [ln.rstrip("\n").split("\t") for ln in open(path, encoding="utf-8")]
    by_file = defaultdict(list)
    for r in rows:
        if len(r) >= 6 and r[1] == "main":
            base = os.path.basename(r[5])
            stem = base[:-2] if base.endswith(".c") else ""
            if stem in SERVICES:
                by_file[stem].append(r)
    names = {}
    for stem, rs in sorted(by_file.items()):
        if stem in PICK:
            chosen = [r for r in rs if int(r[0], 16) == PICK[stem]]
        elif len(rs) == 1:
            chosen = rs
        else:
            print(f"skip {stem}: {len(rs)} functions", file=sys.stderr)
            continue
        if chosen:
            names[chosen[0][0]] = (SERVICES[stem], stem)
    changed = 0
    for r in rows:
        if r[0] in names and r[1] == "main":
            new, stem = names[r[0]]
            if r[2] != new:
                print(f"{r[0]}  {r[2]:>22} -> {new}")
                r[2], r[3] = new, "rtos_file"
                changed += 1
    if dry:
        return
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join("\t".join(r) + "\n" for r in rows))
    cur = os.path.join(HERE, "curated_labels.tsv")
    have = {ln.split("\t")[0] for ln in open(cur, encoding="utf-8") if ln.strip()}
    with open(cur, "a", encoding="utf-8", newline="\n") as f:
        for addr, (new, stem) in sorted(names.items()):
            if addr not in have:
                f.write(f"{addr}\t{new}\tfunc\tnamed from its source file {stem}.c "
                        f"(ThreadX/FileX 8.3 name; re/rtos_names.py)\n")
    print(f"{changed} renamed, {len(names)} services named", file=sys.stderr)


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
