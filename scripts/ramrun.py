"""Load a cfw/ module into the camera's RAM and run it. Nothing touches flash;
a reboot clears it.

    .venv/Scripts/python scripts/ramrun.py hello 1234
    .venv/Scripts/python scripts/ramrun.py hello --check-only      # read-only preflight

Steps (see extralytro/ramload.py): check firmware version -> SysAlloc a block
-> build the module at that address -> wl each word -> rl each word back ->
D-cache writeback + I-cache invalidate -> fc entry -> SysFree.

--check-only sends nothing that writes memory or calls code (only `rfiidle 0`,
which lasts until reboot): version, then rl of the first
word of every stock function the loader uses, compared with the image. Run it
first: if any word differs, this camera's firmware is not the one we mapped and
the loader must not be used.
"""
import argparse
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "cfw"))
sys.path.insert(0, os.path.join(ROOT, "re"))

import build  # noqa: E402
import emu  # noqa: E402
from extralytro import LytroClient, ramload  # noqa: E402

FW = os.path.join(ROOT, "firmware", "stock", "1.0a208-u.bin")
EXPECT_FW = "1.0a208"
PREFLIGHT_WORDS = 4         # words compared at the start of each stock function


def preflight(cam, loader):
    """Read-only: firmware version + first word of every stock function we call."""
    from fwimage import FirmwareImage
    info = cam.info()
    if info.get("fw_ver") != EXPECT_FW:
        sys.exit(f"camera firmware is {info.get('fw_ver')!r}, the map is for {EXPECT_FW}; stopping")
    fw = FirmwareImage(FW)
    stock = emu.stock_addresses(os.path.join(ROOT, "cfw", "stock.ld"))
    ok = True
    for name, a in sorted(stock.items(), key=lambda kv: kv[1]):
        want = [fw.u32(a + 4 * i) for i in range(PREFLIGHT_WORDS)]
        got = [loader.rl(a + 4 * i) for i in range(PREFLIGHT_WORDS)]
        flag = "ok" if got == want else "MISMATCH"
        ok &= got == want
        print(f"  {name:26s} {a:#010x}  image {want[0]:08x}..  camera {got[0]:08x}..  {flag}")
    # the string SysAlloc/SysFree are given as their "file" argument
    s = fw.read(ramload.ALLOC_FILE, 16)
    got = b"".join(loader.rl(ramload.ALLOC_FILE + 4 * i).to_bytes(4, "little") for i in range(4))
    flag = "ok" if got == s else "MISMATCH"
    ok &= got == s
    print(f"  {'alloc file string':26s} {ramload.ALLOC_FILE:#010x}  {got[:16]!r}  {flag}")
    return ok


def main(argv=None, keepalive=True):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="cfw/<module> directory, e.g. hello")
    ap.add_argument("args", nargs="*", help="up to 10 integer arguments for the entry function")
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--port", type=int, default=5678)
    ap.add_argument("--check-only", action="store_true", help="read-only preflight, then stop")
    ap.add_argument("--keep", action="store_true", help="leave the module in RAM (don't SysFree)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")
    args = [int(x, 0) for x in a.args]
    if len(args) > 10:
        sys.exit("fc takes at most 10 arguments")

    # build once up front so a compile error never leaves a block allocated
    probe = build.build(a.module, 0x80000000)
    probs = build.check_blob(probe)
    if probs:
        sys.exit("module problems:\n  " + "\n  ".join(probs))
    print(f"{a.module}: {len(probe.blob)} bytes")

    with LytroClient(host=a.address, port=a.port, keepalive=keepalive) as cam:
        cam.unlock()
        cam.shell("rfiidle 0")         # keep Wi-Fi up for the session
        loader = ramload.RamLoader(cam)
        print("preflight (read-only):")
        if not preflight(cam, loader):
            sys.exit("stock functions don't match the image; not loading anything")
        if a.check_only:
            print("preflight passed")
            return
        mod = loader.load(build.build, a.module)
        print(f"loaded at {mod.base:#010x} (block {mod.block:#010x}), {len(mod.blob)} bytes verified")
        try:
            r = loader.run(mod, *args)
            print(loader.last_output.strip())
            print(f"returned {r:#010x}")
            if "hello_ran" in mod.symbols:
                print(f"hello_ran = {loader.rl(mod.symbols['hello_ran']):#010x}")
        finally:
            if not a.keep:
                loader.free(mod.block)
                print("block freed")


if __name__ == "__main__":
    main()
