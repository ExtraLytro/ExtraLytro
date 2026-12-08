# ExtraLytro

<img src="brand/github/extralytro-banner.png" alt="ExtraLytro: research, protocol and firmware for Lytro cameras">

[![Tests](https://github.com/ZeddicusZull/ExtraLytro/actions/workflows/tests.yml/badge.svg)](https://github.com/ZeddicusZull/ExtraLytro/actions/workflows/tests.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-E9A23B?style=flat-square)](LICENSE)
![Camera: Lytro F01](https://img.shields.io/badge/camera-Lytro%20F01-15171A?style=flat-square)
![Python 3.12](https://img.shields.io/badge/python-3.12-15171A?style=flat-square&logo=python&logoColor=white)

**Keeping Lytro cameras alive, and finding out what else they can do.**

Lytro made the first consumer light-field camera: it records the direction of
light as well as its colour, so you can refocus a photo after taking it. The
company is gone and its software no longer works. This is the research behind
bringing the cameras back, building on the Wi-Fi unlock from
[ea/lytro_unlock](https://github.com/ea/lytro_unlock).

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

You probably want one of the apps:

| | |
|---|---|
| [**ExtraStudio**](https://github.com/ZeddicusZull/ExtraStudio) | Windows app: get your photos off the camera, refocus, upscale, export |
| [**ExtraCompanion**](https://github.com/ZeddicusZull/ExtraCompanion) | Phone app: remote control and the launcher for on-camera scripts |

This repo is for the research, the protocol and the firmware work behind them.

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
here refuse destructive commands by default and log everything they send. Never
flash firmware before the backup and re-flash checks in FINDINGS.md.

## License

Copyright © 2026 the ExtraLytro contributors.

ExtraLytro is free software: you can redistribute it and/or modify it under the
terms of the [GNU General Public License](LICENSE) as published by the Free
Software Foundation, either **version 3 of the License, or (at your option) any
later version** (GPL-3.0-or-later). It comes with no warranty.

Not covered: the stock firmware is Lytro's and is never committed here, and the
Space Grotesk font in `brand/fonts/` is under the SIL Open Font License (its own
`OFL.txt`).
