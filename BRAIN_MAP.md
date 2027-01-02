# Map of the brain: the stock F01 firmware, layer by layer

What the first-gen Lytro's firmware (`1.0a208`, shown to users as v1.2.2) does, in one
place: how a host talks to it, what runs inside it, what hardware it drives, and
what we still don't know. Built offline from `firmware/stock/1.0a208-u.bin`, the
system files in our unit backup, and the upstream `lytroctrl` tool. Every claim
says how sure we are. Use **Confirmed** only when it was tested on the camera.
**Read from code** means we read it in the decompiled code but haven't tried it on the camera.

Deeper references: [re/README.md](re/README.md) (tooling, memory map),
[re/MONITOR_COMMANDS.md](re/MONITOR_COMMANDS.md) (486 monitor commands),
[LUA_API.md](LUA_API.md) (`rfi.*`), [OPEN_FIRMWARE.md](OPEN_FIRMWARE.md) (stack, licences).

## 1. The layers at a glance

```
 Host (PC/phone)                                   Camera
 ─────────────────                                 ──────────────────────────────────────────────
 TCP 5678  commands  ─► RfiSocketCommFGThread ─┐
 TCP 5679  commands  ─► RfiSocketCommBGThread ─┼─► RfiCommHandleCdbOpcode (0xC0..0xC6)
 USB mass storage    ─► SCSI vendor CDBs  ─────┘        │
 TCP 5677  events   ◄── RfiSocketCallbackThread         ├─► monitor shell (486 cmds) ─► Lua 5.1 (rfi.*)
 UDP 224.0.0.100:10101 live view H.264 ◄── RfiUdpLiveViewThread
 mDNS _lytro._tcp   ◄── RfimDNSThread                   ▼
                                       Rfi* app layer (capture, UI modes, DCF, settings, IQ)
                                                        ▼
                                       Zoran COACH SDK (ISP, JPEG, display, media, USB)
                                                        ▼
                                       ThreadX + NetX + FileX, Marvell mlan Wi-Fi
                                                        ▼
                                       MIPS32 main CPU + COP (coprocessor)
```

## 2. The command protocol, fully decoded (new)

The same command packets ("CDBs") arrive over Wi-Fi and over USB. `RfiCommHandleCdbOpcode`
(`0x8000CCE4`) jumps on `cdb[0]-0xC0` through a 7-entry table at `0x8000CF6C`. On
the wire, `cdb[0]` is frame byte 12 (the class), `cdb[2]` is byte 14 (the sub-command)
and `cdb[3]` is byte 15 (the first extra byte). Upstream lytroctrl guessed several
of these, and some guesses are wrong. Corrections are flagged ⚠. `extralytro/protocol.py`
now follows these tables (2026-12-08).

**Reply status.** Every command gets a reply header (flags bit1 set). If the handler fails,
the reply's length is 0. If it succeeds, the length is the data length: the bytes read, the
bytes written, or the request payload echoed back. (`RfiSocketCommThread` around
`0x80330060`.)

### 0xC0 CTRL — `RfiCommCdbCtrl` 0x8000956C
| Sub | Meaning | Payload | Notes |
|---|---|---|---|
| 0x00 | take photo | – | Confirmed (lytroctrl) |
| 0x01 | delete file by path | path\0 | `RfiFileDelete`. **A path on C: asserts and the camera reboots** |
| 0x02 | **start firmware update** from the buffer filled by 0xC1/0xC5 | – | spawns `RfiUpdateFirmware`. **Never send** |
| 0x03 | reboot | – | spawns `RfiUsbRebootFirmware` |
| 0x04 | set clock | ≥14 B: u16 year≥1990, month, day, hour, min, sec | validates leap years, 23:59:60 |
| 0x05 | delete one picture | 24-B DCF key | `RfiDcfFindEntry` matches 6 B @0, 5 B @8, u32 @16, u32 @20 against the 0xA8-B DCF entries; emits `PictureDeleted` |
| 0x06 | delete a named list of pictures | N×45-char IDs, back to back | deletes each via `RfiDcf`; emits `AllPicturesDeleted` even for a partial list. lytroctrl: "delete all?" |
| 0x07 | set `ShareModeESSID` (own access point name) | string | |
| 0x08 | set `ManualESSID` (network to join in sync mode) | string | |
| 0x09 | set `ShareModePassphrase` | string | |
| 0x0A | set `ManualAuthToken` (sync-mode password) | string | |
| 0x0B | set `ManualAuthType` | string | **Confirmed:** the setter writes `ManualAuthType` (the sync/station key). The firmware's "Share mode auth type" log line is a mislabeled string, not the real target |
| 0x0C | manual control, selector in `cdb[3]` (table below) | ASCII value | `RfiCommSetManualControl` |
| 0x0D | Wi-Fi off | – | |
| 0xFE | inject one char into the UART input | 1 B | |
| 0xFF | run a monitor command | text\0 | the unlock + everything we do |

