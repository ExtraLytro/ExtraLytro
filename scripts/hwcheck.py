"""Hardware checklist: try, on the real camera, what has only been mapped offline.

Runs the steps in order, safest first, stops at the first failure, and writes a
JSON report to out/hwcheck-<time>.json. Over Wi-Fi (join lytro.camera.<nnn>).

    .venv/Scripts/python scripts/hwcheck.py --list
    .venv/Scripts/python scripts/hwcheck.py                 # the safe steps, nothing physical
    .venv/Scripts/python scripts/hwcheck.py --only 4,5
    .venv/Scripts/python scripts/hwcheck.py --physical      # adds step 9 (lens + shutter)

Nothing here flashes, deletes photos or writes C:. Files written: one test file in
I:\\XLYTRO (removed again) and the tools in I:\\LUA\\. Station mode ("join my
home network") is left to a manual run; see ROADMAP.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from extralytro import camfiles, capture, luatools  # noqa: E402
from extralytro import protocol as P  # noqa: E402
from extralytro.client import LytroClient, iter_events  # noqa: E402

OUT = os.path.join(ROOT, "out")


class Ctx:
    def __init__(self, cam, host, interactive):
        self.cam, self.host, self.interactive = cam, host, interactive
        self.photos = []
        self.full_raw = None


def ask(ctx, text):
    if ctx.interactive:
        input(f"\n>>> {text}  [Enter to go on] ")
    else:
        print(f"\n>>> {text}")


# --- steps -------------------------------------------------------------
def step_connect(ctx):
    """Info, unlock, idle timeout off, battery."""
    cam = ctx.cam
    info = cam.info()
    cam.unlock()
    cam.shell("rfiidle 0")
    return {"info": info, "battery": cam.shell("rfibat").strip()[-200:]}


def step_lists(ctx):
    """Native photo list (LOAD 0x02) and dir list (LOAD 0x03) parsers."""
    cam = ctx.cam
    ctx.photos = capture.photo_list(cam)
    if not ctx.photos:
        raise RuntimeError("photo list came back empty")
    ids_ok = all(p["id"].startswith("sha1-") and len(p["id"]) == P.SHA1_ID_LEN for p in ctx.photos)
    first = ctx.photos[0]
    folder = first["path_stem"].rsplit("\\", 1)[0]
    native = capture.dir_list(cam, folder)
    monitor = cam.shell(f"dir {folder}")
    names_seen = sum(1 for e in native if e["name"] and e["name"] in monitor)
    if not ids_ok or names_seen == 0:
        raise RuntimeError(f"parsers look wrong: ids_ok={ids_ok}, names matched {names_seen}")
    return {"photos": len(ctx.photos), "first": first, "folder": folder,
            "dir_native": native[:12], "dir_monitor": monitor[-1500:],
            "note": "dir_native a = attributes, b = size"}


def step_cmd_counter(ctx):
    """QUERY 0x05 command counter: send `ver`, check it moves by exactly one.
    (Decoded offline: it counts monitor commands finished.) Also times it."""
    cam = ctx.cam
    before = cam.commands_done()
    t0 = time.monotonic()
    cam.shell("ver", read=False)
    ok = cam.wait_command(before, timeout=10, poll=0.05)
    took = time.monotonic() - t0
    after = cam.commands_done()
    if not ok or after != before + 1:
        raise RuntimeError(f"counter went {before} -> {after} (finished={ok})")
    return {"before": before, "after": after, "seconds": round(took, 3),
            "last_lambda_first_photo": (ctx.photos[0].get("last_lambda") if getattr(ctx, "photos", None) else None)}


def step_speed(ctx):
    """Download the first photo's RAW with 1 MB reads; time it."""
    p = next((p for p in ctx.photos if p["has_raw"]), None)
    if p is None:
        return {"skipped": "no photo with a RAW"}
    path = p["path_stem"] + ".RAW"
    t0 = time.monotonic()
    data = ctx.cam.download_file(path)
    dt = time.monotonic() - t0
    if len(data) < 16_137_600:
        raise RuntimeError(f"{path}: only {len(data)} bytes")
    ctx.full_raw = (p, data)
    with open(os.path.join(OUT, "hwcheck_full.RAW"), "wb") as f:
        f.write(data)
    return {"path": path, "bytes": len(data), "seconds": round(dt, 2),
            "MB_per_s": round(len(data) / dt / 1e6, 2), "read_chunk": ctx.cam.read_chunk}


