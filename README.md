# ExtraLytro

<img src="brand/github/extralytro-banner.png" alt="ExtraLytro: research, protocol and firmware for Lytro cameras">

[![Tests](https://github.com/ExtraLytro/ExtraLytro/actions/workflows/tests.yml/badge.svg)](https://github.com/ExtraLytro/ExtraLytro/actions/workflows/tests.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-E9A23B?style=flat-square)](LICENSE)
![Camera: Lytro F01](https://img.shields.io/badge/camera-Lytro%20F01-15171A?style=flat-square)
![Python 3.12](https://img.shields.io/badge/python-3.12-15171A?style=flat-square&logo=python&logoColor=white)

**Keeping Lytro cameras alive, and finding out what else they can do.**

Lytro made the first consumer light-field camera: it records the direction of
light as well as its colour, so you can refocus a photo after taking it. The
company is gone and its software no longer works. This is the research behind
bringing the cameras back, building on the Wi-Fi unlock from
[ea/lytro_unlock](https://github.com/ea/lytro_unlock).

> **Early alpha (0.1.0a1).** This is a research repo: source only, tested on one
> camera (F01, firmware 1.0a208). Expect rough edges, and back your photos up first.
> To just get your photos off a Lytro, use [ExtraStudio](https://github.com/ExtraLytro/ExtraStudio).

## What we've found so far

- **Full control without modifying the camera.** A stock first-gen Lytro can be
  unlocked over Wi-Fi or USB, needs no driver, and runs commands, file transfers
  and remote capture. Nothing has to be flashed.
- **Photos decoded from scratch.** The raw sensor files decode into full-colour
  light fields with refocus, depth maps and AI upscaling, matching the camera's
  own colours.

  <img src="docs/images/refocus-cat.gif" width="320" alt="A Lytro photo of a cat being refocused after the shot">

- **A scripting language on board.** The camera has a working Lua 5.1 interpreter
  with its own API for the buttons, screen and capture, so new camera features can
  run on the camera itself.
- **Native code, still no flashing.** Small programs can be loaded into the
  camera's memory and run, then disappear on restart.
- **A path to open firmware** is mapped out, carefully: the camera can't be
  recovered from a bad flash without JTAG.

## Want to use it?

You probably want [**ExtraStudio**](https://github.com/ExtraLytro/ExtraStudio), the desktop app for Windows, Linux and macOS: get your photos off the camera over USB or Wi-Fi (Wi-Fi only on macOS), refocus, upscale and export.

This repo is for the research, the protocol and the firmware work behind them.

## Try the tools

You need Python 3.11 or newer and a Lytro F01.

```bash
git clone https://github.com/ExtraLytro/ExtraLytro.git
cd ExtraLytro
python -m venv .venv
```

Activate it with `.venv\Scripts\activate` on Windows or `source .venv/bin/activate`
elsewhere, then:

```bash
python -m pip install -e ".[decode]"
```

Turn on the camera's Wi-Fi, join its network, and run a read-only first check:

```bash
python scripts/probe.py
```

Simple USB support is here too (`python scripts/probe.py --usb`): info, console, Lua and
downloads. It's verified on Windows only. Linux needs `pip install -e ".[usb]"` and the rule in
[tools/linux](tools/linux/60-extralytro.rules), and is untested; macOS is Wi-Fi only.
Everything else over USB, including taking pictures, is in ExtraStudio.

## Experimental

Worked out from the firmware or tested against a fake camera, but **not yet run on a
real one**:

- Wi-Fi file upload, push events, the second command port and the native photo and folder lists
- compressed RAW download and decoding
- station mode (joining your home network)
- the on-camera Lua tools: intervalometer, focus bracketing, dark frames

`scripts/hwcheck.py` tests most of these on a camera; station mode has its own steps in
[STATION_MODE.md](STATION_MODE.md).

## Which cameras?

The **first-generation Lytro** (the stick camera, model F01). Support for the
second Lytro camera, the **Illum**, is planned for when we can get hold of one to
test with. Until then, everything here is for the F01 only.

## Documentation

- [FINDINGS.md](FINDINGS.md): hardware notes and firmware analysis, the start
  point for how the camera works
- [BRAIN_MAP.md](BRAIN_MAP.md): the whole firmware on one page: wire protocol, events, threads, hardware, open questions
- [LUA_API.md](LUA_API.md): the on-camera Lua API (`rfi.*`), mapped live
- [OPEN_FIRMWARE.md](OPEN_FIRMWARE.md): what open firmware for the F01 would take
- [ROADMAP.md](ROADMAP.md) and [STATUS.md](STATUS.md): what's done and what's next
- [docs/DEVELOPING.md](docs/DEVELOPING.md): code layout, quick start, decoding
  and depth from the command line
- [brand/BRAND.md](brand/BRAND.md): logos, colours and type for all three apps

## Safety

The first-gen Lytro has **no known recovery that does not need JTAG**. The tools
here refuse the destructive commands on their list by default and log what they send. That
catches mistakes, but the list isn't complete and it isn't a sandbox: **a Lua script or native module running on
the camera can do anything**, so read one before you run it. Never
flash firmware before the backup and re-flash checks in FINDINGS.md.

## How this was made

**Directed by a human, tested by a human, brought to life with
[Claude Code](https://claude.com/claude-code).** I could have written this by hand, but it
would have taken me years. I decide what gets built, Claude writes most of the code, and
I try it on my own Lytro. Anything that hasn't run on a real camera yet is listed under
[Experimental](#experimental).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for reporting bugs and sending changes, and
[SECURITY.md](SECURITY.md) for reporting security problems privately.

## License

Copyright © 2026 the ExtraLytro contributors.

ExtraLytro is free software: you can redistribute it and/or modify it under the
terms of the [GNU General Public License](LICENSE) as published by the Free
Software Foundation, either **version 3 of the License, or (at your option) any
later version** (GPL-3.0-or-later). It comes with no warranty.

ExtraLytro is an independent project. It isn't affiliated with or endorsed by Lytro, Inc. or its
successors. "Lytro" is used only to say which cameras it works with.

Not covered: the stock firmware is Lytro's and is never committed here, and the
Space Grotesk font in `brand/fonts/` is under the SIL Open Font License (its own
`OFL.txt`).
