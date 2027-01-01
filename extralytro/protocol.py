"""Wire protocol for the first-gen Lytro (model F01).

Message framing and command IDs follow the lytro_unlock/lytroctrl reverse
engineering (https://github.com/ea/lytro_unlock). This is a clean reimplementation
with explicit framing so the rest of the client can stay readable.

Frame (little-endian):
    u32 sync   = 0xFAAA55AF
    u32 length          (payload length for a request; expected length for a response)
    u32 flags           (bit0 = no-payload, bit1 = is-response)
    u16 cmd_class        (0xC0..0xC6)
    u8  cmd_sub
    [extra_params bytes]
    [payload bytes]
"""
from __future__ import annotations
import struct

SYNC_HEADER = 0xFAAA55AF

# Command classes
CMD_CTRL = 0xC0
CMD_FW = 0xC1
CMD_LOAD = 0xC2
CMD_CLR = 0xC3
CMD_READ = 0xC4
CMD_FW_UP = 0xC5
CMD_QUERY = 0xC6

# Sub-command values below were read from the stock 1.0a208 dispatcher
# (RfiCommHandleCdbOpcode 0x8000CCE4; see BRAIN_MAP.md section 2). Several differ
# from upstream lytroctrl's guesses (its LOAD 0x0A/0x0B and QUERY 0x0A don't exist).

# CMD_CTRL (0xC0) sub-commands
CTRL_TAKE_PHOTO = 0x00
CTRL_DELETE_FILE = 0x01          # path\0
CTRL_UPDATE_FW = 0x02            # flashes the 0xC1/0xC5 buffer: never sent by this client
CTRL_REBOOT = 0x03
CTRL_SET_TIME = 0x04             # 7 x u16: year, month, day, hour, minute, second, 0
CTRL_DELETE_PICTURE = 0x05       # 24-byte picture record
CTRL_DELETE_PICTURES = 0x06      # concatenated 45-char "sha1-..." ids, 1 separator each
# Wi-Fi settings writers. "Share" = the camera's own access point; "Sync" = station
# mode joining an existing network (`rfiwifimode sync`), settings Manual*.
CTRL_SET_SHARE_SSID = 0x07       # -> ShareModeESSID
CTRL_SET_SYNC_SSID = 0x08        # -> ManualESSID
CTRL_SET_SHARE_PASS = 0x09       # -> ShareModePassphrase
CTRL_SET_SYNC_PASS = 0x0A        # -> ManualAuthToken
CTRL_SET_SYNC_AUTH = 0x0B        # -> ManualAuthType (the firmware's log line says "Share")
CTRL_MANUAL_CTRL = 0x0C
CTRL_WIFI_OFF = 0x0D
CTRL_INJECT_UART = 0xFE
CTRL_EXEC_CMD = 0xFF

# CMD_LOAD (0xC2) sub-commands: each opens a transfer drained by QUERY 0x00 + READ
LOAD_CAMERA_INFO = 0x00
LOAD_FILE = 0x01                 # path\0; extra byte bit0 selects the second open path
LOAD_PHOTO_LIST = 0x02           # binary table, see parse_photo_list()
LOAD_DIR_LIST = 0x03             # path\0 -> see parse_dir_list()
LOAD_SHA1_BATCH = 0x05           # n x (45-char id + kind char)
LOAD_CALIBRATION = 0x06          # crashes this unit (asserts on C:); opt-in only
LOAD_RAW_COMPRESSED = 0x07       # 45-char id\0 -> k-means compressed RAW container
LOAD_CRASH_LOGS = 0x08

# File kinds for LOAD_SHA1_BATCH (the character after each id)
KIND_JPG = "0"
KIND_RAW = "1"
KIND_TXT = "2"
KIND_THUMB = "3"                 # numeric-extension thumbnail (e.g. .128)
KIND_STK = "4"

# CMD_READ (0xC4)
READ_READ = 0x00