def step_upload(ctx):
    """Wi-Fi file upload (LOAD 0x01 write + 0xC5 chunks), read back, clean up."""
    cam = ctx.cam
    data = (b"ExtraLytro upload check " + time.strftime("%Y-%m-%d %H:%M:%S").encode()
            + b"\n" + bytes(range(256)) * 300)               # ~77 KB, several chunks
    path = camfiles.SCRATCH + "\\HWCHECK.BIN"
    t0 = time.monotonic()
    chunks = camfiles.put_file_native(cam, path, data, verify=True)
    dt = time.monotonic() - t0
    gone = camfiles.clean_scratch(cam)
    return {"bytes": len(data), "chunks": chunks, "seconds": round(dt, 2), "cleaned": gone}


def step_events(ctx):
    """Push events on TCP 5677 while you press PLAY twice."""
    ask(ctx, "Press PLAY on the camera twice during the next 10 seconds")
    seen, t0 = [], time.monotonic()
    try:
        for name, detail in iter_events(ctx.host, heartbeats=True, timeout=3):
            seen.append((round(time.monotonic() - t0, 2), name, detail))
            if time.monotonic() - t0 > 10:
                break
    except OSError as e:
        if not seen:
            raise RuntimeError(f"event socket: {e}")
    finally:
        # closing the event connection makes the camera drop the command link too
        ctx.cam.close()
        time.sleep(1)
        ctx.cam.connect()
        ctx.cam.info()
        ctx.cam.unlock()
    names = sorted({n for _, n, _ in seen})
    if not seen:
        raise RuntimeError("no events at all (not even heartbeats)")
    return {"names": names, "first": seen[:20], "count": len(seen)}


def step_bg_port(ctx):
    """Second command server on TCP 5679, used while 5678 stays connected."""
    with LytroClient(host=ctx.host, port=P.COMMAND_PORT_BG, keepalive=False) as bg:
        info = bg.info()
    again = ctx.cam.info()                      # the 5678 link must still answer
    return {"bg_info": info, "main_still_ok": again.get("serial") == info.get("serial")}


def step_craw(ctx):
    """Compressed RAW (LOAD 0x07) for the photo from step 3, decoded and compared."""
    if not ctx.full_raw:
        return {"skipped": "no full RAW from the speed step"}
    p, full = ctx.full_raw
    out = os.path.join(OUT, "hwcheck_compressed.bin")
    t0 = time.monotonic()
    n = capture.download_raw_compressed(ctx.cam, p["id"], out)
    dt = time.monotonic() - t0
    res = {"bytes": n, "seconds": round(dt, 2), "ratio_vs_full": round(n / len(full), 3)}
    try:
        import numpy as np
        from extralytro import craw, rawfmt
        meta, img = P.parse_compressed_raw(open(out, "rb").read())
        dec = craw.decode(meta, img).astype(np.int32)
        ref = rawfmt.unpack12(full[:16_137_600]).reshape(rawfmt.HEIGHT, rawfmt.WIDTH).astype(np.int32)
        diff = np.abs(dec - ref)
        res.update(mean_abs_diff=float(diff.mean()), p99_abs_diff=float(np.percentile(diff, 99)),
                   corr=float(np.corrcoef(dec.ravel()[::97], ref.ravel()[::97])[0, 1]))
    except Exception as e:                       # decoder is the unverified part
        res["decode_error"] = repr(e)
    return res