**Manual control selectors (0xC0/0x0C, `cdb[3]`)** ⚠ lytroctrl's "0x06 = enable manual" is wrong:
| Sel | Sets | Value | Event emitted |
|---|---|---|---|
| 0 | manual controls on/off | "0"/"1" | ManualControlModeChanged (10) |
| 1 | creative mode on/off | "0"/"1" | CreativeModeChanged (11) |
| 2 | ND filter engaged | "0"/"1" | NeutralDensityFilterChanged (15) |
| 3 | zoom | float (clamped to lens range) | (lens move) |
| 4 | shutter speed | float | ShutterSpeedChanged (13) |
| 5 | ISO | float | IsoSensitivityChanged (14) |
| 6 | pull-up menu | int | UI only |
| 7 | UDP live view | 3 ASCII digits + 2: enable, compression ratio, fps/delay | starts `RfiUdpLiveViewThread` |

### 0xC1 FW — `RfiCommCdbFwSize` 0x80009D70
Allocates a firmware buffer of `u32 @cdb[2]` bytes (max 0x3200000 = 50 MB). It's the first step of an update. **Dangerous**.

### 0xC2 LOAD — `RfiCommCdbLoad` 0x8000BB6C
Opens a "transfer" that 0xC6/0x00 (length) and 0xC4 (read) then drain.
| Sub | Function | Meaning | Notes |
|---|---|---|---|
| 0x00 | `RfiCommOpenCameraInfo` | camera info block (0x284 B): manufacturer @0, serial @0x100, fw @0x180, sw @0x200, **battery % u32 @0x280** | Confirmed (strings) |
| 0x01 | (inline) | open file by path. `cdb[3]` bit0 = 0: read. bit0 = 1: **create for write** (see below) | read Confirmed |
| 0x02 | `RfiCommOpenPhotoList` | binary picture table (layout below) | Confirmed (fetch), layout read from code |
| 0x03 | `RfiCommOpenDirList` | **directory listing**: `{u32 1; u32 n; n×(u32 a, u32 b, u32 nameOff); names}` (a = attributes: 16 folder, 32 file; b = size; confirmed) | new, not in lytroctrl |
| 0x05 | `RfiCommOpenSha1Batch` | up to 512 files: each a 45-char id + 1 kind char | ⚠ lytroctrl calls it "PHOTO" |
| 0x06 | `RfiCommOpenCalibration` | packs `C:\T1CALIB\*` | **crashes our unit**, see STATUS.md |
| 0x07 | `RfiCommOpenRAW` | **compressed RAW** of one picture by id (container below) | ⚠ lytroctrl: RAW=0x0A, which doesn't exist |
| 0x08 | `RfiCommOpenCrashLogs` | all `I:\CRASH*` logs packed | ⚠ lytroctrl: 0x0B, which doesn't exist |
| 0x04, ≥0x09 | – | fail | |

**Picture ids and kinds.** A picture id is `sha1-` plus 40 hex digits (45 characters), the
same as `RfiDcfIdToPath` (`0x801518D4`) matches. The kind character picks the file:
`'0'` JPG, `'1'` RAW, `'2'` TXT, `'3'` numeric thumbnail (`.128` and so on), `'4'` STK.
Paths follow `I:\DCIM\%03d%s\%s%04d.%s`, for example `I:\DCIM\100PHOTO\IMG_0024.RAW`.

**Photo list (LOAD 0x02).** The header is `u32 version=1, u32 record_size=0x80, u32 nfields=10`,
then 10 `(field, offset)` pairs (0x5C bytes in total), then one 0x80-byte record per picture:
| Off | Field |
|---|---|
| 0x00 | folder suffix (`PHOTO`), 6 B |
| 0x08 | file prefix (`IMG_`), 5 B |
| 0x10 / 0x14 | u32 folder number (100) / u32 file number |
| 0x18–0x24 | u32 has JPG / RAW / TXT / numeric thumbnail (DCF kinds 0, 1, 2, 4) |
| 0x28 | u32 **liked** (DCF entry +0x3C, `RfiDcfGetLiked`) |
| 0x2C | f32 **`lastLambda`**: DCF entry +0x40, read from the picture's `.INF` JSON (`RfiDcf FUN_801529b8`). It's the refocus depth the picture was last shown at on the camera; 0 until the camera has loaded that metadata. Entry +0x44 is `importedToPc` and +0x48 is `refocused3` (decompiled 2026-12-09) |
| 0x30 | picture id, 46 B |
| 0x60 | date text, 28 B |
| 0x7C | u32 orientation (from the picture's JSON) |

**Compressed RAW (LOAD 0x07).** `RfiRawCompressJob` (`0x800DB324`) runs three steps:
1. **Pack** (`RfiRawPackYuv`, `0x800DA874`): reads the 16,137,600-byte RAW and spreads its 12-bit
   samples over a 3360×3312 frame:
   - Raw rows `2m` and `2m+1` go to frame row `(m % 9)·184 + m // 9`. The odd row lands 1656 rows lower.
   - Sample pair `i` in a row goes to column `(i % 5)·336 + i // 5`. The pair's second sample lands 1680 columns to the right.
2. **Quantise:** if the value range is at least 512 levels, it builds a 4096-bin histogram and runs
   30 rounds of k-means. Each sample becomes the 8-bit index of its nearest level, and the frame
   is JPEG-encoded.
3. **Metadata** (`RfiRawCompressJson`, `0x800DA43C`): rewrites the picture's own `.TXT` JSON with
   `representation: "rawPackedJpegCompressed"`, a `compressionDetails` block (`version "1.0"`,
   `stride`, `paddingPerTile`, and `codes`, the 256 levels), plus a `compressedFrame` reference.

The transfer is `u32 metadata_len, u32 image_len`, then the metadata, then the JPEG. It's
lossy: up to 256 levels plus JPEG error. `extralytro/craw.py` undoes the layout and the code
lookup. The tile geometry is checked as an exact round trip, and the
decoder was checked on a real transfer (2027-01-01): 4.6 MB in 8 s against 16.1 MB in 18 s,
mean error 11 of 4095. Still to confirm: what's stored when the range is under 512 (no
`codes` are written then).