# CMD_QUERY (0xC6) sub-commands
QUERY_CONTENT_LENGTH = 0x00
QUERY_STATUS = 0x01              # firmware update status, 3 x 32-bit: progress (float), finished, succeeded
QUERY_READ_UART = 0x02
QUERY_CAMERA_TIME = 0x03
QUERY_CALIB_RECOVER = 0x04       # u32 0/1/2
QUERY_COMMANDS_DONE = 0x05       # u32: monitor commands finished (see query_commands_done)
QUERY_GLOBAL_80020A60 = QUERY_COMMANDS_DONE   # old name
QUERY_BATTERY = 0x06
QUERY_MANUAL_CONTROLS = 0x07     # 32 bytes, see parse_manual_controls()

# MANUAL_CTRL selector (frame byte 15); the value is an ASCII payload
MANUAL_ENABLE = 0x00             # "0"/"1"
MANUAL_CREATIVE = 0x01           # "0"/"1"
MANUAL_ND = 0x02                 # "0"/"1"
MANUAL_ZOOM = 0x03               # float
MANUAL_SHUTTER = 0x04            # float, seconds
MANUAL_ISO = 0x05                # float
MANUAL_PULLUP_MENU = 0x06        # int; UI only (lytroctrl called this "enable")
MANUAL_LIVEVIEW = 0x07           # enable, compression ratio, fps digits

# Push events on TCP 5677 (cb_* table order)
EVENTS = ("HeartbeatTick", "ShutterPressed", "NewPictureAvailable", "PictureDeleted",
          "AllPicturesDeleted", "LikedChanged", "SelfTimerTick", "USBStateChanged",
          "BatteryLevelUpdated", "PictureCapacityUpdated", "ManualControlModeChanged",
          "CreativeModeChanged", "ZoomLevelChanged", "ShutterSpeedChanged",
          "IsoSensitivityChanged", "NeutralDensityFilterChanged")

COMMAND_PORT = 5678
COMMAND_PORT_BG = 5679
EVENT_PORT = 5677
LIVEVIEW_GROUP = ("224.0.0.100", 10101)

SHA1_ID_LEN = 45                 # "sha1-" + 40 hex

_HEADER = struct.Struct("<IIIHB")  # sync,length,flags,cmd_class,cmd_sub  = 15 bytes


class Message:
    __slots__ = ("cmd_class", "cmd_sub", "length", "flags", "extra_params", "payload")

    def __init__(self, cmd_class, cmd_sub, *, payload=b"", length=None,
                 extra_params=None, is_response=False):
        self.cmd_class = cmd_class
        self.cmd_sub = cmd_sub
        self.payload = payload
        self.extra_params = extra_params
        # flags: bit0 set when there is no payload, bit1 set for responses
        self.flags = (int(is_response) << 1) | int(len(payload) == 0)
        if length is not None:
            self.length = length
        else:
            self.length = len(payload)

    def build(self, base_msg_len: int = 0) -> bytes:
        out = _HEADER.pack(SYNC_HEADER, self.length, self.flags,
                           self.cmd_class, self.cmd_sub)
        if self.extra_params:
            out += self.extra_params
        if base_msg_len and len(out) < base_msg_len:
            out += b"\x00" * (base_msg_len - len(out))
        # a request with a payload carries it after the (padded) header
        if not self.flags & 0x01:
            out += self.payload
        return out

    @classmethod
    def parse_header(cls, data: bytes) -> "Message":
        sync, length, flags, cmd_class, cmd_sub = _HEADER.unpack(data[:15])
        if sync != SYNC_HEADER:
            raise ValueError(f"bad sync 0x{sync:08x}")
        msg = cls(cmd_class, cmd_sub, payload=b"")
        msg.flags = flags
        msg.length = length
        if len(data) > 16:
            msg.extra_params = data[16:]
        return msg

    def __repr__(self):
        return (f"Message(cls=0x{self.cmd_class:02x} sub=0x{self.cmd_sub:02x} "
                f"len={self.length} flags={self.flags} "
                f"payload={len(self.payload)}B)")


