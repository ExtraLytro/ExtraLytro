"""A minimal fake camera that speaks just enough of the protocol to test the
client offline (no hardware needed). It is intentionally simplistic: it validates
framing, answers GetCameraInfo / ContentLength / Read, accepts EXEC_CMD, and
returns canned UART text for a couple of commands.

With memory=True it also emulates the RAM-loading commands (wl / rl / fc) on a
MIPS emulator (cfw/emu.py): stock functions are stubs, uploaded code really
runs. It models the cache rule the real loader must follow: code written with
wl is not executable until ICacheInvalidateRange covers it ("stale I-cache").
lag=True delivers each command's output one READ_UART later, like the camera
sometimes does.
"""
import os
import socket
import struct
import sys
import threading

from extralytro import protocol as P

BASE = 28
SERIAL = "B5000000000"  # fake serial


def _resp(cmd_class, cmd_sub, payload=b""):
    m = P.Message(cmd_class, cmd_sub, payload=payload, is_response=True)
    # response frames carry payload after the padded header, length = payload len
    m.length = len(payload)
    m.flags = 0x02  # response, has payload
    return m.build(base_msg_len=BASE)


class FakeCamera(threading.Thread):
    def __init__(self, host="127.0.0.1", port=0, memory=False, lag=False):
        super().__init__(daemon=True)
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((host, port))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self._pending_stream = None
        self._stream_off = 0
        self.last_exec = None
        self.unlocked = False
        self.uart = ""
        self.late = ""
        self.lag = lag
        self.commands = []
        self.emu = None
        self.stale = set()        # word addresses written but not yet I-cache invalidated
        if memory:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cfw"))
            import emu
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            fw = os.path.join(root, "firmware", "stock", "1.0a208-u.bin")
            image = None
            if os.path.exists(fw):                 # real bytes behind rl of firmware addresses
                sys.path.insert(0, os.path.join(root, "re"))
                from fwimage import FirmwareImage
                image = FirmwareImage(fw)
            self.emu = emu.Emu(emu.stock_addresses(os.path.join(os.path.dirname(emu.__file__), "stock.ld")), image)

    def _info_blob(self):
        blob = bytearray(640)
        blob[0:5] = b"Lytro"
        s = SERIAL.encode()
        blob[256:256 + len(s)] = s
        fw = b"1.0a208"
        blob[384:384 + len(fw)] = fw
        sw = b"1.2.2"
        blob[512:512 + len(sw)] = sw
        return bytes(blob)

    def run(self):
        conn, _ = self.srv.accept()
        with conn:
            while True:
                hdr = self._recvn(conn, BASE)
                if not hdr:
                    return
                sync, length, flags, cclass, csub = struct.unpack("<IIIHB", hdr[:15])
                # read trailing payload for requests that carry one
                payload = b""
                if not flags & 0x01:
                    payload = self._recvn(conn, length) or b""
                self._handle(conn, cclass, csub, length, payload)

    def _handle(self, conn, cclass, csub, length, payload):
        if cclass == P.CMD_LOAD and csub == P.LOAD_CAMERA_INFO:
            self._pending_stream = self._info_blob()
            self._stream_off = 0
            conn.sendall(_resp(cclass, csub))
        elif cclass == P.CMD_QUERY and csub == P.QUERY_CONTENT_LENGTH:
            total = len(self._pending_stream or b"")
            conn.sendall(_resp(cclass, csub, struct.pack("<I", total)))
        elif cclass == P.CMD_READ and csub == P.READ_READ:
            data = self._pending_stream or b""
            chunk = data[self._stream_off:self._stream_off + 4096]
            self._stream_off += len(chunk)
            conn.sendall(_resp(cclass, csub, chunk))
        elif cclass == P.CMD_CTRL and csub == P.CTRL_EXEC_CMD:
            text = payload.split(b"\x00", 1)[0].decode("utf-8", "replace")
            self.last_exec = text
            self.commands.append(text)
            if len(text) == 40 and all(c in "0123456789abcdef" for c in text):
                self.unlocked = True  # looks like the unlock hash
            out = self._uart_for(text)
            if self.lag:
                self.late += out
            else:
                self.uart += out
            conn.sendall(_resp(cclass, csub))
        elif cclass == P.CMD_QUERY and csub == P.QUERY_READ_UART:
            text, self.uart, self.late = self.uart, self.late, ""
            conn.sendall(_resp(cclass, csub, text.encode("latin-1")))
        else:
            conn.sendall(_resp(cclass, csub))

    def _mem(self, cmd):
        e = self.emu
        tok = cmd.split()
        num = (lambda t: int(t, 16) if t.lower().startswith("0x") else int(t))
        if tok[0] == "wl":
            a, v = int(tok[1], 16), num(tok[2])
            e.mu.mem_write(a & 0x1FFFFFFF, struct.pack("<I", v & 0xFFFFFFFF))
            self.stale.add(a)
            return ""
        if tok[0] == "rl":
            a = int(tok[1], 16)
            return f"0x{a:X} = 0x{e.u32(a):X}\r\n"
        if tok[0] == "fc":
            if len(tok) < 2:
                return "No parameters were specified\n"
            # target: sscanf %lX (unsigned hex). Args, as the real cmd_fc does:
            #   0x.. -> sscanf %li: signed, saturates at 0x7FFFFFFF
            #   0b.. -> bit sum, exact 32-bit
            #   anything else -> looked up as a symbol name (none exist on this unit) -> 0
            def fc_arg(t):
                if t.lower().startswith("0x"):
                    return min(int(t, 16), 0x7FFFFFFF)
                if t.lower().startswith("0b"):
                    return int(t[2:], 2) & 0xFFFFFFFF
                return 0
            a, args = int(tok[1], 16), [fc_arg(t) for t in tok[2:]]
            if a == e.stock.get("SysFree") and args[1] not in e.allocs:
                return ("!!!SYSTEM HALT!!!\n***Allocator - pool not found ***\n"
                        "ENTERING DEBUG CONSOLE...\n")
            if a == e.stock.get("ICacheInvalidateRange"):
                self.stale -= {w for w in self.stale if args[0] <= w < args[0] + args[1]}
            if a in self.stale:
                return "*** exception: executed stale I-cache ***\n"
            n = len(e.log)
            r = e.call(a, *args)
            r = r - (1 << 32) if r & 0x80000000 else r
            return "".join(e.log[n:]) + f"Possible return value: {r}\n"
        return None

    def _uart_for(self, cmd):
        if self.emu is not None and cmd and cmd.split()[0] in ("wl", "rl", "fc"):
            return self._mem(cmd)
        if cmd == "ver":
            return "Firmware 1.0a208 (v1.2.2) model F01\n"
        if cmd and cmd.startswith("rfilua3"):
            if "_VERSION" in cmd:
                return "Lua 5.1\n"
            return "ok\n"
        return ""  # short -> client stops reading

    @staticmethod
    def _recvn(conn, n):
        data = b""
        while len(data) < n:
            chunk = conn.recv(n - len(data))
            if not chunk:
                return data or None
            data += chunk
        return data
