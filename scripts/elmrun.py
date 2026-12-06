"""Upload a relocatable module (ELM) to the camera's I: drive and run it with
the on-camera loader. Nothing touches flash; a reboot clears the RAM side.

    .venv/Scripts/python scripts/elmrun.py reltest 10
    .venv/Scripts/python scripts/elmrun.py hello 1234 --no-upload     # file already on I:

Steps: build cfw/<module> as ELM -> read-only preflight (scripts/ramrun.py) ->
mkdir I:\\XLYTRO + write I:\\XLYTRO\\<MODULE>.ELM through Lua and read it back ->
load cfw/ldr into RAM word by word (RamLoader.load) -> fc ldr "<path>" (ldr
opens the file, allocates, relocates, syncs caches) -> fc entry [args] ->
free the module block and ldr's block.
"""
import argparse
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "cfw"))
sys.path.insert(0, os.path.join(ROOT, "re"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build  # noqa: E402
import elm  # noqa: E402
import ramrun  # noqa: E402
from extralytro import LytroClient, camfiles, ramload  # noqa: E402

DIR = "I:\\XLYTRO"


def main(argv=None, keepalive=True):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module")
    ap.add_argument("args", nargs="*")
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--port", type=int, default=5678)
    ap.add_argument("--no-upload", action="store_true", help="use the .ELM already on the camera")
    ap.add_argument("--keep", action="store_true", help="leave module and loader in RAM")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")
    args = [int(x, 0) for x in a.args]
    name8 = a.module.upper()[:8]
    path = f"{DIR}\\{name8}.ELM"

    data, info = elm.make(a.module)
    if info["problems"]:
        sys.exit("module problems:\n  " + "\n  ".join(info["problems"]))
    probe = build.build("ldr", 0x80000000)
    if build.check_blob(probe):
        sys.exit("ldr problems: " + "; ".join(build.check_blob(probe)))
    print(f"{a.module}: ELM {len(data)} bytes ({info['nrel']} relocs), ldr {len(probe.blob)} bytes")

    with LytroClient(host=a.address, port=a.port, keepalive=keepalive) as cam:
        cam.unlock()
        cam.shell("rfiidle 0")
        loader = ramload.RamLoader(cam)
        print("preflight (read-only):")
        if not ramrun.preflight(cam, loader):
            sys.exit("stock functions don't match the image; stopping")
        if not a.no_upload:
            camfiles.mkdir(cam, DIR)
            n = camfiles.put_file(cam, path, data)
            print(f"uploaded {path} in {n} chunk(s), read back OK")
        ldr = loader.load(build.build, "ldr")
        print(f"ldr at {ldr.base:#010x}")
        mod = None
        try:
            mod = loader.load_elm(ldr, path)
            print(f"{path} loaded at {mod.base:#010x} (entry {mod.entry:#010x}, {mod.nrel} relocs)")
            r = loader.run_entry(mod.entry, *args)
            print(loader.last_output.strip())
            print(f"returned {r:#010x}")
        finally:
            if not a.keep:
                if mod is not None:
                    loader.free(mod.block)
                loader.free(ldr.block)
                print("freed module and ldr")


if __name__ == "__main__":
    main()