# ---- request builders ---------------------------------------------------

def exec_cmd(text: str) -> Message:
    """Send a monitor-shell command string (also used for the unlock hash)."""
    return Message(CMD_CTRL, CTRL_EXEC_CMD, payload=text.encode("utf-8") + b"\x00")


def get_camera_info() -> Message:
    return Message(CMD_LOAD, LOAD_CAMERA_INFO)


def content_length() -> Message:
    return Message(CMD_QUERY, QUERY_CONTENT_LENGTH, length=0x4)


def read_chunk(offset: int = 0, size: int = 0xFFFF) -> Message:
    """Read `size` bytes from `offset` of the file set up by load_file.

    The camera reads a 4-byte little-endian offset from byte 15 of the frame
    (carried here as extra_params). Omitting it — as lytroctrl did — makes every
    read return offset 0, so multi-chunk downloads come back as the first chunk
    repeated. Passing the running offset is what makes downloads advance.
    """
    return Message(CMD_READ, READ_READ, length=size,
                   extra_params=struct.pack("<I", offset))


def read_uart() -> Message:
    return Message(CMD_QUERY, QUERY_READ_UART, length=0xFFFFF)


def load_file(path: str) -> Message:
    return Message(CMD_LOAD, LOAD_FILE, payload=path.encode("utf-8") + b"\x00")


def photo_list() -> Message:
    return Message(CMD_LOAD, LOAD_PHOTO_LIST)


def _check_id(pid: str) -> str:
    if len(pid) != SHA1_ID_LEN or not pid.startswith("sha1-"):
        raise ValueError(f"picture id must be 'sha1-' + 40 hex, got {pid!r}")
    return pid


def dir_list(path: str) -> Message:
    """List a camera directory natively (LOAD 0x03); parse with parse_dir_list()."""
    return Message(CMD_LOAD, LOAD_DIR_LIST, payload=path.encode("utf-8") + b"\x00")


def sha1_batch(items) -> Message:
    """Open several files at once by picture id. items: [(id, KIND_*), ...] (max 512)."""
    body = "".join(_check_id(pid) + kind for pid, kind in items)
    return Message(CMD_LOAD, LOAD_SHA1_BATCH, payload=body.encode("ascii") + b"\x00")


def load_raw_compressed(pid: str) -> Message:
    """Open the k-means compressed RAW of one picture (LOAD 0x07). The camera
    compresses before replying, so allow a long timeout. Container: NEEDS-HW."""
    return Message(CMD_LOAD, LOAD_RAW_COMPRESSED, payload=_check_id(pid).encode("ascii") + b"\x00")


def crash_logs() -> Message:
    return Message(CMD_LOAD, LOAD_CRASH_LOGS)


def load_calibration() -> Message:
    """LOAD 0x06. Asserts and reboots our unit (it touches C:); keep opt-in."""
    return Message(CMD_LOAD, LOAD_CALIBRATION)


def query(sub: int, length: int) -> Message:
    return Message(CMD_QUERY, sub, length=length)


def query_manual_controls() -> Message:
    return query(QUERY_MANUAL_CONTROLS, 0x20)


def query_clock() -> Message:
    return query(QUERY_CAMERA_TIME, 0x0E)


def query_commands_done() -> Message:
    """u32 count of monitor commands (CTRL 0xFF) the camera has finished.
    CTRL 0xFF only queues the text: a job on the RfiUsbMonitor thread checks the
    unlock gate, runs the command (FUN_803a0778) and then increments this
    counter under the COACH lock (RfiComm FUN_800087d4, decompiled 2026-12-09).
    The unlock itself and commands refused while locked don't count."""
    return query(QUERY_COMMANDS_DONE, 4)


