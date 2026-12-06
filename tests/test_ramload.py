"""Offline tests for the RAM-loading path (cfw/ + extralytro/ramload.py).

Builds the hello module with Zig, runs it in a MIPS emulator, and drives the
whole allocate -> wl -> verify -> cache sync -> fc sequence against the fake
camera. Also checks the stock addresses against the firmware image itself.
Needs: Zig (F:/tools/zig or $ZIG), unicorn, capstone. Run: python tests/test_ramload.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "cfw"))
sys.path.insert(0, os.path.join(ROOT, "re"))

import build  # noqa: E402
import emu  # noqa: E402
from extralytro import LytroClient, ramload, safety  # noqa: E402
from tests.fake_camera import FakeCamera  # noqa: E402

FW = os.path.join(ROOT, "firmware", "stock", "1.0a208-u.bin")
STOCK = emu.stock_addresses(os.path.join(ROOT, "cfw", "stock.ld"))


def test_stock_addresses_match_loader():
    assert STOCK["SysAlloc"] == ramload.SYS_ALLOC
    assert STOCK["SysFree"] == ramload.SYS_FREE
    assert STOCK["DCacheWritebackInvRange"] == ramload.DCACHE_WB_INV_RANGE
    assert STOCK["ICacheInvalidateRange"] == ramload.ICACHE_INV_RANGE


def test_stock_addresses_against_image():
    """Each stock address is code in the image and looks like what we claim."""
    if not os.path.exists(FW):
        print("  (skipped: no firmware image)")
        return
    from fwimage import FirmwareImage
    import capstone
    fw = FirmwareImage(FW)
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    for name, a in STOCK.items():
        seg = fw.seg_at(a)
        assert seg is not None and seg.flags & 1, f"{name} {a:#x} is not in an executable segment"
    assert fw.cstr(ramload.ALLOC_FILE) == ramload.ALLOC_FILE_TEXT

    def cache_ops(a, n=200):
        return {(int.from_bytes(fw.read(a + 4 * i, 4), "little") >> 16) & 0x1F
                for i in range(n) if int.from_bytes(fw.read(a + 4 * i, 4), "little") >> 26 == 0x2F}
    assert 0x15 in cache_ops(STOCK["DCacheWritebackInvRange"])    # Hit_Writeback_Inv_D
    assert 0x10 in cache_ops(STOCK["ICacheInvalidateRange"])      # Hit_Invalidate_I
    assert 0x00 in cache_ops(STOCK["ICacheInvalidateAll"], 40)    # Index_Invalidate_I
    # cmd_fc calls SysAlloc for its string arguments with the same file string
    fc = fw.read(0x807FDD64, 0x700)
    assert any(i.op_str.endswith("0x739c") for i in md.disasm(fc, 0x807FDD64))


def test_build_hello():
    m = build.build("hello", 0x80900000)
    assert m.symbols["_start"] == 0x80900000
    assert m.symbols["hello_ran"] < m.base + len(m.blob)       # .bss is inside the image
    assert build.check_blob(m) == []
    assert len(m.blob) < 512


def test_build_rejects_kseg1():
    m = build.build("hello", 0xA0900000)
    assert any("KSEG0" in p for p in build.check_blob(m))


def test_hello_in_emulator():
    m = build.build("hello", 0x80900000)
    e = emu.Emu(STOCK)
    e.load(m.base, m.blob)
    r = e.call(m.base, 1234)
    assert r == 0x4C590000 | 1234
    assert e.log == ["ExtraLytro: hello from RAM at 0x80900000, arg=1234\n"]
    assert e.u32(m.symbols["hello_ran"]) == 0xC0DE0000 | 1234
    assert [c[0] for c in e.calls] == ["LogPrintf"]


def _with_camera(fn, **kw):
    cam_srv = FakeCamera(memory=True, **kw)
    cam_srv.start()
    time.sleep(0.1)
    with LytroClient(host="127.0.0.1", port=cam_srv.port, keepalive=False) as cam:
        cam.unlock()
        return fn(ramload.RamLoader(cam, poll=0.01), cam_srv)


def test_load_and_run_on_fake_camera():
    def go(loader, srv):
        mod = loader.load(build.build, "hello")
        assert mod.base % 16 == 0 and mod.block in loader.blocks
        r = loader.run(mod, 7)
        assert r == 0x4C590007
        assert loader.rl(mod.symbols["hello_ran"]) == 0xC0DE0007
        loader.free(mod.block)
        assert loader.blocks == {}
        cmds = [c.split()[0] for c in srv.commands if c.split()[0] in ("fc", "wl", "rl")]
        # order: alloc, writes, read-back, D-cache, I-cache, run, rl, free
        assert cmds[0] == "fc" and cmds[1] == "wl"
        fcs = [c for c in srv.commands if c.startswith("fc ")]
        assert fcs[0].startswith(f"fc 0x{ramload.SYS_ALLOC:X} ")
        assert fcs[1].startswith(f"fc 0x{ramload.DCACHE_WB_INV_RANGE:X} ")
        assert fcs[2].startswith(f"fc 0x{ramload.ICACHE_INV_RANGE:X} ")
        assert fcs[3] == f"fc 0x{mod.base:X} 0x7"
        assert fcs[4].startswith(f"fc 0x{ramload.SYS_FREE:X} ")
        # only RISKY (logged) commands, never a BLOCKED one
        assert all(safety.classify(c) != "blocked" for c in srv.commands)
    _with_camera(go)


def test_load_with_lagging_output():
    def go(loader, srv):
        mod = loader.load(build.build, "hello")
        assert loader.run(mod, 1) == 0x4C590001
    _with_camera(go, lag=True)


def test_fake_camera_catches_missing_icache_sync():
    """Running code before the I-cache invalidate must fail, so the fake would
    catch a loader that forgot it."""
    def go(loader, srv):
        m0 = build.build("hello", 0x80000000)
        p = loader.alloc(len(m0.blob) + 32)
        base = (p + 15) & ~15
        mod = build.build("hello", base)
        loader.upload(base, mod.words)
        try:
            loader.fc(base, 1)
        except ramload.RamLoadError:
            return
        raise AssertionError("ran stale code without an I-cache invalidate")
    _with_camera(go)


def _ramrun(argv, **kw):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import io
    import contextlib
    import ramrun
    srv = FakeCamera(memory=True, **kw)
    srv.start()
    time.sleep(0.1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ramrun.main(argv + ["-a", "127.0.0.1", "--port", str(srv.port)], keepalive=False)
    return out.getvalue(), srv


def test_ramrun_check_only_is_read_only():
    if not os.path.exists(FW):
        print("  (skipped: no firmware image)")
        return
    text, srv = _ramrun(["hello", "--check-only"])
    assert "preflight passed" in text and "MISMATCH" not in text, text
    sent = [c.split()[0] for c in srv.commands if not (len(c) == 40 and c.isalnum())]
    assert set(sent) <= {"rfiidle", "rl"}, sent


def test_ramrun_hello_end_to_end():
    if not os.path.exists(FW):
        print("  (skipped: no firmware image)")
        return
    text, srv = _ramrun(["hello", "42"])
    assert "ExtraLytro: hello from RAM at 0x" in text and "arg=42" in text, text
    assert "returned 0x4c59002a" in text and "hello_ran = 0xc0de002a" in text, text
    assert "block freed" in text


def test_fc_arg_encoding():
    enc = ramload.RamLoader.fc_arg
    assert enc(0) == "0x0" and enc(0x7FFFFFFF) == "0x7FFFFFFF"
    assert enc(0x80AA8EF0) == "0b" + bin(0x80AA8EF0)[2:]
    assert int(enc(0xFFFFFFFF)[2:], 2) == 0xFFFFFFFF
    assert enc(-1) == "0b" + "1" * 32


def test_old_hex_encoding_would_halt_on_free():
    """Regression for the 2026-12-06 camera halt: passing a KSEG0 pointer to fc
    as 0x.. saturates to 0x7FFFFFFF, and SysFree halts with 'pool not found'."""
    def go(loader, srv):
        p = loader.alloc(64)
        old = loader.fc_arg
        loader.fc_arg = lambda v: f"0x{v & 0xFFFFFFFF:X}"      # the old, broken encoding
        try:
            loader.free(p)
        except ramload.RamLoadError:
            assert "pool not found" in loader.last_output, loader.last_output
            return
        finally:
            loader.fc_arg = old
        raise AssertionError("old encoding did not fail")
    _with_camera(go)


def test_loader_refuses_writes_outside_its_blocks():
    class NoCam:
        def shell(self, *a, **k):
            raise AssertionError("must not send anything")

        def read_uart(self):
            return ""
    ld = ramload.RamLoader(NoCam())
    for addr in (0x80000000, 0x803BE330, 0x81000000):
        try:
            ld.wl(addr, 0)
        except ramload.RamLoadError:
            continue
        raise AssertionError(f"wl {addr:#x} was allowed")
    ld.blocks[0x80900000] = 64
    try:
        ld.wl(0x80900040, 0)                        # one past the end
    except ramload.RamLoadError:
        pass
    else:
        raise AssertionError("wrote past the block")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
