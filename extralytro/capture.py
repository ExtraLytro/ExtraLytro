r"""Capture and download helpers for the first-gen Lytro (model F01).

These sit on top of LytroClient. The camera stores light-field captures on its
`I:\` volume (e.g. `I:\DCIM\...`). There are two ways to pull a capture:

  * by file path, with the generic LOAD_FILE read (most reliable / verified route);
  * by picture id ("sha1-..."), with the typed LOAD commands (photo list 0x02,
    SHA-1 batch 0x05, compressed RAW 0x07). There is no index-based RAW command.

The exact on-camera file naming and the index-based framing still need to be
confirmed against real hardware; where that is so it is flagged NEEDS-HW below.
The file-path route works with the same read_stream the camera-info call uses and
is the recommended path until the typed commands are verified on a unit.
"""
from __future__ import annotations
import os
import re
import struct
import time

from . import protocol as P


def capture(cam, settle=2.0) -> str:
    """Trigger a light-field capture (rficapture) and return the monitor output.

    Autofocus is irrelevant for a light field — you refocus later — so this just
    fires the shutter. `settle` gives the camera time to write the file.
    """
    if getattr(cam, "transport", "") == "usb":
        # the "USB connected" screen ignores the shutter press
        raise RuntimeError("taking pictures over USB isn't supported here: "
                           "use Wi-Fi, or ExtraStudio")
    out = cam.shell("rficapture")
    time.sleep(settle)
    return out


def list_dir(cam, path="I:\\DCIM") -> str:
    """List a directory on the camera (monitor `dir`). Returns raw text."""
    return cam.shell(f"dir {path}")


_IMG_RE = re.compile(r"(IMG_\d+\.\w+|\S+\.(?:RAW|raw|lfp|LFP|txt|TXT|128|json))")


def parse_dir(text: str):
    """Best-effort pull of filenames out of a `dir` listing (NEEDS-HW tuning)."""
    return _IMG_RE.findall(text)


def download_path(cam, cam_path: str, out_path: str) -> int:
    """Download a file from the camera by path. Returns bytes written."""
    data = cam.download_file(cam_path)
    _ensure_parent(out_path)
    with open(out_path, "wb") as f:
        f.write(data)
    return len(data)


def download_calibration(cam, out_path: str) -> int:
    r"""DISABLED. LOAD_CALIBRATION (0xC2/0x06) crashes the F01 on fw 1.0a208.

    The firmware tries to create a file on C:\ for this request, asserts and
    reboots. `scripts/backup.py --system` copies the calibration files instead.
    """
    raise RuntimeError("LOAD_CALIBRATION crashes the F01 (fw 1.0a208); use "
                       "scripts/backup.py --system to copy the calibration files")


def _open_and_read(cam, msg) -> bytes:
    with cam._lock:
        cam._send(msg)
        cam._recv()
        return cam._read_stream()


def photo_list(cam) -> list:
    """The camera's own picture table (LOAD 0x02): id, folder/file numbers,
    which files exist, date, orientation. NEEDS-HW: layout read from code."""
    return P.parse_photo_list(_open_and_read(cam, P.photo_list()))


def dir_list(cam, path: str) -> list:
    """Native directory listing (LOAD 0x03), no monitor `dir` text parsing."""
    return P.parse_dir_list(_open_and_read(cam, P.dir_list(path)))


def download_raw_compressed(cam, pid: str, out_path: str) -> int:
    """Pull the camera's k-means compressed RAW for picture `pid` (LOAD 0x07).

    The firmware has no plain "RAW by index" command (lytroctrl's 0x0A doesn't
    exist). Use download_path() for the exact .RAW; this one saves the compressed
    container as-is until its format is decoded. NEEDS-HW.
    """
    data = _open_and_read(cam, P.load_raw_compressed(pid))
    _ensure_parent(out_path)
    with open(out_path, "wb") as f:
        f.write(data)
    return len(data)


def capture_and_pull(cam, out_dir="captures", basename=None):
    """Full capture: shoot, find the new file on I:\\DCIM, download it.

    Returns the local path of the downloaded raw, or None if the new file could
    not be identified automatically (in which case list_dir()/download_path()
    let you grab it by hand).
    """
    before = set(parse_dir(list_dir(cam)))
    capture(cam)
    after = parse_dir(list_dir(cam))
    new = [f for f in after if f not in before]
    if not new:
        return None
    name = new[0]
    out = os.path.join(out_dir, basename or name)
    cam_path = "I:\\DCIM\\" + name
    download_path(cam, cam_path, out)
    return out


def _ensure_parent(path):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
