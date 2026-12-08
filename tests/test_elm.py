"""Offline tests for relocatable modules: the ELM format (cfw/elm.py), the
on-camera loader (cfw/ldr, run in the MIPS emulator), file upload through Lua
(extralytro/camfiles.py) and the whole flow against the fake camera.
Run: python tests/test_elm.py
"""
import os
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "cfw"))

import build  # noqa: E402
import elm  # noqa: E402
import emu  # noqa: E402
from extralytro import LytroClient, camfiles, ramload  # noqa: E402
from tests.fake_camera import FakeCamera  # noqa: E402

STOCK = emu.stock_addresses(os.path.join(ROOT, "cfw", "stock.ld"))
PATH = "I:\\XLYTRO\\RELTEST.ELM"
BASES = (0x80900000, 0x80AA8EF0, 0x8012FFF0, 0x80C69EB0)


def test_reference_relocation_equals_direct_link():
    for name in ("hello", "reltest", "ldr"):
        data, info = elm.make(name)
        assert info["problems"] == [], info["problems"]
        for b in BASES:
            assert elm.relocate(data, b) == build.build(name, b).blob[:info["mem_size"]], (name, hex(b))


def test_reltest_uses_every_reloc_kind():
    data, _ = elm.make("reltest")
    kinds = {t >> 28 for t, _ in elm.parse(data)["relocs"]}
    assert kinds == {elm.R_WORD, elm.R_26, elm.R_HI16, elm.R_LO16}, kinds


def test_parse_rejects_corruption():
    data, _ = elm.make("hello")
    bad = bytearray(data)
    bad[40] ^= 1
    try:
        elm.parse(bytes(bad))
    except ValueError:
        return
    raise AssertionError("corrupt file parsed")


def _emu_with_ldr(files):
    e = emu.Emu(STOCK)
    ldr = build.build("ldr", 0x80900000)
    e.load(ldr.base, ldr.blob)
    e.files.update({k.upper(): v for k, v in files.items()})
    return e, ldr


def _ldr_call(e, ldr, path):
    p = 0x81E00000
    e.load(p, path.encode() + b"\x00")
    r = e.call(ldr.base, p)
    info = [e.u32(ldr.symbols["ldr_info"] + 4 * i) for i in range(6)]
    return r, info


def test_c_loader_matches_reference_and_runs():
    data, info = elm.make("reltest")
    e, ldr = _emu_with_ldr({PATH: data})
    r, li = _ldr_call(e, ldr, PATH)
    assert li[0] == 1 and r == li[3] == li[2] + info["entry_off"], [hex(x) for x in li]
    base = li[2]
    assert base % 16 == 0 and li[1] in e.allocs
    got = bytes(e.mu.mem_read(base & 0x1FFFFFFF, info["mem_size"]))
    assert got == elm.relocate(data, base)
    assert not e.handles, "file left open"
    names = [c[0] for c in e.cache_ops]
    assert names == ["DCacheWritebackInvRange", "ICacheInvalidateRange"]
    # the loaded module gives the same answer as the same code linked directly
    v = e.call(r, 10)
    d = emu.Emu(STOCK)
    direct = build.build("reltest", 0x80900000)
    d.load(direct.base, direct.blob)
    assert v == d.call(direct.base, 10)
    assert e.log[-1] == d.log[-1] and "reltest: n=10" in e.log[-1]


def test_c_loader_errors():
    data, _ = elm.make("hello")
    bad_sum = bytearray(data)
    bad_sum[40] ^= 0xFF
    cases = {
        "I:\\XLYTRO\\NONE.ELM": (None, -1),
        "I:\\XLYTRO\\SHORT.ELM": (data[:10], -2),
        "I:\\XLYTRO\\MAGIC.ELM": (b"XXXX" + data[4:], -3),
        "I:\\XLYTRO\\TRUNC.ELM": (data[:-8], -4),
        "I:\\XLYTRO\\CSUM.ELM": (bytes(bad_sum), -7),
    }
    files = {k: v for k, (v, _) in cases.items() if v is not None}
    e, ldr = _emu_with_ldr(files)
    for path, (_, code) in cases.items():
        before = set(e.allocs)
        r, li = _ldr_call(e, ldr, path)
        r = r - (1 << 32) if r & 0x80000000 else r
        assert r == code and li[0] == (code & 0xFFFFFFFF), (path, r)
        assert e.allocs == before, f"{path}: block leaked on error"
        assert not e.handles, f"{path}: file left open"


