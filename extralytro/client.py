"""High-level client for the first-gen Lytro (model F01).

    from extralytro.client import LytroClient
    with LytroClient() as cam:
        cam.unlock()
        print(cam.info())
        print(cam.shell("ver"))
        print(cam.lua('print(_VERSION)'))

Everything is logged to extralytro.log by default. A background keep-alive
thread (correctly sending a query, unlike the original lytroctrl) stops the
camera's watchdog from turning Wi-Fi off. All socket access is serialised with a
lock so the keep-alive and the main thread cannot interleave frames.
"""
from __future__ import annotations
import hashlib
import logging
import socket
import struct
import threading
import time

from . import protocol as P
from . import safety

DEFAULT_HOST = "10.100.1.1"
DEFAULT_PORT = 5678
BASE_MSG_LEN = 28          # TCP framing pad used by the camera
UART_CHUNK_MIN = 450       # SyncUart keeps reading while chunks are >= this
UART_HEADER = b"\x01\x00\x00\x00"
# Read sizes per Read command, measured on one 16 MB RAW over Wi-Fi (ExtraStudio,
# 2026-11-21): 64 KB 0.50 MB/s, 1 MB 1.49 MB/s, 4 MB 1.65 MB/s. A single 16 MB
# read HUNG the camera's network side until a power cycle, so never go past 4 MB.
READ_CHUNK_SAFE = 0xFFFF
READ_CHUNK_FAST = 0x100000
READ_CHUNK_MAX = 0x400000

log = logging.getLogger("extralytro")


def strip_uart_header(payload: bytes) -> bytes:
    """Drop the 8-byte header (u32 = 1 + 4 bytes) the camera puts at the start of
    each READ_UART chunk. Left in, it splits words wherever a chunk boundary
    lands (e.g. 'IMG_0' + header + '008.JPG'). Verified on fw 1.0a208."""
    return payload[8:] if payload[:4] == UART_HEADER else payload


def sha1_hex(msg: str) -> str:
    return hashlib.sha1(msg.encode("utf-8")).hexdigest()