def _run_tool(ctx, name, settings, wait=60):
    cam = ctx.cam
    luatools.deploy(cam, name, settings, run=True)
    log_path = "I:\\LUA\\" + name.upper() + ".LOG"
    t0, text = time.monotonic(), ""
    while time.monotonic() - t0 < wait:
        time.sleep(2)
        try:
            text = cam.download_file(log_path).decode("latin-1")
        except Exception:
            continue
        if f"{name}: done" in text or f"{name}: stopped" in text:
            break
    return text


def step_lua_probe(ctx):
    """Deploy the read-only probe tool to I:\\LUA and run it."""
    text = _run_tool(ctx, "probe", {"log": "i:/lua/probe.log"}, wait=30)
    if "probe: done" not in text:
        raise RuntimeError("probe did not finish:\n" + text[-2000:])
    return {"log": text}


def step_lua_physical(ctx):
    """Physical: dark frame (shutter stays shut, no cap), small focus bracket, 2-shot interval."""
    ask(ctx, "Point the camera at something close and textured (the dark frame needs no lens cap)")
    res = {"darkframes": _run_tool(ctx, "darkframes", {"count": 1,
                                                       "log": "i:/lua/darkframes.log"})}
    res["focusbracket"] = _run_tool(ctx, "focusbracket", {"count": 3, "step": 20,
                                                          "log": "i:/lua/focusbracket.log"})
    res["intervalometer"] = _run_tool(ctx, "intervalometer", {"count": 2, "interval": 4,
                                                              "log": "i:/lua/intervalometer.log"})
    for k, v in res.items():
        if f"{k}: done" not in v:
            raise RuntimeError(f"{k} did not finish cleanly:\n{v[-1500:]}")
    return res


STEPS = [
    (1, "connect", step_connect, False),
    (2, "lists", step_lists, False),
    (10, "cmd-counter", step_cmd_counter, False),
    (3, "speed", step_speed, False),
    (4, "upload", step_upload, False),
    (5, "events", step_events, False),
    (6, "bg-port", step_bg_port, False),
    (7, "compressed-raw", step_craw, False),
    (8, "lua-probe", step_lua_probe, False),
    (9, "lua-physical", step_lua_physical, True),
]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="10.100.1.1")
    ap.add_argument("--list", action="store_true", help="list the steps and exit")
    ap.add_argument("--only", help="comma-separated step numbers (1 always runs)")
    ap.add_argument("--physical", action="store_true", help="include step 9 (moves the lens, takes shots)")
    ap.add_argument("--yes", action="store_true", help="don't wait for Enter at prompts")
    ap.add_argument("--keep-going", action="store_true", help="carry on after a failed step")
    a = ap.parse_args(argv)

    if a.list:
        for n, name, fn, phys in STEPS:
            print(f"{n}. {name:15s} {'[physical] ' if phys else ''}{fn.__doc__.strip()}")
        return 0
    want = {int(x) for x in a.only.split(",")} | {1} if a.only else None
    os.makedirs(OUT, exist_ok=True)
    report = {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "steps": []}
    failed = False
    with LytroClient(host=a.host, keepalive=True, timeout=60) as cam:
        ctx = Ctx(cam, a.host, interactive=not a.yes)
        for n, name, fn, phys in STEPS:
            if want is not None and n not in want:
                continue
            if phys and not a.physical:
                continue
            print(f"\n== {n}. {name}: {fn.__doc__.strip()}")
            t0 = time.monotonic()
            try:
                res, ok = fn(ctx), True
            except Exception as e:
                res, ok = {"error": repr(e)}, False
            entry = {"n": n, "name": name, "ok": ok, "seconds": round(time.monotonic() - t0, 1), "result": res}
            report["steps"].append(entry)
            print(("PASS" if ok else "FAIL"), json.dumps(res, default=str)[:600])
            if not ok:
                failed = True
                if not a.keep_going:
                    break
        try:
            cam.shell("rfiidle 1")
        except Exception:
            pass
    path = os.path.join(OUT, time.strftime("hwcheck-%Y%m%d-%H%M%S.json"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\nreport: {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