### 0xC3 CLR — `RfiCommFreeTransferBuffers` 0x80008D0C
Frees all transfer buffers for this transport. It also **closes a file** opened by LOAD 0x01
(through the open-file registry in RfiSystem.c).

### 0xC4 READ — `RfiCommCdbRead` 0x8000BE84
Reads the open transfer. The `u32` offset is at frame byte 15 (our fix, Confirmed). The handler
switches on a per-slot transfer *kind* set when the transfer was opened:
- **1 — memory buffer:** copies from the buffer pointer (used by QUERY-style reads).
- **2 — multi-file (DCF):** concatenates several files back to back, each a 0x34-byte entry in a
  table, opening each with `RfiDcf…`/`RfiSystem` by liked-vs-all; this is the whole-library pull.
- **3 — single file:** `RfiFileRead`, seeking if the offset jumps (plain photo download).
- **4 — compressed RAW:** the `[CRAW] Packing transfer buffer` path. It sends an **8-byte header
  (the two `u32` lengths), then the metadata segment, then the image segment** — exactly the
  container `parse_compressed_raw` expects. The buffers are freed with `FUN_800089ec` at the end.

For slot 0, a read whose length is a multiple of 64 gets one extra NUL byte appended (so the
length comes back `+1`); the client already tolerates this.

### 0xC5 WRITE — `RfiCommCdbWrite` 0x8000C630
Host→camera data. The `u32` offset sits at frame bytes 14–17, overlapping the sub-command byte.
In state 1 it copies into the open memory buffer (the firmware buffer after 0xC1).
In state 3 (a file opened by LOAD 0x01) it calls **`RfiFileWrite`**, seeking first if the
offset jumps. On the camera the reply length was 1 for every successful write, not the
number of bytes written.