class LytroClient:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=10.0,
                 keepalive=True, logfile="extralytro.log", verbose=False,
                 read_chunk=READ_CHUNK_FAST):
        self.host = host
        self.read_chunk = max(1, min(int(read_chunk), READ_CHUNK_MAX))
        self.port = port
        self.timeout = timeout
        self._want_keepalive = keepalive
        self._sock = None
        self._lock = threading.RLock()
        self._ka_thread = None
        self._ka_stop = threading.Event()
        self._serial = None
        self._unlocked = False
        self._setup_logging(logfile, verbose)

    # -- logging ---------------------------------------------------------
    def _setup_logging(self, logfile, verbose):
        if not log.handlers:
            log.setLevel(logging.DEBUG)
            fh = logging.FileHandler(logfile, encoding="utf-8")
            fh.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(fh)
            sh = logging.StreamHandler()
            sh.setLevel(logging.DEBUG if verbose else logging.INFO)
            sh.setFormatter(logging.Formatter("%(message)s"))
            log.addHandler(sh)

    # -- connection ------------------------------------------------------
    def connect(self):
        log.info("connecting to %s:%d", self.host, self.port)
        self._sock = socket.create_connection((self.host, self.port), self.timeout)
        return self

    def close(self):
        self._stop_keepalive()
        if self._sock:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # -- raw send/recv (lock-guarded) ------------------------------------
    def _send(self, msg: P.Message):
        data = msg.build(base_msg_len=BASE_MSG_LEN)
        log.debug(">>> %r raw=%s", msg, data[:28].hex())
        self._sock.sendall(data[:BASE_MSG_LEN])
        if len(data) > BASE_MSG_LEN:
            self._sock.sendall(data[BASE_MSG_LEN:])

    def _recv(self) -> P.Message:
        data = b""
        while len(data) < BASE_MSG_LEN:
            chunk = self._sock.recv(BASE_MSG_LEN - len(data))
            if not chunk:
                raise ConnectionError("camera closed the connection")
            data += chunk
        msg = P.Message.parse_header(data)
        payload = b""
        while len(payload) < msg.length:
            chunk = self._sock.recv(min(4096, msg.length - len(payload)))
            if not chunk:
                break
            payload += chunk
        msg.payload = payload
        log.debug("<<< %r", msg)
        return msg

    def _transact(self, msg: P.Message) -> P.Message:
        with self._lock:
            self._send(msg)
            return self._recv()

    # -- content read (ContentLength + repeated Read) --------------------
    def _read_stream(self) -> bytes:
        with self._lock:
            self._send(P.content_length())
            cl = self._recv()
            total = struct.unpack("<I", cl.payload[:4])[0]
            data = bytearray()
            while len(data) < total:
                size = min(self.read_chunk, READ_CHUNK_MAX, total - len(data))
                self._send(P.read_chunk(len(data), size))   # offset = bytes so far
                try:
                    m = self._recv()
                except socket.timeout:
                    if size > READ_CHUNK_SAFE:
                        # the link may be out of step now: the caller reconnects
                        # to retry, and this client stays on the safe size
                        self._fall_back_to_safe_chunk(size, "timed out")
                    raise
                if not m.payload:
                    if size > READ_CHUNK_SAFE:
                        self._fall_back_to_safe_chunk(size, "returned no data")
                        continue                     # same offset, smaller read
                    break
                data += m.payload
            return bytes(data[:total])

    def _fall_back_to_safe_chunk(self, size, why):
        log.warning("camera %s for a %d-byte read; using %d-byte reads",
                    why, size, READ_CHUNK_SAFE)
        self.read_chunk = READ_CHUNK_SAFE

    # -- high-level ------------------------------------------------------
    def info(self):
        """Return dict with manufacturer, serial, fw_ver, sw_ver."""
        with self._lock:
            self._send(P.get_camera_info())
            self._recv()
            raw = self._read_stream()

        def field(off):
            end = raw.index(b"\x00", off)
            return raw[off:end].decode("utf-8", "replace")

        d = {
            "manufacturer": field(0),
            "serial": field(256),
            "fw_ver": field(384),
            "sw_ver": field(512),
        }
        # u32 at 0x280: battery level scaled and clamped to 0..100 (1.0a208 code)
        if len(raw) >= 0x284:
            d["battery_pct"] = struct.unpack_from("<I", raw, 0x280)[0]
        self._serial = d["serial"]
        return d

    def unlock(self):
        if self._serial is None:
            self.info()
        secret = sha1_hex(self._serial + " please")
        log.info("unlocking (serial=%s)", self._serial)
        self._transact(P.exec_cmd(secret))
        self._unlocked = True
        if self._want_keepalive:
            self._start_keepalive()
        return True

    def read_uart(self) -> str:
        """Drain the monitor/UART output buffer."""
        out = []
        while True:
            m = self._transact(P.read_uart())
            raw = m.payload
            out.append(strip_uart_header(raw).decode("latin-1"))
            if len(raw) < UART_CHUNK_MIN:
                break
        return "".join(out)

    def commands_done(self) -> int:
        """How many monitor commands the camera has finished (QUERY 0x05).
        NEEDS-HW: decoded from the firmware, not yet polled on a camera."""
        m = self._transact(P.query_commands_done())
        return struct.unpack_from("<I", m.payload.ljust(4, b"\x00"), 0)[0]

    def wait_command(self, before: int, timeout: float = 30.0, poll: float = 0.2) -> bool:
        """Wait until the counter has moved past `before` (read it with
        commands_done() before sending). True when the command has finished."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.commands_done() > before:
                return True
            time.sleep(poll)
        return False

    def shell(self, cmd: str, *, allow_dangerous=False, read=True) -> str:
        """Run a monitor-shell command. Blocks destructive commands by default."""
        kind = safety.check(cmd, allow_dangerous=allow_dangerous)
        if kind == "risky":
            log.warning("RISKY command: %s", cmd)
        else:
            log.info("cmd: %s", cmd)
        self._transact(P.exec_cmd(cmd))
        if read:
            return self.read_uart()
        return ""

    def lua(self, chunk: str, *, thread=False) -> str:
        """Run an inline Lua chunk via rfilua3 (verified present: Lua 5.1.4).

        rfilua3 <chunk> runs the chunk in the lua thread; empty starts the thread.
        """
        if thread:
            return self.shell("rfilua3")
        # keep it to a single line; the monitor splits on the first space
        one_line = " ".join(chunk.splitlines())
        return self.shell("rfilua3 " + one_line)

    def download_file(self, cam_path: str) -> bytes:
        """Read a file off the camera (e.g. 'I:\\DCIM\\...' or a Lua script)."""
        log.info("download %s", cam_path)
        with self._lock:
            self._send(P.load_file(cam_path))
            self._recv()
            return self._read_stream()

    def battery(self) -> bytes:
        return self._transact(P.battery()).payload

    # -- keep-alive ------------------------------------------------------
    def _keepalive_loop(self):
        while not self._ka_stop.wait(25):
            try:
                self._transact(P.get_camera_info())   # actually sent (unlike lytroctrl)
                log.debug("keepalive ping")
            except Exception as e:                    # pragma: no cover
                log.warning("keepalive failed: %s", e)
                return

    def _start_keepalive(self):
        if self._ka_thread and self._ka_thread.is_alive():
            return
        self._ka_stop.clear()
        self._ka_thread = threading.Thread(target=self._keepalive_loop,
                                           name="keepalive", daemon=True)
        self._ka_thread.start()

    def _stop_keepalive(self):
        self._ka_stop.set()
        if self._ka_thread:
            self._ka_thread.join(timeout=2)


def iter_events(host=DEFAULT_HOST, port=P.EVENT_PORT, timeout=5.0, heartbeats=False):
    """Yield (name, detail) push events from the camera's event socket (TCP 5677).

    Verified 2027-01-01 alongside an open command link. CLOSING this connection
    makes the camera drop the command link within 0.2 s: reconnect after it. The camera serves one event
    client at a time and sends "[HeartbeatTick] tick" whenever it is idle for
    100 ms; those are dropped unless heartbeats=True. Stops when the camera
    closes the connection or nothing arrives for `timeout` seconds.
    """
    with socket.create_connection((host, port), timeout=timeout) as s:
        tail = b""
        while True:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                return
            if not chunk:
                return
            events, tail = P.parse_events(tail + chunk)
            for name, detail in events:
                if heartbeats or name != "HeartbeatTick":
                    yield name, detail