def set_manual(selector: int, value) -> Message:
    """CTRL 0x0C: set one manual control. value is sent as ASCII text."""
    if selector not in range(0, 8):
        raise ValueError(f"manual selector {selector} out of range")
    if isinstance(value, bool):
        value = int(value)
    return Message(CMD_CTRL, CTRL_MANUAL_CTRL, payload=str(value).encode("utf-8"),
                   extra_params=bytes([selector]))


def battery() -> Message:
    return Message(CMD_QUERY, QUERY_BATTERY, length=0xFF)


def set_zoom(value: str) -> Message:
    return set_manual(MANUAL_ZOOM, value)


def live_view(enable=True, cratio=1, fps=2) -> Message:
    payload = (b"1" if enable else b"0") + f"{cratio}{fps}".encode("utf-8")
    return Message(CMD_CTRL, CTRL_MANUAL_CTRL, payload=payload,
                   extra_params=bytes([MANUAL_LIVEVIEW]))


# ---- response parsers (layouts read from the 1.0a208 code; see BRAIN_MAP.md) ----

PHOTO_FIELDS = ("dir_suffix", "file_prefix", "dir_number", "file_number",
                "has_jpg", "has_raw", "has_txt", "has_thumb", "liked",
                "last_lambda", "id", "date", "orientation")


def _cz(b: bytes) -> str:
    return b.split(b"\x00", 1)[0].decode("latin-1")


def parse_photo_list(data: bytes) -> list[dict]:
    """LOAD 0x02 result: header {u32 version, u32 rec_size, u32 nfields,
    nfields x (u32 field, u32 offset)} then rec_size-byte records."""
    ver, rec, nf = struct.unpack_from("<III", data, 0)
    start = 12 + 8 * nf
    out = []
    for o in range(start, len(data) - rec + 1, rec):
        r = data[o:o + rec]
        d = {
            "dir_suffix": _cz(r[0x00:0x06]),
            "file_prefix": _cz(r[0x08:0x0D]),
            "dir_number": struct.unpack_from("<I", r, 0x10)[0],
            "file_number": struct.unpack_from("<I", r, 0x14)[0],
            "has_jpg": bool(struct.unpack_from("<I", r, 0x18)[0]),
            "has_raw": bool(struct.unpack_from("<I", r, 0x1C)[0]),
            "has_txt": bool(struct.unpack_from("<I", r, 0x20)[0]),
            "has_thumb": bool(struct.unpack_from("<I", r, 0x24)[0]),
            "liked": bool(struct.unpack_from("<I", r, 0x28)[0]),
            # DCF entry +0x40: "lastLambda" from the picture's .INF JSON, as float32
            # (RfiDcf FUN_801529b8): the refocus depth it was last shown at on the
            # camera; 0 until the camera has opened the picture's metadata.
            "last_lambda": struct.unpack_from("<f", r, 0x2C)[0],
            "id": _cz(r[0x30:0x5E]),
            "date": _cz(r[0x60:0x7C]),
            "orientation": struct.unpack_from("<I", r, 0x7C)[0],
        }
        d["path_stem"] = "I:\\DCIM\\%03d%s\\%s%04d" % (
            d["dir_number"], d["dir_suffix"], d["file_prefix"], d["file_number"])
        out.append(d)
    return out


def parse_dir_list(data: bytes) -> list[dict]:
    """LOAD 0x03 result: {u32 1, u32 n, n x (u32 a, u32 b, u32 name_offset), names}.
    a/b come from the FileX find-first/next info block: most likely attributes
    and size (NEEDS-HW to confirm which is which)."""
    if len(data) < 8:
        return []
    _, n = struct.unpack_from("<II", data, 0)
    out = []
    for i in range(n):
        a, b, off = struct.unpack_from("<III", data, 8 + 12 * i)
        out.append({"name": _cz(data[off:off + 256]), "a": a, "b": b})
    return out


