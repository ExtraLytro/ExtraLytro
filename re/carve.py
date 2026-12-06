"""Carve the embedded ELFs out of the stock update file for Ghidra.

Writes into out_dir (default re/build, gitignored):
  elf_<fileoff>.elf          each embedded ELF (sliced up to the next one)
  seg_<vaddr>.bin            each loadable segment of the main-app ELFs
  segments.txt               "<vaddr hex> <flags> <path>" for AddSegments.java
Main program = the ELF at 0x2940. Its extra data/overlay ELFs (0x420540,
0x678a14, 0x840868) get added as memory blocks. The bootloader (0x940) and the
four 0xBFC08000 coprocessor stubs are separate programs (same addresses overlap).
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwimage import FirmwareImage  # noqa: E402

MAIN = 0x2940
EXTRA = (0x420540, 0x678A14, 0x840868)

fw_path = sys.argv[1]
out = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "build"))
os.makedirs(out, exist_ok=True)
fw = FirmwareImage(fw_path)
offs = [o for o, _ in fw.elfs]
end_of_payload = fw.raw.rfind(b"sha1-")
for k, o in enumerate(offs):
    nxt = offs[k + 1] if k + 1 < len(offs) else end_of_payload
    with open(os.path.join(out, f"elf_{o:07x}.elf"), "wb") as f:
        f.write(fw.raw[o:nxt])
with open(os.path.join(out, "segments.txt"), "w") as m:
    for s in fw.segments:
        if s.elf_off in EXTRA:
            p = os.path.join(out, f"seg_{s.vaddr:08x}.bin")
            open(p, "wb").write(s.data)
            m.write(f"{s.vaddr:08x} {s.flags} {p}\n")
print("carved", len(offs), "ELFs into", out)