def _camera(fn):
    srv = FakeCamera(memory=True)
    srv.start()
    time.sleep(0.1)
    with LytroClient(host="127.0.0.1", port=srv.port, keepalive=False) as cam:
        cam.unlock()
        return fn(cam, srv)


def test_put_file_chunks_and_verifies():
    payload = bytes(range(256)) * 3

    def go(cam, srv):
        n = camfiles.put_file(cam, PATH, payload)
        assert srv.emu.files[PATH.upper()] == payload
        assert n > 1
        assert all(len(c) <= camfiles.MAX_CMD for c in srv.commands)
    _camera(go)


def test_put_file_recovers_stuck_console():
    def go(cam, srv):
        cam.shell("rfilua3 local s=[[" + "a" * 600 + "]]")       # leaves the console stuck
        camfiles.put_file(cam, PATH, b"hello")
        assert srv.emu.files[PATH.upper()] == b"hello"
    _camera(go)


def test_put_file_rejects_odd_paths():
    for p in ("C:\\X.ELM", "I:\\a b.elm", "I:\\X]].ELM", "I:\\..\\X.ELM"):
        try:
            camfiles.put_file(None, p, b"")
        except ValueError:
            continue
        raise AssertionError(f"{p!r} accepted")


def test_clean_scratch_deletes_only_our_files():
    def go(cam, srv):
        camfiles.mkdir(cam, camfiles.SCRATCH)
        camfiles.put_file(cam, "I:\\XLYTRO\\T.BIN", b"abc")
        camfiles.put_file(cam, "I:\\XLYTRO\\R.ELM", b"elm!")
        srv.emu.files["I:\\DCIM\\IMG_0001.LFP"] = b"photo"
        assert camfiles.list_dir(cam) == {"T.BIN": 3, "R.ELM": 4}
        gone = camfiles.clean_scratch(cam)
        assert gone == ["I:\\XLYTRO\\R.ELM", "I:\\XLYTRO\\T.BIN", "I:\\XLYTRO"]
        assert camfiles.list_dir(cam) is None
        assert srv.emu.files == {"I:\\DCIM\\IMG_0001.LFP": b"photo"}
        assert all(p.upper().startswith("I:\\XLYTRO") for p in srv.deleted)
        assert camfiles.clean_scratch(cam) == []          # nothing left: no del sent
        assert len(srv.deleted) == 3
    _camera(go)


def test_delete_refuses_outside_scratch_and_nonempty_dir():
    for p in ("I:\\DCIM\\IMG_0001.LFP", "I:\\XLYTRO", "I:\\XLYTRO\\A\\B.BIN",
              "I:\\XLYTRO\\..\\X.BIN", "C:\\XLYTRO\\X.BIN", "I:\\XLYTRO\\*.*"):
        try:
            camfiles.delete_file(None, p)
        except ValueError:
            continue
        raise AssertionError(f"{p!r} accepted")

    def go(cam, srv):
        camfiles.mkdir(cam, camfiles.SCRATCH)
        camfiles.put_file(cam, "I:\\XLYTRO\\K.BIN", b"x")
        try:
            camfiles.remove_scratch_dir(cam)
        except RuntimeError:
            pass
        else:
            raise AssertionError("removed a non-empty dir")
        assert getattr(srv, "deleted", []) == []
        assert camfiles.delete_file(cam, "I:\\XLYTRO\\NOPE.BIN") is False
    _camera(go)


def test_elmrun_end_to_end():
    # elmrun checks its stock addresses against the firmware image, which is
    # never committed (it's Lytro's), so this needs a local copy.
    if not os.path.exists(os.path.join(ROOT, "firmware", "stock", "1.0a208-u.bin")):
        print("  (skipped: no firmware image)")
        return
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import io
    import contextlib
    import elmrun
    srv = FakeCamera(memory=True)
    srv.start()
    time.sleep(0.1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        elmrun.main(["reltest", "10", "-a", "127.0.0.1", "--port", str(srv.port)], keepalive=False)
    text = out.getvalue()
    assert "reltest: n=10" in text and "uploaded" in text and "freed" in text, text
    assert srv.emu.allocs == set(), "blocks left allocated"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
