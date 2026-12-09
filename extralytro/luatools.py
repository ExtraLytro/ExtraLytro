"""Pack, lint and deploy ExtraLytro's on-camera Lua tools (lua/tools/*.lua).

A packed tool is one self-contained file: a header, an XLY_CONFIG table with
the caller's settings, the shared library lua/lib/xly.lua wrapped as a
function, then the tool body. Nothing depends on the camera's require path.

lint() is the guard for code that runs on the camera. Inside Lua,
rfi.monitor(cmd) runs ANY console command with no safety.py check, so packed
code may only pass it a string literal from MONITOR_ALLOWED. It also rejects
the bindings that write calibration (rfi.lens.offset) or turn on calibration
captures.
"""
from __future__ import annotations

import os
import re

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lua")
LIB = os.path.join(ROOT, "lib", "xly.lua")
TOOLS = os.path.join(ROOT, "tools")
CAMERA_DIR = "i:/lua"                    # the firmware's user script folder

MONITOR_ALLOWED = {"rficapture"}

_FORBIDDEN = [
    (re.compile(r"rfi\s*\.\s*lens\s*\.\s*offset\s*\("), "rfi.lens.offset writes the lens calibration"),
    (re.compile(r"""flag\s*\(\s*["']calibration["']\s*,\s*true"""), "calibration captures"),
    (re.compile(r"rfi\s*\.\s*capture\s*\.\s*calibration\s*\(\s*true"), "calibration captures"),
    (re.compile(r"rfi\s*\.\s*settings\s*\."), "settings writes go through Studio's checked setters"),
    (re.compile(r"\bos\s*\.\s*(remove|rename|execute)"), "file deletes/renames"),
]
_MONITOR_CALL = re.compile(r"rfi\s*\.\s*monitor\s*\(\s*(.*?)\s*\)", re.S)
_NAME = re.compile(r"[a-z][a-z0-9_]{0,30}")


def list_tools() -> list[str]:
    return sorted(f[:-4] for f in os.listdir(TOOLS) if f.endswith(".lua"))


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _strip_comments(src: str) -> str:
    src = re.sub(r"--\[\[.*?\]\]", "", src, flags=re.S)
    return re.sub(r"--[^\n]*", "", src)


def lint(src: str) -> list[str]:
    """Problems in Lua source, [] if none."""
    code = _strip_comments(src)
    problems = []
    for pat, why in _FORBIDDEN:
        if pat.search(code):
            problems.append(f"forbidden: {why}")
    for m in _MONITOR_CALL.finditer(code):
        arg = m.group(1)
        lit = re.fullmatch(r'"([^"\\]*)"|\'([^\'\\]*)\'', arg)
        if not lit:
            problems.append(f"rfi.monitor with a non-literal argument: {arg!r}")
            continue
        cmd = lit.group(1) if lit.group(1) is not None else lit.group(2)
        if cmd not in MONITOR_ALLOWED:
            problems.append(f"rfi.monitor({cmd!r}) is not in MONITOR_ALLOWED")
    if re.search(r"\brfi\s*\[", code):
        problems.append("indexing rfi with [] hides calls from this lint")
    return problems


def lua_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("settings must be finite numbers")
        return repr(v)
    if isinstance(v, str):
        if any(c in v for c in "\\\"\n\r\0"):
            raise ValueError(f"setting text may not contain quotes, backslashes or newlines: {v!r}")
        return f'"{v}"'
    raise TypeError(f"unsupported setting type {type(v).__name__}")


def parse_setting(text: str):
    """'10' -> 10, '0.5' -> 0.5, 'true' -> True, anything else -> str."""
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def pack(name: str, settings: dict | None = None) -> str:
    """Return the packed, linted source of tool `name`."""
    if not _NAME.fullmatch(name) or name not in list_tools():
        raise ValueError(f"unknown tool {name!r}; have {', '.join(list_tools())}")
    settings = settings or {}
    for k in settings:
        if not _NAME.fullmatch(k):
            raise ValueError(f"bad setting name {k!r}")
    cfg = ", ".join(f"{k} = {lua_value(v)}" for k, v in sorted(settings.items()))
    lib, body = _read(LIB), _read(os.path.join(TOOLS, name + ".lua"))
    out = (
        f"-- ExtraLytro tool '{name}' (packed by extralytro/luatools.py; edit lua/tools/{name}.lua)\n"
        f"XLY_CONFIG = {{ {cfg} }}\n"
        "local xly = (function()\n" + lib + "\nend)()\n"
        + body
    )
    problems = lint(out)
    if problems:
        raise ValueError(f"{name}: " + "; ".join(problems))
    return out


def camera_path(name: str) -> str:
    return f"{CAMERA_DIR}/{name}.lua"


def deploy(cam, name: str, settings: dict | None = None, *, run=False, native=True) -> str:
    """Upload a packed tool to i:/lua/<name>.lua; optionally start it.

    native=True uses the wire-protocol upload (camfiles.put_file_native, not yet
    verified on hardware); False uses the slower Lua-console upload.
    """
    from . import camfiles
    data = pack(name, settings).encode("utf-8")
    win = "I:\\LUA\\" + name.upper() + ".LUA"
    if native:
        camfiles.put_file_native(cam, win, data)
    else:
        camfiles.put_file(cam, win, data)
    out = ""
    if run:
        out = cam.shell(f"rfilua2 {camera_path(name)}")
    return out