**Wi-Fi file upload** (confirmed 2027-01-01): LOAD 0x01 with `cdb[3]=1` goes through
`RfiSystemCreateForWrite`. That creates any missing parent folders (`RfiMkdirParents`),
deletes an existing file of the same name and creates a new one (`RfiFileCreate`), then opens
it for writing. Next come 0xC5 chunks, then 0xC3 to close. **A create or write on C: asserts
and reboots the camera.** `camfiles.put_file_native()` does this flow for `I:\` paths only and
reads the file back to check it. 77 KB took 1.8 s. A file stays open after it is read
back, and `del` fails until another 0xC3.

### 0xC6 QUERY — `RfiCommCdbQuery` 0x8000C7DC
| Sub | Returns |
|---|---|
| 0x00 | open transfer length (u32) — Confirmed |
| 0x01 | **firmware-flash progress**, 12 B: f32 fraction done, u32 done flag (0 burning, 1 done), u32 result code. Polled during UPDATE_FW (CTRL 0x02); `RfiCoach::FUN_800fa308` wraps the COP burn in `FUN_807e4fe4` "Downloading from RAM Buffer" |
| 0x02 | UART log buffer: `u32 1, u32 len, text` — Confirmed |
| 0x03 | clock: 6×u16 year, month, day, h, m, s + 2 pad (14 B) |
| 0x04 | calibration-recover state 0/1/2 |
| 0x05 | **monitor commands finished** (u32 at `0x80020A60`). CTRL 0xFF only queues a command. A job on the `RfiUsbMonitor` thread (`RfiComm FUN_800087d4`) checks the unlock gate, runs the command and then increments this counter under the COACH lock. The unlock and refused commands don't count. Poll it to know a command has finished: `LytroClient.commands_done()` / `wait_command()` (decompiled 2026-12-09; not yet polled on a camera) |
| 0x06 | battery (u32 via the power object) |
| 0x07 | **manual controls**, 32 B: u32 manual, u32 creative, f32 zoom, f64 ISO, f64 shutter (s), u32 ND |
| ≥0x08 | fail. ⚠ lytroctrl's `QUERY_SETTINGS = 0x0A` doesn't exist (removed from our client) |

### Other network endpoints
- **TCP 5679** (`NetCommBG`): a second, identical command server. It answers while
  5678 is open, and closing it leaves 5678 alone (2027-01-01). Two transfers at once: untested.
- **TCP 5677** event server (`RfiSocketCallbackTCPServerSocket`). It serves one client at a time.
  **Closing this connection makes the camera drop the 5678 link too**, within 0.2 s (3 of 3, 2027-01-01).
  Each event goes on the wire as **plain text, `[Name] detail\r`**, built with `"[%s] %s\r\n"` into
  a buffer one byte short, so the `\n` doesn't arrive. There is no binary header. If nothing is
  queued for 100 ms it sends `[HeartbeatTick] tick`, so the stream doubles as a keepalive.
  Connecting also posts ClientConnected to the Wi-Fi state machine.
  | Id | Name | Detail | Sent by |
  |---|---|---|---|
  | 0 | HeartbeatTick | `tick` | idle timer |
  | 1 | ShutterPressed | – | main button callback |
  | 2 | NewPictureAvailable | picture id | capture done |
  | 3 | PictureDeleted | picture id | CTRL 0x05, playback delete |
  | 4 | AllPicturesDeleted | `all deleted` | CTRL 0x06, menu delete-all |
  | 5 | LikedChanged | `<id> <0\|1>` | playback "like" |
  | 6 | SelfTimerTick | seconds left | self-timer |
  | 7–9 | USBStateChanged, BatteryLevelUpdated, PictureCapacityUpdated | – | **no sender in 1.0a208** |
  | 10 / 11 / 15 | ManualControlMode / CreativeMode / NeutralDensityFilter Changed | `0`/`1` | manual control, UI |
  | 12 | ZoomLevelChanged | `%.1f` | zoom |
  | 13 / 14 | ShutterSpeed / IsoSensitivity Changed | `%f` | manual control, UI |

  Internally `RfiSocketCallbackSendEvent` queues a `{u32 id, char text[64]}` message to a ThreadX
  queue (`tx_queue_send`); the reader thread looks the name up by id and formats the wire line.
  Nothing is queued unless a client is connected, and the detail text is capped at 64 bytes.
  `protocol.parse_events()` and `client.iter_events()` handle this stream.
- **UDP live view**: H.264 video, 128×128 at about 14 frames/s, multicast to
  `224.0.0.100:10101`. **Confirmed** by ExtraStudio on the camera (2026-12-07).
- **mDNS** `_lytro._tcp` (`RfimDNSThread`).

### Wi-Fi modes: the camera can join your network
`rfiwifimode [off|sync|share]` (`0x80335E00`) switches the radio. In the firmware's state
machine 0 is off, 1–2 are **sync** (station: StaConnecting/StaConnected) and 3/5 are **share**
(the camera's own access point, the mode we use now). Sync mode joins `ManualESSID` with
`ManualAuthType`/`ManualAuthToken`. It uses DHCP unless `DHCPEnabled` is false, in which case it
uses `ManualIPAddress`/`ManualNetmask`/`ManualDefaultGateway`/`ManualDNSServer`.
- **Auth types** (the connect code around `0x80334540`): `ManualAuthType` is compared to
  `"WPA2"` and `"WEP"`. Anything else, including the stored `NONE`, means open, no auth. With
  WPA2, a 64-character token is used as a raw PSK, otherwise as a passphrase. If the settings are
  empty, ESSID `lytro` and auth `WPA2` are used. The DHCP hostname is `lytro.camera.<serial>`.
- **Share mode:** ESSID `lytro.camera.%c%c%c` (the last 3 serial digits) unless one is stored. If
  no passphrase is stored, one is generated. The camera then logs `[Wifi] starting AP with
  ESSID [..] and passphrase [..]` to the UART buffer, so QUERY 0x02 / `read_uart` shows the AP
  password to any connected client. It runs a DHCP server at `10.100.1.1`.
- The sync keys can be set with CTRL 0x08/0x0A/0x0B (C strings, RAM settings DB) or `rfisetsetting`.
- **Decompiled 2026-12-09** (`FUN_80333bbc`, the Wi-Fi thread): the mode is a RAM variable (no
  settings key), so a restart clears it. A failed join or DHCP has **no fallback** to share mode:
  the station link is dropped and the idle timer turns Wi-Fi off after a fixed 300 s
  (`FUN_80180da4` returns 300). The DHCP wait is up to ~100 s. The password is logged in clear text
  on set and on join. `DynamicAPMode` is read in the sync path but not used. Review and guarded
  helper: [STATION_MODE.md](STATION_MODE.md), `extralytro/station.py`. Not tried on hardware yet.

The **`wifi` monitor command** is a full Marvell "embWiSe" console. Its help text is at
`0x801FC094`:
- `mode` 0/1/2 = adhoc/BSS/SoftAP, `essid`, `channel`, `sta scan`, `sta wpa ESSID PASS`, `ifconfig`, `print`
- Wi-Fi Direct: `wd mode`
- iperf-style `tcp_srv`/`tcp_cli`
- `mfg` RF test modes (continuous Tx, Tx power, channel)

`safety.py` now blocks `wifi mfg`, allows `print`/`mac`/`showmem`/`sta scan`, and treats every
other `wifi` sub-command, and `rfiwifimode <mode>`, as risky.

## 3. What runs inside (≈95 named threads, [re/threads.tsv](re/threads.tsv))
Grouped by job (names verbatim from `RfiThreadCreate` call sites):
- **Boot:** RfiColdBoot, RfiCleanBoot, RfiMainBoot3/4, RfiBootDoneAggreagator, RfiMainFilesystemCheck/Recover, RfiMountDone, RfiLoadModel/Serno/MLA/Lens/FWVersion, RfiDetectPcbRevs, RfiSettingsLoad
- **Capture pipeline:** RfiCaptureInfo→Metadata→QpThumb→Compress→SaveRaw, each with a `…Store` twin; RfiCapturePoolChecker; RfiStoreDone; `_RfiRawRead/Json/JpegThread`
- **Lens/AF/exposure:** RfiInitLens, RfiLvAfControlThread, RfiFocusSweepThread, FlickerDetect, FlickerMakeStrip
- **UI:** RfiMainEventLoop, RfiViewControlThread, RfiUiRendererYuv/ArgbThread, RfiUiPbAssetMgrThread, RfiUiTimerThread, RfiGestures(+Usb/SingleTap/Power), RfiLongHoldShutDown, RfiUiModeEmergencyShutdownThread
- **Devices:** RfiIte7260Server (touch), RfiAdxl345Server (accelerometer), RfiBq27x10Server (gas gauge), RfiButtonServer, RfiSliderServer, RfiPowerServer, RfiMcuIsAliveThread, RfiIliGammaReloader (LCD)
- **Comms:** RfiSocketCommFG/BGThread, RfiSocketCallbackThread, RfiUdpLiveViewThread, RfiCommWifiControlThread, RfiWifiThread/Init/SettingsThread, RfimDNSThread, RfiUsbMonitor, RfiGesturesUsbThread, RfiMainUsbMediaInsert, MediaPollThread
- **Scripting/debug:** RfiLuaRun, RfiUARTClientTest, RfiConsoleIpuClobberLoop, RfiSystemCopPrinter/ErrorHandler, RfiCoachPoolCopAllocator
- **Comms jobs:** RfiKmeansCompressThread, RfiUpdateFirmware, RfiUsbRebootFirmware

## 4. Hardware the firmware drives
From driver source names, thread names and the `C:\DEVICES\*.TXT` factory records.
| Part | Chip / evidence |
|---|---|
| SoC | Zoran COACH (MIPS32 main + COP + ARC), DDR (`Dram.c`) |
| Image sensor | Aptina **MT9F001** (`RfiMt9f001.c`), 3280×3280, 1.4 µm pixels |
| Microlens array | 14 µm pitch, 25 µm above sensor (`MLA.TXT`, `MODEL.TXT`) |
| Lens / shutter / ND / iris | Renesas **R2A30440NP** + **R2A30423NP** drivers (`RfiLensZoom/Focus/ND/Shutter/IrisApi.c`). 8× zoom table, ND ≈3.9 stops |
| Storage | Samsung 8 GB eMMC (`EMMC.TXT`), FileX FAT/exFAT |
| Wi-Fi | Marvell 88W8787 over SDIO (`moal_zcoach.c`, `Sdio.c`) |
| Touch | ITE **IT7260** (`RfiIte7260.c`), plus a capacitive slider |
| Accelerometer | ADI **ADXL345** |
| Battery | TI **bq27x10** gas gauge, Summit **SMB136** charger (boot stage) |
| Display | ILI-series LCD controller (`RfiIliGammaReloader`, `cmd_rfilcded`) |
| Housekeeping MCU | "Firefly" MCU (`RfiFireflyPower/Button.c`, `RfiMcu.c`, `rfimcusetserno`) |
| Boards | main A6, LCD A6, USB A6, sensor A8 (this unit) |

### Peripheral address map (first pass, [re/mmio.tsv](re/mmio.tsv))
Uncached bases loaded by `lui`, labelled by the source files that touch them. These are
**guesses from usage**. Some hits (`0xAAAA…`, `0xAFAF…`, `0xB852…`) are fill patterns or
float constants, not registers.
`B0000000` clock/system control (Cgu) · `B0010000` UART FIFO · `B0080000` media/flash
controller (Fcu, Fs) · `B0100000` USB device (DriverWired) · `B0180000` JPEG codec ·
`B0200000` ADC/serial · `B0800000` inter-CPU spinlocks/IPC · `B1000000`/`B2000000`/`B4000000`
display · `B1800000` I²C (Gsiu 2-wire) · `B5000000` AE/AWB statistics · `B6000000` ISP
filters (lens shading, chroma) · `B8000000`/`B8010000` DRAM controller · `B9000000`/`BC000000`
sensor interface/config · `BFC00000` boot ROM.

### The update package: nine MIPS images
`fwimage.py` carves the `1.0a208-u.bin` update into nine ELFs. All are MIPS32-LE. Identified by
their entry, flags and strings:
| ELF (offset) | Size | Entry | What it is |
|---|---|---|---|
| `elf_0000940` | 8 KB | `0x81000C9D` | second-stage **bootloader** (below) |
| `elf_0002940` | 4.3 MB | `0x80000608` | **main application** (everything mapped above) |
| `elf_0420540` | 2.4 MB | `0x80000608` | **USB / camera-command** image (`USB CamCmd queue`, calib-image checks) |
| `elf_0678a14` | 1.9 MB | `0x80000608` | **Zburn** — the flashing + Recover-Area manager (below) |
| `elf_0840868` | 4.6 MB | `0x80000608` | **calibration / manufacturing** image (`calib-target-L62.png`, test targets) |
| `elf_0ca8740` | 16 KB | `0xBFC08000` | COP kernel `CopMasking.c` (audio masking) |
| `elf_0cac740` | 16 KB | `0xBFC08000` | COP kernel `CopNmrLoop1.c` (audio noise-to-mask loop) |
| `elf_0cb0740` | 16 KB | `0xBFC08000` | COP kernel `CopQTTable.c` (audio masking thresholds) |
| `elf_0cb4740` | 1.3 MB | `0xBFC08000` | COP `CopTransform.c` + the **build manifest** (commit `fec5f2a…`, built 2013-09-04, v1.2.2 build 208, `ofw:false`) and charge/menu Lua |

The four **COP** kernels are an **audio codec**, going by their own function names:
`prvComputeMaskFromSubBarkExcitation`, `prvDecodeAndComputeNmr`, `prvGetMaskingThresholdMono`,
`auResampleWeightFactorBark`, `prvTransformMono`. (Corrected 2026-12-26: this page used to call
them imaging kernels.)

### Zburn: the on-device flasher and Recover Area (`elf_0678a14`)
From its strings (`Zburn/Burn/Burn.c`, `Zburn/Burn/SdMmc/SdMmc.c`) — not yet imported into
Ghidra, so this is the architecture, not the byte-level protocol:
- Burns to **eMMC (SD/MMC)**, **NOR**, or **NAND (NSR)**. A burn is a list of sections, each with
  `start sector`, `burn size` and `total size`; it refuses if `code+partitions > flash size`.
- A **Recover Area** holds a backup boot header. The upgrader can enable/disable/upgrade it or
  keep the old configuration. On a bad boot header it can "Restore boot header from recover area"
  and "Reset ROM Boot header". **This doesn't help on the F01:** its Recover Area is almost
  certainly off, and this code only runs once the main image has started (see "Conclusion for
  flashing" below).
- The burn descriptor is parsed by `Burn::FUN_807E7DF0` (`Zburn/Burn/Burn.c`) into a 0x12F8-byte
  state object: a target type at +0x08 (0/1 NOR, NAND, SD), a section start/size, flags, and a
  `0x55AA` marker at +0x3E guarding an extra u32.
- The recover-area handlers were located by string xref (the analyzer never disassembled them —
  they are reached only through pointer tables). Entry points in `elf_0678a14`:
  `0x807E63D0` burn-from-recover-area, `0x807E5C68` restore-boot-header,
  `0x807E5FEC` reset-ROM-boot-header, `0x807E6124` update-boot-sector, `0x807E5D28`
  recover-area-config. A clean byte-level reverse needs a full re-analysis pass over the Zburn
  program with these made into functions first (`re/ghidra/DecompileAt.java` forces them in); the
  one-off force-decompile gives poor frame recovery. That is the concrete next step.

### The update path, end to end (decompiled 2026-12-09)
**Correction:** the Zburn code is not a separate program. Its addresses (`0x807E5xxx`) lie inside
the main app's third segment (`0x80657780`–`0x8081F580`); the "`elf_0678a14`" carve starts in the
middle of that segment. Decompile it in `elf_0002940.elf`, where the names and callers are.

`rfifwup` (`0x8013D3C4`) → `RfiFirmwareUpdate FUN_80156c90("I:\FIRMWARE.BIN")`:
1. `FUN_801569c0` reads the whole file into one heap buffer (64 KB `RfiFileRead`s; a short
   read fails it).
2. `FUN_801565f8` checks the file — exactly what `extralytro/fwfile.check()` repeats offline:
   JSON header with string `model`/`version` (< 1024 chars), integer `dataOffset` and
   `dataSize`, optional bool `fullBurn`; `0 <= dataSize < size`; `dataOffset` 128-aligned and
   in range; data must end before the 45-byte trailer; trailer = `"sha1-"` + 40 lowercase hex
   SHA-1 of everything before it. **No key, no signature.** `model` and `version` are copied
   out but **never compared** with the camera; `fullBurn` is returned and then ignored.
3. `FUN_801564ec` → `RfiCoach FUN_800fa308(payload, size)` burns the payload ("Burning Coach
   firmware"); QUERY 0x01 reports its progress.
4. Any failure → `rfifwup` asserts "Failed to burn" → the camera reboots. Nothing was written.

**Recover Area decision** (`Zburn/Burn/SdMmc/SdMmc.c`, `FUN_807e5d28`). The burner reads the
current 0x200-byte boot header and the new image's one:
- if the new image's sizes (main + alt) are bigger than the current ones, or its MainRomAddr
  is set, it refuses ("UNABLE TO UPGRADE: FULL BURN MUST…") — an upgrade must fit the current
  layout;
- word `[4]` of the new header says whether to rewrite the Recover Area. If 0, it logs
  "Do not upgrade Recover Area / Use old Recover area configuration" and **keeps the old one**;
  a FORCE flag in the burn state (+0x1264) overrides that;
- if the live boot header's word `[0]` or `[4]` reads 0 or 0xFFFFFFFF, it first logs
  "Restore boot header from recover area" and copies the backup header back.

**The payload, decompiled 2026-12-09** (`FUN_807e4fe4` → `Burn FUN_807e7df0`/`FUN_807e81b4` →
`SdMmc FUN_807e57a8`, sections `FUN_807e7368`; offline reader: `fwfile.describe_payload()` and
`fwfile.risks()`):
- **Burn descriptor**, 0x40 bytes of u32 words, or 0xC0 when the u16 at 0x3E is `0x55AA` (stock):
  - word 1 = chunk size (stock 0x20000; must be a multiple of the 512-byte sector);
  - word 2 = media (5 = internal SD/MMC, the eMMC; 0/1 NOR, 2/3/9 NAND, 4 disk, 6 OneNAND,
    8 LBA NAND, 11 SD patch);
  - byte 0x1C = **FORCE** (state +0x1264): rewrites the Recover Area, and also erases section 3's
    filesystem ("Erasing Fs/Res"). It reads that FAT boot sector to size the erase and fills it
    with 0xFF;
  - u16 0x3C starts a hash-check thread (off in stock).

  Stock values: chunk 0x20000, media 5, FORCE 0, hash off.
- Then **128 KB chunks**. Chunk 0 is the image's ROM boot header:
  - words 0/2/3 = MainAddr 0x600, MainSize 0x2000, AltSize 0x3FFA00;
  - word 5 = MainRomAddr; bit 31 = Recover Area enabled;
  - from word 8, register-init pairs the mask ROM runs: `0xB000821C=0x35`, the PLL multiplier
    the bootloader also uses for board 0xA2;
  - +0x218..0x220 = three partition totals;
  - +0x22C = user-area location (must be 0);
  - **+0x234 = upgrade flag**;
  - +0x238 = the section table.
- **Byte 0x234 = 0 is FULL BURN.** It recomputes the whole partition layout from the flash size,
  randomises 0x80 bytes at +0x318 and rewrites the MBR. Never do this. Stock is 1 (**upgrade**):
  it copies the live section table and refuses unless the three partition totals match the
  camera's ("Validate total size"). It then writes up to 7 sections, each logged with
  start sector, burn size and total size.
- **Stock has the Recover Area bit clear.** On that path the burner refuses with
  "UPGRADE: ERROR! RECOVER AREA WAS ENABLED BEFORE. FULL BURN REQUIRES!" if the *camera's*
  header has it set. Since F01s took this update, their boot header almost certainly has **no
  Recover Area enabled**, so there is no recovery copy to fall back to. That's inferred, not
  read from a camera: no raw eMMC image exists, and `sdread` stalls the flash controller.
- **The boot:** the second-stage bootloader (`FUN_81000E94`) reads an ELF (0x34-byte header,
  program headers) from the location the boot header gives, without a checksum and without an
  alternate image. Its panic path is an endless loop.

**Conclusion for flashing:** nothing in the update image rescues a broken main image. The only
unknown left is the on-chip mask ROM (not in the image): whether it has a USB/SD recovery mode.
A custom package must take the stock path, which `fwfile.risks()` checks: eMMC, upgrade,
FORCE 0, Recover Area off, same partition sizes. Even then a bad main image is a brick until the
mask ROM is understood. Treat any flash as unrecoverable.

### The bootloader (second-stage, 36 functions at `0x81000400`)
Read from the boot ELF (`elf_0000940.elf`), entry `0x81000C9C`. This is the stage the on-SoC
mask ROM at `0xBFC00000` loads; the mask ROM itself isn't in the update image. The flow:
1. **Board / boot-mode detect** (`FUN_81000A10`): calls PCB-revision strap callbacks and picks a
   board code (`0xA2`, `0xD8` or `0x10E`) and a mode `0–3` in a global. The mode is what would
   drive a recover-area fallback; the branch isn't a literal "load spare image" yet, so the
   recover path is strap/mode-driven rather than a second descriptor table in this stage.
2. **PLL / clock** (`FUN_810019D8`): per board code, writes the Cgu block (`0xB000820C/18/1C`),
   spins fixed delay loops to let the PLL settle, and sets reset-config bits at `0xBFC09DFC`
   (`& 3`). `0xA2`→mult `0x35`, `0xD8`→`0x47`, `0x10E`→`0x59`.
3. **UART** (`FUN_8100147C`): a 16550 init (DLAB `0x80`, `0x3`=8N1, FIFO `0xC`) at a divisor
   `(clk*0x92)/0x10E` — the debug console at `0xB0010000`.
4. **Load / relocate** (`FUN_81000E94`): copies firmware segments into DRAM from a base+length
   descriptor table (`PTR_DAT_810010A4/A8/AC`), then control transfers to the main image.
5. **Panic** (`FUN_81001B7C`): a bare infinite loop — where a fatal boot error ends up.

So the earliest externally-visible stage is understood end to end. It has no way to recover from
a broken main image (above). Only the very first reset stage lives in on-chip ROM this image
doesn't contain, and whether that has a recovery mode is unknown.

## 5. Storage layout (drives as the firmware names them)
| Drive | Holds | Write? |
|---|---|---|
| `A:` | read-only system: `FIRMWARE.TXT`, `MODELS/MODEL.TXT`, ISP tables (AE/AF/AWB/LUT/gamma .BIN), `media/default.bin` (USB CD image), builtin `lua/` | no |
| `B:` | settings/state: `SETTINGS.TXT`, `STATE.TXT`, `USER.TXT`, `wifi/settings.txt`, serials, lens odometer, `FSCK.LOG` | yes |
| `C:` | per-unit factory calibration: `T1CALIB` (MLA white image), `T2CALIB` (hot pixels, BIPOS), `DEVICES/*.TXT`, `CALIB/HISTORY.TXT` | do not touch |
| `I:` | user: photo folders (`100PHOTO`, …), `CRASH*.LOG`, `lua/` user scripts | yes |

Settings keys (from `B:`): `SETTINGS.TXT` has 23 keys, including `DHCPEnabled`,
`DynamicAPMode`, `Manual{IPAddress,Netmask,DefaultGateway,DNSServer,ESSID,AuthType}`,
`DiscoveryTimeoutS`, `LvFlickerFrequency`, `EnableBipos` and `Log{Errors,Warnings}`.
`USER.TXT` holds `EnableManualControls`, `CreativeModeOn`, `CaptureCount` and the Share-mode
SSID. `STATE.TXT` holds the calibration-done flags. The `Manual*` keys drive station
("sync") mode; see section 2, "Wi-Fi modes".

## 6. Coverage numbers
| | Count | Mapped |
|---|---|---|
| Functions (main ELF) | 9,386 | 857 named (9.1%), 1,943 tied to a source file |
| Monitor commands | 486 | 100% handler + help text |
| Wire protocol classes/subs | 7 classes, ~45 subs | 100% classified (this doc) |
| Lua | 115 lib fns + 26 `rfi.*` bindings | 100% of the registration tables |
| Threads | ~100 creation sites | 95 named |
| Source files seen | 409 | names only |

## 7. New tools (all offline, `re/`)
- `ghidra/decompile.sh <outdir> <addr>+<addr>…`: headless Ghidra decompile to C. Output goes in `re/build/` (never committed). Use `+` between addresses because cmd.exe splits on commas.
- `jumptables.py <func>`: decodes `switch` jump tables and the first call in each case.
- `callargs.py <callee> <reg> …`: resolves the string argument at every call site (how the thread list was built). Reusable for settings keys, log tags and so on.
- `findimm.py <imm>…`: finds `li reg, imm` sites (how the ports were found).
- `strings_near.py <start> <end>`: lists the strings in a range.
- `mmio.py`: peripheral base histogram.
- `xref.py <va>…`: finds code that builds an address with `lui` + `addiu`/`ori` (string and global cross-references).

## 8. What's still missing, ranked by payoff
1. **Wi-Fi file upload: done** (2027-01-01, `camfiles.put_file_native`). It can replace the ≤400-char Lua `put_file`.
2. **Event socket 5677: done** (2027-01-01). `ShutterPressed` arrives first, then `NewPictureAvailable` with the picture id 2.4–3.1 s later (5 of 5), while 5678 stays connected. The second command port, 5679, answers too; whether it allows parallel transfers is untested. Battery and capacity events are never sent, so the app still has to poll for those.
3. **Try station ("sync") mode.** Set `ManualESSID`, `ManualAuthType=WPA2` and `ManualAuthToken`, then `rfiwifimode sync`. Have the button UI or a reboot ready as the way back.
4. **Compressed-RAW decoder: done** (2027-01-01), checked against the full RAW of one picture. Good for quick previews; it is lossy.
5. **Unnamed 91%.** Most of it is ThreadX/NetX/FileX (now open source as Eclipse ThreadX) and the Zoran SDK.
   **2026-12-09:** the ThreadX services are named without needing the sources.
   - The port asserts with `__FILE__` in 8.3 names (`tx_qc.c` = queue create), and each
     service prints its own name in its "TX_SERVICE_CHECK" message.
   - All 22 queue/semaphore/mutex/event-flags services are now named (`re/rtos_names.py` →
     `functions.tsv`, `curated_labels.tsv`), along with FileX `_fx_media_open_ex`, media
     close/abort, and file open/close.
   - `re/rtos_ids.py` finds every function that uses an object's magic ID (`'QUEU'`, `'IP  '`,
     `'PACK'`, `'TCP '`, `'MEDI'`, `'FILE'`, …): 121 functions, mostly NetX and FileX, are in
     `re/rtos_objects.tsv`.
   - NetX has no name strings, so naming those is the part where matching against the Eclipse
     sources would still pay.
6. **Peripheral map → register-level.** Confirm the bases in section 4 with `rl` reads on the camera (read-only), starting with the UART and I²C.
7. **COP kernels** are identified: an audio codec, so low value. Reversing their MIPS code is open. No separate ARC image appears in the package.
8. **Flashing / unbrick.** The update-file checks, the payload format and the burner's paths are known (`extralytro/fwfile.py`: `check`, `describe_payload`, `risks`; section 4). Answer to the boot fallback: there isn't one. The F01 almost certainly has no Recover Area enabled, and the bootloader has no alternate image. Still open: the on-chip mask ROM (a USB/SD recovery mode?), which isn't in the update image. Treat any flash as unrecoverable. Run `scripts/hwcheck.py` (items 1-4) first; it's safe.
9. **Small unknowns:** all solved: the two dir-list fields (attributes, size), QUERY 0x05 (count of monitor commands finished), photo-record 0x2C (`lastLambda`, f32), QUERY 0x01 (firmware-flash progress) and the CTRL 0x05 24-byte DCF key.
