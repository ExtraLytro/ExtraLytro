"""Back up everything off the camera: all DCIM captures, the root logs, and the
per-unit calibration blob. Resumable (skips files already saved at the right
size) and retries transient ContentLength=0 / short reads.

    .venv/Scripts/python scripts/backup.py --out backups/A100000000

Firmware CODE is stock (we already have 1.0a208-u.bin, which matches this unit),
so this does not dump flash. The per-unit value is the calibration, which is
saved here (calibration.bin + each capture's .TXT).
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from extralytro import LytroClient, capture as cap, protocol as P  # noqa: E402

DIR_RE = re.compile(r"([A-Za-z0-9_]+\.[A-Za-z0-9]+)\s+\([^)]*\)\s+(\d+)")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# a whole firmware debug-log message, timecode to end of line; it can land in
# the middle of a listing line, and removing it joins that line back up
_LOGMSG = re.compile(r"\[\d{8}\.\d{6}\][^\n]*\n?")


def list_dir(cam, path, passes=2):
    """Return [(name, size), ...] of the files (not dirs) in an absolute camera path."""
    seen = {}
    for _ in range(max(1, passes)):
        txt = cam.shell(f"dir {path}")
        if "can't change" in txt.lower():
            raise RuntimeError(f"camera could not open {path}")
        txt = _LOGMSG.sub("", _ANSI.sub("", txt))
        for m in DIR_RE.finditer(txt):
            name, size = m.group(1), int(m.group(2))
            if name in (".", "..") or "." not in name:
                continue
            seen[name] = max(seen.get(name, 0), size)
    return sorted(seen.items())


def list_folder(cam, folder, passes=2):
    """Return [(name, size), ...] for a DCIM subfolder via `dir`.

    Uses an absolute path: the monitor shell keeps a current directory, so a
    relative `dir DCIM\\<folder>` fails once an earlier `dir` has moved it.
    The output is interleaved with ANSI codes and firmware log messages, which
    are removed before parsing. Listed `passes` times and merged, keeping the
    max size seen per name.
    """
    seen = {}
    for _ in range(max(1, passes)):
        txt = cam.shell(f"dir I:\\DCIM\\{folder}")
        if "can't change" in txt.lower():
            raise RuntimeError(f"camera could not open I:\\DCIM\\{folder}")
        txt = _LOGMSG.sub("", _ANSI.sub("", txt))
        for m in DIR_RE.finditer(txt):
            name, size = m.group(1), int(m.group(2))
            if name in (".", "..") or "." not in name:
                continue
            seen[name] = max(seen.get(name, 0), size)
    return sorted(seen.items())


def fetch(cam, cam_path, dst, expect=None, retries=3):
    if expect is not None and os.path.exists(dst) and os.path.getsize(dst) == expect:
        return "skip", expect
    for attempt in range(retries):
        try:
            n = cap.download_path(cam, cam_path, dst)
            if expect is None or n == expect:
                return ("ok" if attempt == 0 else "ok-retry"), n
        except Exception as e:                       # noqa: BLE001
            last = e
            time.sleep(0.5)
    return "FAIL", 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-a", "--address", default="10.100.1.1")
    ap.add_argument("--out", default="backups/camera")
    ap.add_argument("--folders", nargs="*", default=["100PHOTO", "101PHOTO"])
    ap.add_argument("--system", action="store_true",
                    help="also fetch the A:/B:/C: system files named in re/system_paths.txt")
    ap.add_argument("--calib-blob", action="store_true",
                    help="also try LOAD_CALIBRATION (has timed out and dropped the "
                         "connection on this unit; the --system copy covers the calibration files)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    t0 = time.time()
    total_bytes = 0
    with LytroClient(host=args.address, keepalive=True) as cam:
        cam.unlock()
        cam.read_uart()
        cam.shell("rfiidle 0")        # stop the idle timeout dropping Wi-Fi mid-backup

        # 1) captures
        for folder in args.folders:
            items = list_folder(cam, folder)
            print(f"[{folder}] {len(items)} files")
            dst_dir = os.path.join(args.out, folder)
            for name, size in items:
                cam_path = f"I:\\DCIM\\{folder}\\{name}"
                status, n = fetch(cam, cam_path, os.path.join(dst_dir, name), expect=size)
                total_bytes += n if status.startswith("ok") else 0
                print(f"  {name:20} {size:>10}  {status}")

        # 2) every file in the I:\ root (logs, crash dumps)
        for name, size in list_dir(cam, "I:\\"):
            status, n = fetch(cam, f"I:\\{name}", os.path.join(args.out, name), expect=size)
            total_bytes += n if status.startswith("ok") else 0
            print(f"[root] {name:20} {size:>10}  {status}")

        # 2b) system drives: every A:/B:/C: path the firmware names (calibration,
        #     device configs, settings, markers). Missing files are normal.
        if args.system:
            plist = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "re", "system_paths.txt")
            for cam_path in (l.strip() for l in open(plist, encoding="utf-8")):
                if not cam_path:
                    continue
                rel = cam_path.replace("\\", "/").replace(":", "", 1)
                dst = os.path.join(args.out, "system", *rel.split("/"))
                if os.path.exists(dst):
                    print(f"[sys] {cam_path:40} skip")
                    continue
                status, n = fetch(cam, cam_path.replace("/", "\\"), dst, retries=1)
                if status.startswith("ok") and n == 0:      # absent on this unit
                    os.remove(dst)
                    status = "missing"
                total_bytes += n if status.startswith("ok") else 0
                print(f"[sys] {cam_path:40} {status} ({n} bytes)")

        # 3) per-unit calibration blob (LOAD_CALIBRATION 0xC2/0x06), best-effort.
        #    Each capture's .TXT already carries the MLA + colour calibration, so
        #    this is a nice-to-have; retry a couple of times then move on.
        if args.calib_blob and not os.path.exists(os.path.join(args.out, "calibration.bin")):
            for attempt in range(3):
                try:
                    n = cap.download_calibration(
                        cam, os.path.join(args.out, "calibration.bin"))
                    print(f"[calib] calibration.bin: {n} bytes")
                    break
                except Exception as e:                # noqa: BLE001
                    print(f"[calib] attempt {attempt} failed: {e}")
                    time.sleep(0.5)

        # 4) manual-control snapshot (QUERY 0x07), best-effort. The settings
        #    themselves are B:\SETTINGS.TXT etc., already copied by --system;
        #    the old "QUERY SETTINGS 0x0a" doesn't exist on this firmware.
        try:
            m = cam._transact(P.query_manual_controls())
            if m.payload:
                open(os.path.join(args.out, "manual_controls.bin"), "wb").write(m.payload)
                print(f"[manual] {P.parse_manual_controls(m.payload)}")
        except Exception as e:                        # noqa: BLE001
            print(f"[manual] skipped: {e}")

    print(f"\nDONE: {total_bytes/1e6:.1f} MB in {time.time()-t0:.0f}s -> {args.out}")


if __name__ == "__main__":
    main()