def parse_manual_controls(data: bytes) -> dict:
    """QUERY 0x07 result (32 bytes)."""
    manual, creative, zoom = struct.unpack_from("<IIf", data, 0)
    iso, shutter = struct.unpack_from("<dd", data, 0x0C)
    nd = struct.unpack_from("<I", data, 0x1C)[0]
    return {"manual": manual, "creative": creative, "zoom": zoom,
            "iso": iso, "shutter_s": shutter, "nd": nd}


def parse_clock(data: bytes) -> tuple:
    """QUERY 0x03 result: (year, month, day, hour, minute, second)."""
    return struct.unpack_from("<6H", data, 0)


def set_time_payload(year, month, day, hour, minute, second) -> bytes:
    """Payload for CTRL 0x04 (the camera rejects years before 1990)."""
    return struct.pack("<7H", year, month, day, hour, minute, second, 0)


# ---- native file upload (LOAD 0x01 + bit0, then 0xC5 chunks, then 0xC3) ----
# Read from code, NEEDS-HW: the flagged open runs mkdir -p on the parent, deletes
# an existing file of that name, creates it and opens it for writing. A create,
# write or delete on C: hits an assert (crash), so callers must keep to I:.

CLR_CLEAR = 0x00


def open_for_write(path: str) -> Message:
    return Message(CMD_LOAD, LOAD_FILE, payload=path.encode("utf-8") + b"\x00",
                   extra_params=b"\x01")


def write_chunk(offset: int, data: bytes) -> Message:
    """0xC5: the u32 file offset sits at frame bytes 14..17 (overlapping the sub byte)."""
    return Message(CMD_FW_UP, offset & 0xFF, payload=data,
                   extra_params=(offset >> 8).to_bytes(3, "little"))


def clear_transfer() -> Message:
    """0xC3: frees the transfer and closes any file opened by LOAD 0x01."""
    return Message(CMD_CLR, CLR_CLEAR)


def parse_compressed_raw(data: bytes) -> tuple[bytes, bytes]:
    """LOAD 0x07 transfer -> (metadata JSON bytes, compressed image bytes).

    Layout from RfiCommCdbRead state 4: u32 metadata_len, u32 image_len, the
    metadata (JSON, "representation": "rawPackedJpegCompressed" with
    compressionDetails {version, stride, paddingPerTile}), then the image: the
    16,137,600-byte RAW packed into a 3360x3312 YUV frame and JPEG-encoded on the
    camera. Unpacking that frame back to Bayer samples is not decoded yet.
    """
    meta_len, img_len = struct.unpack_from("<II", data, 0)
    if 8 + meta_len + img_len > len(data):
        raise ValueError(f"truncated: header wants {8 + meta_len + img_len}, have {len(data)}")
    return data[8:8 + meta_len], data[8 + meta_len:8 + meta_len + img_len]


# ---- push events (TCP 5677) ----
# Each event is sent as text, "[Name] detail\r" (built with "[%s] %s\r\n" into a
# buffer one byte short, so the trailing "\n" may arrive as NUL or not at all).
# With nothing queued for 100 ms the camera sends "[HeartbeatTick] tick".
# Details by event, from the senders in 1.0a208: NewPictureAvailable/PictureDeleted
# = picture id; AllPicturesDeleted = "all deleted"; LikedChanged = "<id> <0|1>";
# SelfTimerTick = seconds; Manual/Creative/ND = 0|1; Zoom = "%.1f";
# ShutterSpeed/Iso = "%f". USBState/BatteryLevel/PictureCapacity have no sender.

def parse_events(buf: bytes) -> tuple[list[tuple[str, str]], bytes]:
    """Split a received byte stream into (name, detail) events.
    Returns the events and the unconsumed tail (an incomplete line)."""
    out = []
    buf = buf.replace(b"\x00", b"\n").replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    *lines, rest = buf.split(b"\n")
    for ln in lines:
        s = ln.decode("latin-1").strip()
        if s.startswith("[") and "]" in s:
            name, _, detail = s[1:].partition("]")
            out.append((name, detail.strip()))
    return out, rest
