"""Firmware update files (I:\\FIRMWARE.BIN): parse and check them offline.

check() repeats, in order, the checks the F01 firmware 1.0a208 makes before it
burns anything (RfiFirmwareUpdate.c, FUN_801565f8, reached from the monitor
command `rfifwup`; decompiled 2026-12-09, see BRAIN_MAP.md):

  1. the file starts with a JSON object that has string "model" and "version"
     (each < 1024 chars) and integer "dataOffset" and "dataSize";
     "fullBurn" (bool) is optional and only logs a warning when missing;
  2. 0 <= dataSize < file size;
  3. dataOffset is a multiple of 128, >= 0, and dataOffset + dataSize fits;
  4. the file is > 44 bytes and dataOffset + dataSize <= file size - 45;
  5. the last 45 bytes are "sha1-" + 40 lowercase hex digits, the SHA-1 of every
     byte before them. This is a plain checksum: there is no key and no signature.

The firmware reads "model" and "version" but never compares them with the
camera, and rfifwup ignores "fullBurn". The payload (file[dataOffset :
dataOffset+dataSize]) goes straight to the COACH burner (RfiCoach FUN_800fa308).
A file that fails any check is refused before the burn; on the console
`rfifwup` then asserts "Failed to burn", which reboots the camera, with
nothing written.

This module only reads and builds files. It never talks to a camera.
"""
from __future__ import annotations

import hashlib
import json
import re

TRAILER_LEN = 45
TRAILER_TAG = b"sha1-"
_HEX40 = re.compile(rb"[0-9a-f]{40}")


def _header(data: bytes):
    """Decode the leading JSON object (the firmware's parser stops at its end)."""
    text = data[:1 << 16].decode("latin-1")
    obj, end = json.JSONDecoder().raw_decode(text)
    return obj, end


def check(data: bytes) -> list[str]:
    """Problems the firmware would refuse the file for; [] means it would burn it."""
    try:
        h, _ = _header(data)
    except (ValueError, UnicodeDecodeError) as e:
        return [f"no JSON header: {e}"]
    if not isinstance(h, dict):
        return ["header is not a JSON object"]
    problems = []
    for k in ("model", "version"):
        if not isinstance(h.get(k), str) or len(h[k]) > 0x3FF:
            problems.append(f'"{k}" missing, not a string, or too long')
    for k in ("dataOffset", "dataSize"):
        if not isinstance(h.get(k), int) or isinstance(h.get(k), bool):
            problems.append(f'"{k}" missing or not an integer')
    if problems:
        return problems
    n, off, size = len(data), h["dataOffset"], h["dataSize"]
    if size < 0 or size >= n:
        return [f"invalid dataSize {size} for a {n}-byte file"]
    if off & 0x7F or off < 0 or off > n or off + size > n:
        return [f"invalid dataOffset {off} (must be 128-aligned and fit)"]
    if n < 0x2D or off + size >= n - 0x2C:
        return [f"invalid layout: data ends at {off + size}, trailer starts at {n - TRAILER_LEN}"]
    trailer = data[-TRAILER_LEN:]
    if trailer[:5] != TRAILER_TAG:
        return [f"trailer does not start with 'sha1-': {trailer[:5]!r}"]
    want = hashlib.sha1(data[:-TRAILER_LEN]).hexdigest().encode()
    if trailer[5:] != want:
        return [f"checksum mismatch: file says {trailer[5:]!r}, content is {want.decode()}"]
    return []


def parse(data: bytes) -> dict:
    """Header, payload slice and sizes of a file that passes check()."""
    problems = check(data)
    if problems:
        raise ValueError("; ".join(problems))
    h, end = _header(data)
    off, size = h["dataOffset"], h["dataSize"]
    return {"header": h, "header_end": end, "payload": data[off:off + size],
            "full_burn": h.get("fullBurn"), "size": len(data)}


def build(header: dict, payload: bytes) -> bytes:
    """Make an update file the firmware's checks accept (header + pad + payload +
    trailer). For tests and offline tools: writing it to a camera is a separate,
    deliberate step this module doesn't take."""
    h = dict(header)
    h.setdefault("fullBurn", False)
    h["dataSize"] = len(payload)
    h["dataOffset"] = 0
    for _ in range(3):                      # the offset's digits change the header length
        text = json.dumps(h, indent=4).encode() + b"\n"
        off = (len(text) + 0x7F) & ~0x7F
        h["dataOffset"] = off
    text = json.dumps(h, indent=4).encode() + b"\n"
    assert len(text) <= h["dataOffset"]
    body = text + b"\x00" * (h["dataOffset"] - len(text)) + payload
    out = body + TRAILER_TAG + hashlib.sha1(body).hexdigest().encode()
    assert check(out) == [], check(out)
    return out


# ---- the payload: what the burner (Zburn, inside the main app) does with it ----
# Decompiled 2026-12-09 (RfiCoach FUN_800fa308 -> FUN_807e4fe4 -> Burn FUN_807e7df0 /
# FUN_807e81b4 -> SdMmc FUN_807e57a8, sections FUN_807e7368; BRAIN_MAP section 4):
#   payload[0:0x40]   burn descriptor, u32 words; if the u16 at 0x3E is 0x55AA it
#                     is 0xC0 bytes long (the u32 at 0x40 is kept, the rest unused)
#   then a stream of chunks of descriptor word 1 bytes (128 KB in stock):
#   chunk 0           the image's ROM boot header (0x200 B, extended to 0x600)
#   following chunks  section data
DESC_MARK = 0x55AA
MEDIA = {0: "NOR", 1: "NOR", 2: "NAND (NSR)", 3: "NAND (NSR)", 4: "hard disk",
         5: "internal SD/MMC (eMMC)", 6: "OneNAND", 8: "LBA NAND", 9: "NAND",
         11: "internal SD patch"}


def _u32(b: bytes, off: int) -> int:
    return int.from_bytes(b[off:off + 4], "little")


def describe_payload(payload: bytes) -> dict:
    """The burn descriptor and the image's boot-header fields the burner acts on."""
    if len(payload) < 0x40:
        raise ValueError("payload shorter than a burn descriptor")
    ext = int.from_bytes(payload[0x3E:0x40], "little") == DESC_MARK
    desc_len = 0xC0 if ext else 0x40
    chunk = _u32(payload, 0x04)
    media = _u32(payload, 0x08)
    out = {
        "descriptor_len": desc_len,
        "word0": _u32(payload, 0x00),
        "chunk": chunk,
        "media": media,
        "media_name": MEDIA.get(media, "unknown"),
        "force_recover": payload[0x1C] == 1,          # state +0x1264; also erases section 3's FS
        "hash_thread": int.from_bytes(payload[0x3C:0x3E], "little") != 0,
    }
    hdr = payload[desc_len:desc_len + 0x600]
    if len(hdr) >= 0x400:
        out.update({
            "main_addr": _u32(hdr, 0x00), "main_size": _u32(hdr, 0x08),
            "alt_size": _u32(hdr, 0x0C), "main_rom_addr": _u32(hdr, 0x14),
            "recover_area": bool(_u32(hdr, 0x14) & 0x80000000),
            "upgrade": hdr[0x234] != 0,             # 0 = FULL BURN: repartitions the eMMC
            "user_area_location": _u32(hdr, 0x22C),
            "partition_totals": [_u32(hdr, 0x218 + 4 * i) for i in range(3)],
        })
    return out


def risks(data: bytes) -> list[str]:
    """Why burning this file would be dangerous on an F01, beyond what check()
    covers. An empty list means it takes the same path as the stock update:
    an upgrade in place on the eMMC, Recover Area untouched, no forced erase.
    The partition sizes still have to match the camera's (the burner refuses
    otherwise, "Validate total size"), which only the camera knows."""
    p = parse(data)["payload"]
    d = describe_payload(p)
    out = []
    if d["media"] != 5:
        out.append(f"burns to {d['media_name']} (media {d['media']}), not the eMMC")
    if d["chunk"] == 0 or d["chunk"] % 0x200:
        out.append(f"chunk size {d['chunk']} isn't a multiple of 512")
    if d["force_recover"]:
        out.append("FORCE flag set: rewrites the Recover Area and erases section 3's filesystem")
    if "upgrade" not in d:
        out.append("payload too short to hold a boot header")
        return out
    if not d["upgrade"]:
        out.append("FULL BURN: recomputes the partition layout and rewrites the MBR")
    if d["recover_area"]:
        out.append("boot header enables a Recover Area; the stock image doesn't "
                   "(an upgrade then refuses or rewrites the recovery copy)")
    if d["user_area_location"] != 0:
        out.append("unsupported user-area location (the burner refuses it)")
    return out
