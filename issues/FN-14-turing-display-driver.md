# [FN-14] Turing 3.5" display driver (experimental on macOS)

## Type
Functional · hardware

## Description
Drive the 3.5" USB IPS screens sold as "Turing Smart Screen" / "UsbMonitor" (VID `0x1a86`, PID `0x5722`, serial `USB35INCHIPSV2`, 320×480 panel) over USB serial.

Spike findings on macOS (Apple Silicon): every frame rendered garbled with every code path tried, including the reference library's own example, through a hub and directly, with and without flow control, with chunk sizes from 5 KB to 64 B and with explicit orientation commands. The same screen worked on Windows with the vendor's software. The screen also does not power up over USB-C to USB-C; it needs a USB-A port. This driver therefore ships marked **experimental on macOS**.

Plan revision after the 2026-12-04 spike (see "Spike result"): the garbling comes from the macOS serial driver, not the screen. On macOS the driver talks to the screen over raw USB (libusb), where every pattern renders right; elsewhere it keeps the serial port. The owner approved the revision.

## Requirements
- Protocol based on an existing MIT-licensed implementation, with attribution in the source and the README. **Do not import or copy the GPL-3.0 reference library**; reading its behavior is fine, copying its code is not.
- Commands: HELLO (no reply identifies this sub-revision), SET_ORIENTATION, SET_BRIGHTNESS, DISPLAY_BITMAP with region coordinates; RGB565 little-endian pixels sent in row-sized chunks.
- Rotation from config; partial updates by region.
- On macOS, log a one-time warning that the driver is experimental and point to the virtual display.
- Matched by identity (FN-08), never by port name.

## Acceptance Criteria
- [ ] Command encoding (coordinates, orientation, RGB565) unit-tested against known byte sequences
- [ ] Region updates send only the changed rectangle (test with a fake serial port)
- [ ] Attribution present; no GPL code in the repository
- [ ] Experimental warning on macOS
- [ ] Manual check on Linux or Windows with a real screen recorded in the issue when available
- [ ] `make check` green

## Dependencies
- FN-06
- FN-08

---

## Spike result

Run on 2026-12-04, macOS 27.2 on Apple Silicon, screen on a USB-A port, the owner at the desk judging each frame on screen.

- **Identity:** VID `0x1a86`, PID `0x5722`, manufacturer `Turing`, product `UsbMonitor`, serial `USB35INCHIPSV2`, Full Speed, `bMaxPacketSize0` 64, 500 mA. Composite CDC: interface 0 (communications, `AppleUSBACMControl`), interface 1 (data, `AppleUSBACMData`, bulk OUT endpoint `0x03` with 64-byte packets). No process held the port.
- **HELLO:** no reply (0 bytes).
- **Geometry and colors are right:** RGB, not BGR, little-endian. The golden command bytes in this plan hold. With the USB plug on top in landscape, the native top is the physical left edge and native x grows from the physical bottom to the top.
- **Through the serial port (pyserial on `AppleUSBACMData`):**
  - Commands back to back drop every one but the first. A pause of 200 ms or more after each 16x16 window (512 bytes) renders all of them.
  - `solid-black`, `stripes` and `checker` looked right, but they are periodic and hide the defect.
  - `marks` and `gradient` as whole frames come out scrambled, with the content repeated about five times along native x and rows mixed.
  - Bands of 8 rows (5 KB) with 200 ms pauses are still scrambled.
  - Bands of 1 row (640 bytes) with 150 ms pauses are close: shapes readable, but the same few rows land shifted on every run and two corners go missing. A whole frame takes about 77 s that way.
  - Raw `os.write` on the port in 512-byte pieces (every short write and queue-full retry handled, so every byte left the process in order) is scrambled as before.
- **Through raw USB (pyusb on libusb 1.0.30, bulk OUT on interface 1, no root):** the macOS refused to detach the kernel driver (`Access denied`), but claiming the data interface succeeded and the writes reached the screen.
  - `marks` as one whole frame (header, then 307,200 bytes in 16 KB transfers, no pause) rendered perfectly in about 2 s: arrow, readable F, the four corners.
  - `gradient`, then the four `corners` windows and `odd-region`, all back to back with no pause, rendered right. A bulk write returns only once the device has taken the packets, so the pacing comes from the bus.
- **Conclusion:** the firmware takes the whole stream, as it does on Windows, where a known implementation sends header and frame in one serial write. What breaks it on this Mac is the path through `AppleUSBACMData`. None of the plan's hypotheses 1 to 9 is the cause; the serial driver is. Partial windows render right, so `supports_partial` stays true.
- **Screen defect:** a physical blemish at the corner of the native bottom-left square (physical bottom-right with the plug on top). Layouts should keep information off that corner.
- **Exclusive access comes from the OS:** while the serial port is open, claiming the data interface is refused (`Access denied`); while the interface is claimed, opening the serial port is refused (`Resource busy`). libusb 1.0.30 from Homebrew was found by pyusb with no environment variable, and pyusb's bus and port numbers (bus 1, ports `(1,)`) match pyserial's location `1-1`.
- **Branch:** none of A, B or C as written. The owner chose to revise the plan to raw USB on macOS (branch D below); the plan sections that change say so.

## Manual check

Run on 2026-12-05, macOS 27.2 on Apple Silicon, screen directly on a USB-A port, the owner at the desk. A throwaway daemon from this branch, with a temporary config, data dir and runtime dir and the web port at 4238; the installed service was left alone.

- `python -m agent_desk.displays.turing` listed the screen (`1a86:5722`, `UsbMonitor`, `available`, experimental note) and wrote nothing. `agent-desk devices` showed it `available`, then `selected` once the temporary config selected it.
- `agent-desk run` connected over raw USB ("hello not answered", then "turing display connected") and printed the experimental message once, in pt-BR. The idle frame came out clean in landscape with the plug on top (rotation 0 is that mounting).
- **Found here, fixed here:** the first fake request drew as a staircase: a partial window whose rows came out shifted block by block. The USB transport cut the pixels into chunks of whole rows, so a window of any width other than 320 ended each transfer in a short packet in the middle of the bitmap, and the panel lost its place at each one. The spike never hit it: its partial windows each fit one transfer. Chunks on USB are now whole 64-byte packets (16,384 bytes) with only the last one short, as the spike sent whole frames; the serial transport keeps whole rows. After the fix the request and the countdown strip updates render clean. Tests pin it (`packet_chunks`, a 33 px window over a USB fake).
- With the daemon holding the screen, opening the serial port from another process was refused (`SerialException`, errno 16).
- Unplug and replug while running: "disconnected", then "connected", the request came back whole and clean, the experimental message did not repeat, the virtual display page kept answering and the hook got its answer.
- Stopping the daemon dimmed the screen ("disconnected" after the dim).
- `--series` after a power cycle, direct connection: all 13 patterns matched their descriptions (owner's judgment).
- Graduation criterion: point 1 is met for the direct connection only; through a hub and the 30-minute live run (point 2) are still to do, so the macOS label stays.
- Linux and Windows: no machine at hand; still "not yet verified on hardware".

---

# Implementation Plan

## Prerequisites
- FN-06 is `done` (the host, `Display`, the rule that a key acts only on a request a display accepted a frame for). **FN-08 must be `done` before step 3**: this issue consumes its `Identity`, `Candidate`, `match()`, `DeviceLister`, the `devices` command and the config fields `[devices.display]` and `[display] rotation`. Step 1 (the spike) does not need FN-08 and can run before it lands. Work on a new branch `feat/FN-14-turing-display-driver` from `main`.
- **The screen and the owner** for step 1 and step 8. The screen must be plugged into a USB-A port (hub or C-to-A adapter) with an A-to-C cable: over USB-C to USB-C it does not even power up. Without the screen or without the owner at the desk, step 1 cannot run: stop and say so. A read-only probe during planning found no USB serial port with a vendor id on this Mac (the screen was not plugged in), so nothing is known about the current state of the device.
- **Branch D (raw USB on macOS)**: add `pyusb` (BSD-3-Clause, pure Python, no type hints) to the dependencies at the latest stable version consulted on PyPI at execution time (1.3.1 at revision time). It loads the system libusb 1.0 at run time; on macOS that is `brew install libusb` (LGPL-2.1, loaded dynamically, nothing vendored). Since pyusb ships no types and typeshed has no stubs for it, a `[[tool.mypy.overrides]]` for `usb` and `usb.*` with `ignore_missing_imports = true`, and every pyusb call stays in one module that exposes typed functions.
- `pyserial==3.5`, Pillow and numpy are already dependencies. Add the typeshed stubs `types-pyserial` to the `dev` group at the latest stable version, consulted on PyPI at execution time (mypy strict refuses an untyped `import serial`; the repo already does this for `jsonschema`).
- The protocol source is the MIT project `usb-lcd-dashboard` (its URL is in `DISCOVERY.md`, "Reusable"). Read its `shared.py` at the current upstream commit and record that commit hash in the attribution. **Do not open, import or copy anything from the GPL-3.0 reference library**, and do not paste bytes from it into code, tests or comments. Everything this plan says about the protocol comes from the MIT source and from the hardware spike in `DISCOVERY.md`.

## Reusable Code Found
- `src/agent_desk/core/displays.py`: `Box` (left, top, right, bottom, right and bottom exclusive, like `Image.getbbox()`) and `Display` (`name`, `size` already rotated, `supports_partial`, `push(image, region)`). The driver's display implements it unchanged.
- `src/agent_desk/daemon/host.py`: `attach_display` draws a whole frame at once; `_draw` passes the changed box only when `supports_partial` is true and the size did not change, logs a failed push once per display (`_push_failed`) and forgets that display's frame and presented request; a display counts toward the safety rule only once its `push` returned. `detach_display` clears all of it. Nothing in the host changes.
- `src/agent_desk/displays/virtual/display.py`: the `DisplayHost` Protocol (`attach_display`, `detach_display`) and the pattern of a display that attaches and detaches itself. The Protocol moves to `core/displays.py` (second user, so it is extracted).
- `src/agent_desk/inputs/ch57x/driver.py`: the hand-off from a device thread to the asyncio loop (`_to_loop` with `call_soon_threadsafe` and the suppressed `RuntimeError` on a closing loop), an idempotent `start`/`stop`, fixed-text connect and disconnect logs. `src/agent_desk/inputs/ch57x/__init__.py`: `create_driver()` as the entry-point factory. `src/agent_desk/inputs/ch57x/__main__.py`: the shape of a debug tool for the manual check.
- `src/agent_desk/views/system/frames.py`: `render_setup_test(size, theme, loc, orientation_key)` with the arrow to the top edge, the readable final frame of the spike; `OrientationKey` names (`landscape`, `portrait`, `landscapeFlipped`, `portraitFlipped`) that the rotation values map to.
- `src/agent_desk/views/orientation.py`: `SIZES` (landscape 480x320, portrait 320x480).
- FN-08 (planned, consumed here, names `[assumed]` from its plan, follow the delivered code if they differ): `core/devices.py` with `Identity(vendor_id, product_id, serial, location)`, `Candidate(identity, name, driver, role, status, note)`, `match(selected, present) -> found | missing | ambiguous`, `DeviceLister.candidates(selected)`; `config.py` with the validated `[devices.display]` identity and `[display] rotation` in `0, 90, 180, 270`; the daemon's config store and the place it applies a valid config; the `devices` command that loads the `agent_desk.displays` group and asks each factory's driver for candidates.
- `src/agent_desk/daemon/server.py`: the `drivers=` seam and `_start_inputs` (never fatal, fixed text) to mirror for displays; `src/agent_desk/cli.py::_run` wires real hardware there, never as a `Daemon` default.
- `tests/host_helpers.py` (`FakeDisplay`), `tests/test_input_daemon.py` (`FakeDriver`, a real `Daemon` with fakes and `web_port=0`), `tests/test_ch57x_driver.py` (driver tests with a fake backend).

## Knowledge Registry
- Registry (macOS notes), entry on the Turing screen garbled on macOS: garbling is "repeated and shifted lines"; USB-C to USB-C does not power it; **flow control, chunk size and orientation commands did not change the result, so the spike does not spend a round on them**; running the unmodified example first separates "our code" from "device or OS". This plan's probe is built around the hypotheses that entry has not excluded.
- Registry (verification notes): a test that asserts absence needs a paired test that asserts presence (no attach without a selection, no write in list mode, no warning on Linux).
- Registry (Python runtime notes): validate with `fullmatch`, never `match` with `$` (the location parser); `sys.platform` changes what mypy checks, so the driver takes the platform as an injected string instead of branching on `sys.platform`, and the plan runs mypy with `--platform linux`; Pillow rectangles include `x1` (the pattern drawings).
- Files to touch and their reading: `displays/turing/*` reads the macOS Turing entry; `daemon/server.py` nothing new.

## Architecture Decisions
- **Riskiest first: a diagnostic spike with a human gate before any driver code.** The protocol is small; whether the screen can ever be readable on this Mac is the unknown. Step 1 runs a throwaway probe (scratchpad only) that writes a controlled series of test frames, and the owner says what each looks like. The outcome picks one of the branches in Implementation Order step 1 and is written into this issue under "Spike result". The driver design below holds for every branch; only the link's write strategy and one constant change.
- **Hypotheses for the garbling, in the order the probe tests them** (cheapest and least excluded first; each names its signature on screen and its test):
  1. *Firmware out of sync*: an earlier oversized or aborted transfer left the panel waiting for more pixel bytes, so every later header is read as pixels. Signature: garbage that survives a new run; fixed by a power cycle. Test: unplug and replug, then send the tiny window first. Weakened by the spike (moving between hub and direct re-plugged it), but it costs one minute.
  2. *Bytes lost on long transfers* (the device's receive buffer overruns on the macOS CDC path). Signature: small windows correct, large ones shifted from some row on. Test: the tiny, corner and band windows (16 px, 8, 40 and 120 rows) against the full frame. If small windows are right, the fix is to cut every update into bands of at most N rows, each with its own header.
  3. *Row stride or window mismatch* (the panel reads the window width or the inclusive end differently). Signature: every row shifted by a constant, so vertical stripes turn into slanted ones, which fits "repeated and shifted lines". Test: the stripe pattern (the slant gives the error in pixels per row) and the odd-sized window.
  4. *Header and pixels merged into one USB transfer* by Apple's ACM driver, where the firmware wants the 6-byte header on its own. Test variant: write the header, flush, pause 50 ms, then the pixels.
  5. *Line state at open*: pyserial raising DTR and RTS on open may reset or reconfigure the device. Test variants: open with DTR and RTS low, and with both high, set before `open()`.
  6. *Device talking back*: the device sends bytes nobody reads and stalls. Test: print `in_waiting` after every step; variant that drains the input between windows. Also whether HELLO gets a reply on this Mac at all (the spike saw none).
  7. *Pixel format* (BGR or big-endian RGB565). Signature: geometry right, colors wrong. Free from the corner pattern: red shown blue with green still green means BGR; red shown blue and green shown red means the two bytes are swapped. Alone it cannot explain shifted lines.
  8. *Orientation state*: excluded by the registry as a cause; the corner and mark patterns only record the effective native orientation, which the rotation table needs.
  9. *Line rate*: CDC ACM firmware of this kind usually ignores it. Tried last, with one other standard rate (921600), only if 1 to 7 found nothing.
  10. *The macOS USB serial stack itself*: concluded when the same series renders correctly from Linux (another machine, or a Linux VM on this Mac with USB passthrough) and every macOS variant fails. The fix would be raw USB, which is out of scope here.
- **Only the three opcodes the MIT source uses are ever sent**: HELLO (`0x45`, sent six times), SET_BRIGHTNESS (`0x6E`) and DISPLAY_BITMAP (`0xC5`). `protocol.command()` refuses any other opcode. Cheap firmware does unknown things with unknown commands, and this is also how the code stays clear of the GPL source.
- **SET_ORIENTATION is not sent `[assumed]`**, a deviation from the Requirements. The MIT source has no orientation command, the spike showed that sending one changes nothing, and rotation in software covers the four mountings with a single, testable code path. The acceptance criterion "orientation unit-tested against known byte sequences" is met by golden bytes of rotated frames (Testing Strategy).
- **Command encoding** (from the MIT source): a command is 6 bytes, four 10-bit fields packed big-end first, then the opcode: byte 0 = `x >> 2`; byte 1 = `(x & 3) << 6 | y >> 4`; byte 2 = `(y & 15) << 4 | ex >> 6`; byte 3 = `(ex & 63) << 2 | ey >> 8`; byte 4 = `ey & 0xFF`; byte 5 = opcode. For a bitmap the fields are the window in native panel coordinates with **inclusive** ends (a whole frame is `0, 0, 319, 479`). Brightness puts `255 - round_down(level * 255)` in the `x` field and zeros elsewhere (lower value is brighter, as the MIT source does). HELLO is six `0x45` bytes; the driver then reads up to 6 bytes for 0.5 s and **does not interpret the reply** `[assumed]`: the identity already names the model, and whether this unit answers on another OS is something the spike may learn. The driver logs a fixed text, "hello answered" or "hello not answered".
- **Pixels**: RGB565, little-endian, by truncation (`r >> 3`, `g >> 2`, `b >> 3`), row-major inside the window, converted with numpy. **Chunks are whole rows**: as many rows as fit in the transport's chunk size, at least one row.
- **Transport by platform (branch D, from the spike).** `link.py` writes through a `Transport` Protocol (`write(data)`, `read(size, timeout)`, `close()`); two implementations live in `transports.py`, the only module that imports pyusb or opens a pyserial `Serial`:
  - `UsbTransport`, the default on `darwin`: finds the pyusb device whose vendor, product, serial and bus/port path match the identity (the location packs from `bus` and `port_numbers` exactly like the pyserial string), claims the CDC data interface (class 10) **without detaching the kernel driver** (the spike: detach is refused without root, claim works while nobody has the serial port open), and writes to its bulk OUT endpoint in chunks of 16,384 bytes rounded down to whole rows, a 2 s timeout each. A bulk write returns once the device has taken the packets, so no pause is needed between transfers. `close()` releases the interface and the device resources.
  - `SerialTransport`, the default on every other platform: the plan's pyserial strategy (115200, `rtscts=True`, `exclusive=True`, chunks of 2,560 bytes in whole rows with a `flush()` after each). Unverified on hardware here; the README says so until the manual check on Linux is recorded.
  - The platform string is injected (registry note on `sys.platform` and mypy). libusb missing on macOS (pyusb finds no backend) is not a crash: the driver logs once "turing display needs libusb" and prints the localized `turing.libusbMissing` on stderr once, and keeps polling so installing libusb and replugging is enough. It does **not** fall back to the serial port on macOS: the spike showed that path garbles frames, and a garbled frame still counts as accepted by the host.
- **Rotation in software.** The panel's native frame is 320x480 portrait. `rotation` from the config maps to the frame the engine renders and to the setup labels: `0` landscape 480x320 (the default, same as the virtual display), `90` portrait 320x480, `180` landscape flipped, `270` portrait flipped `[assumed]` (FN-08 does not fix a default or a meaning). The frame is turned clockwise by `(90 - rotation) % 360` degrees to reach native (0 means the MIT source's landscape mounting, a quarter turn clockwise). The changed box maps with the same turn, for a frame of width W and height H: 90 gives `(H - b, l, H - t, r)`, 180 gives `(W - r, H - b, W - l, H - t)`, 270 gives `(t, W - r, b, W - l)`. These formulas were checked against Pillow's transpose for 200 random boxes per rotation during planning. FN-10 cycles the four values with the setup test frame, so a mapping that is mirrored from what the owner expects is still reachable; step 8 confirms the arrow on a working screen.
- **Partial updates are on** (`supports_partial = True`): the bitmap command takes any window, and the 2026-12-04 spike saw partial windows render right over raw USB, back to back with no pause, on top of a whole frame that took about 2 s. If step 8 shows windows other than the full frame render wrong where the full frame renders right, set `supports_partial = False` (one constant) and record why.
- **`push` never blocks the event loop.** The host calls `push` on the loop, and a full frame takes about 2 s. `push` turns the frame to native, merges it into a single pending slot (the newest native image, and the union of the pending native box with the new one; `None` means whole frame) and wakes the writer thread. While one transfer is on the wire, later pushes coalesce into the next one. This is correct because the host's region is always the difference from the frame the display last accepted: outside the union, the newest frame equals what is already on screen.
- **Pacing**: one transfer at a time, at least 50 ms between the end of one and the start of the next (`MIN_GAP`, cheap insurance: the raw USB path needed none), a 2 s timeout per chunk; a timeout is a lost link. No other throttle: the host already draws only on change and at most once a second on ticks.
- **What "accepted" means for this display** `[assumed]`: `push` returned, so the frame is queued on a live link, the same meaning the virtual display has (queued for the tab). The frame reaches the glass within one transfer (about 0.2 s for a strip, up to about 2.4 s for a whole frame). The host contract has no acknowledgement and this issue does not add one; the window is stated in the README and in the final report. When a write fails, the display is detached at once, which clears what the host thinks it shows.
- **A display only joins by selection** `[assumed]`: the driver attaches a screen only when `[devices.display]` selects it and `match()` returns `found`. A screen that is merely present is listed by `devices` as `available` and never drawn on. A display decides which requests a key can answer (the host rule), so it must be a deliberate choice, the same way FN-08 never lets a second pad take a role. On macOS this is also the guard against a garbled screen counting as "seen": FN-10's "is this the screen?" test frame is where a user who cannot read it says no.
- **Identity and candidates** through `pyserial`'s `list_ports.comports()`, read-only, never opening a port: a port is a candidate when `vid == 0x1A86` and `pid == 0x5722`. `Identity(vendor_id, product_id, serial_number, location)`, where `location` is pyserial's location string converted to FN-08's integer by a pure, `fullmatch`-validated parser: `<bus>-<port>(.<port>)*` with an optional `:<config>.<interface>` suffix (the Linux form), bus 0 to 255, ports 1 to 15, at most five levels, packed like the macOS `LocationID` (`bus << 24`, then one nibble per level from bit 20 down; `20-2.1` is `0x14210000`, which is what pyserial derives the string from on macOS). Anything else (the Windows form, a port number over 15) is `None`. Status: serial `USB35INCHIPSV2` is `available` (or `selected` when it matches the selection), with the note `devices.note.experimentalMac` on macOS; another serial on the same chip ids is `unsupported` with `devices.note.otherModel`; ports without a vendor id (Bluetooth, debug consoles) are skipped. The candidate name is pyserial's `product`, sanitized by FN-08's printer. Every unit of this model reports the same serial, so two screens are told apart only by location, which FN-08 stores only when the identity is ambiguous.
- **The port path (serial) and the USB device (raw USB) are used only to open the link** and are resolved from the identity each time: never stored in the config, compared, logged or printed. The serial transport opens with `exclusive=True` (pyserial's lock on POSIX), 115200 baud and `rtscts=True` as in the MIT source; the USB transport's claim is exclusive by itself (the spike). The open sequence is: open, wait 0.1 s, reset both buffers (serial only), HELLO, read up to 6 bytes for 0.5 s (the bulk IN endpoint on USB), brightness at 0.88 `[assumed]` (the MIT source's level; no config key, since FN-08's schema has none and it is not needed for v1).
- **Hot-plug by polling, inside the driver**: every 2 s the writer thread lists the ports and runs `match()` against the selection. Found and no link: open and signal "link up". Link up and the identity gone, or now ambiguous (a second identical screen with no stored location): close and signal "link lost". A write error is a lost link too. Signals cross to the loop through `call_soon_threadsafe`; **only the loop thread touches the host**: "link up" creates a new `TuringDisplay` with the current rotation and calls `host.attach_display` (which pushes a whole frame), "link lost" calls `host.detach_display` and marks that display dead, so a later `push` on it raises. The pending slot is cleared on every link change so nothing stale reaches a new link. The virtual display never depends on any of this.
- **Live config**: `select(identity | None)` and `set_rotation(rotation)` run on the loop. A new selection that no longer matches the open link closes it; a rotation change on an attached screen detaches the current display and attaches a new one at the new size (a whole frame). FN-08 stores both fields and leaves applying them to this issue, so the daemon calls both at start and after every valid reload.
- **Degrading**: a driver that cannot open, write or list keeps running and keeps polling; `start` never raises for a missing or broken screen; the daemon wraps `start` like `_start_inputs` anyway. Logs are fixed text only ("turing display connected", "turing display disconnected", "turing display write failed: <exception class>", "turing display ambiguous: two identical screens and no location in the config", "hello answered" / "hello not answered"): no serial, location, path or reply bytes.
- **Experimental on macOS**: `EXPERIMENTAL_ON = frozenset({"darwin"})` in `driver.py`, checked against an injected platform string. On the first "link up" in a driver's life on such a platform, one warning log ("turing display is experimental on macOS: it talks to the screen over raw USB; the virtual display is the supported screen") and the localized message `turing.experimentalMac` on stderr, the same channel the pad's permission message uses. Never repeated in the same run. The label stays until the graduation criterion below is recorded, now likely in step 8, and comes off in its own change.
- **Stop dims the screen**: `stop()` detaches the display first (the host stops pushing), then the writer thread sends brightness 0 as its last command (best effort, within the write timeout) and closes the port, so an approval frame is not left on the glass looking live after the daemon exits. `stop()` joins the thread for at most 3 s and is safe to call twice.
- **Graduation criterion for macOS** (what removes the label, in its own later change of `EXPERIMENTAL_ON` and the README): on an Apple Silicon Mac, with the shipped driver and no local patch, (1) after a power cycle the whole `--series` of the debug tool matches each pattern's description, direct and through a hub, as judged by the owner; (2) a live `agent-desk run` of at least 30 minutes with requests arriving, strip updates, a view switch and one unplug and replug shows no garbled frame; (3) both are recorded in this issue with the macOS version and the Mac model. On Linux and Windows the driver carries no label, and the README hardware table says "not yet verified on hardware by this project" until the manual check criterion is recorded.
- **A debug tool ships** (`python -m agent_desk.displays.turing`), because the graduation check and a Linux user's diagnosis both need the pattern series: with no arguments it lists candidates and never opens a port; `--pattern <name>` and `--series` write, only on that explicit flag. Its output is English literal text, like the pad's debug tool `[assumed]`; it is developer tooling, not the product UI.
- **Contract in `core/displays.py`** (shared, hence the checkpoint): FN-10's plan defines `Rotation = Literal[0, 90, 180, 270]`, `OpenedDisplay(Display, Protocol)` with `close()` and `DisplayProbe(DeviceLister, Protocol)` with `open(identity, rotation) -> OpenedDisplay`, which setup uses to show a test frame on a candidate that is not selected yet. **FN-10 lands first** (this issue depends on it): this issue imports those three and adds `DisplayHost` (moved from the virtual display) and `DisplayDriver(DisplayProbe, Protocol)`: `name`, `start(host: DisplayHost)`, `stop()`, `select(identity: Identity | None)`, `set_rotation(rotation: Rotation)`, plus FN-08's `candidates(selected)` and FN-10's `open(identity, rotation)`. If this issue lands first by mistake, it creates the three FN-10 names exactly as FN-10 writes them and FN-10 imports them. The Turing driver's `open` returns a standalone display that is not attached to the host and never takes part in the approval safety rule.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/displays/turing/__init__.py` | `create_driver()` (the entry point), exports; module docstring with the attribution |
| `src/agent_desk/displays/turing/protocol.py` | Pure: opcodes, `NATIVE_SIZE`, `command()`, `hello()`, `brightness()`, `bitmap_header(box)`, `rgb565(image)`, `row_chunks()`; the MIT notice in the header |
| `src/agent_desk/displays/turing/geometry.py` | Pure: `frame_size(rotation)`, `orientation_key(rotation)`, `to_native(image, rotation)`, `native_box(box, frame_size, rotation)` |
| `src/agent_desk/displays/turing/ports.py` | Read-only listing: `Present(identity, name, device)`, `list_present(comports)`, `location_from_pyserial(text)`, `candidates(selected, present, platform)` |
| `src/agent_desk/displays/turing/link.py` | `Transport` Protocol, `TuringLink(transport)` (open sequence, `send(native_image, native_box)`, `dim()`, `close()`), `LinkError` |
| `src/agent_desk/displays/turing/transports.py` | The only OS-facing module: `UsbTransport` (pyusb, claim without detach, bulk OUT), `SerialTransport` (the only pyserial `Serial` call), `open_transport(identity, device, platform)`, `libusb_available()`; every library error becomes `LinkError` with a fixed message |
| `src/agent_desk/displays/turing/display.py` | `TuringDisplay`: the `Display`; `push` converts, merges into the driver's pending slot, raises `DisplayGone` once dead |
| `src/agent_desk/displays/turing/driver.py` | `TuringDriver`: lifecycle, writer thread with a `step()` that tests drive, polling, selection, rotation, loop hand-off, experimental warning, `EXPERIMENTAL_ON` |
| `src/agent_desk/displays/turing/patterns.py` | Pure: the diagnostic patterns at native size with their expected descriptions |
| `src/agent_desk/displays/turing/__main__.py` | The debug tool: list, `--pattern`, `--series` |
| `tests/turing_helpers.py` | `FakeTransport`, `fake_port_info()`, `FakeDisplayHost`, `decode_stream()` (splits written bytes into commands and pixel payloads) |
| `tests/test_turing_transports.py` | `UsbTransport` and `SerialTransport` against fake pyusb and pyserial objects: device chosen by identity, interface claimed, never detached, chunk sizes, errors mapped, release on close |
| `tests/test_turing_protocol.py` | Golden bytes, ranges, opcode allowlist, chunks |
| `tests/test_turing_geometry.py` | Sizes, golden bytes of rotated frames, box mapping property |
| `tests/test_turing_ports.py` | Candidates, statuses, notes, the location parser, hostile strings |
| `tests/test_turing_driver.py` | Driver and display with fakes: attach, partial, coalescing, pacing, failure, hot-plug, selection, rotation, stop, warning, logs |
| `tests/test_turing_daemon.py` | A real `Daemon` with the driver on fakes: the safety rule end to end |
| `tests/test_turing_license.py` | Attribution present, no GPL import, only the allowed opcodes |

### protocol.py
- Pure, no I/O. Start the file with a comment block: "Protocol encoding adapted from usb-lcd-dashboard (MIT)", the upstream URL, the commit read, the copyright line exactly as in its `LICENSE`, and the MIT permission notice. Write the code in this repo's style (typed, named constants), not a transcription. `command(x, y, ex, ey, opcode)` raises `ValueError` on a field outside 0 to 1023 or an opcode outside `OPCODES`. `bitmap_header(box)` takes an exclusive native box, refuses an empty box or one outside 320x480, and sends `right - 1`, `bottom - 1`. `brightness(level)` takes 0.0 to 1.0. Sibling to copy for shape: `src/agent_desk/inputs/ch57x/usages.py` (pure table and functions, frozen constants).

### geometry.py
- Pure Pillow transposes (`Image.Transpose.ROTATE_270` is a quarter turn clockwise). Sibling: `src/agent_desk/views/orientation.py`.

### ports.py
- `list_present(comports: Callable[[], Sequence[PortInfoLike]] = list_ports.comports)`: a Protocol `PortInfoLike` with `device`, `vid`, `pid`, `serial_number`, `location`, `product`, so tests pass plain objects. Never opens anything. Sibling: FN-08's `core/devices.py` for the frozen dataclasses.

### link.py
- `TuringLink(transport, *, sleep, min_gap)`. `send` writes the header, then the payload in the transport's whole-row chunks. No pyusb or pyserial import here.

### transports.py
- `UsbTransport.open(identity, *, find=usb.core.find, chunk_bytes=16384, timeout_ms=2000)`: `find(find_all=True, idVendor=..., idProduct=...)`, keep the device whose serial string and packed bus/port location match the identity (location compared only when the identity carries one), claim the data interface found by class 10, pick its bulk OUT and IN endpoints. Never calls `detach_kernel_driver`. A claim refused because the serial port is open elsewhere is a `LinkError` ("turing display busy"), retried by the next poll. `SerialTransport.open(device)`: the plan's pyserial settings. Both take their library entry points as parameters so tests pass fakes. Sibling: `src/agent_desk/inputs/ch57x/iokit.py` for keeping the one OS-facing import in one file.

### display.py and driver.py
- Sibling: `src/agent_desk/displays/virtual/display.py` for the display class and `src/agent_desk/inputs/ch57x/driver.py` for the thread to loop hand-off and the idempotent lifecycle. `TuringDriver(*, comports, open_port, platform, loc, sleep, monotonic, threaded=True)`; with `threaded=False` the tests call `step()` themselves and pass a direct `call_soon`, so no test sleeps or races. The pending slot and its `threading.Condition` live in the driver, not the display, so a rotation change or a new link replaces the display without losing the lock.

### patterns.py
- Each pattern is `(name, native image, native box or None, expected text)`, colors from a new `CALIBRATION` token set in `theme.py` (pure red, green, blue, white, black: diagnostic colors, not UI colors, and `theme.py` is the only module allowed color literals). Patterns, in order: `tiny` (16x16 red at native top-left, a 512-byte window), `corners` (16x16 red top-left, green top-right, blue bottom-left, white bottom-right, four windows), `band-8`, `band-40`, `band-120` (full-width solid windows of those heights at distinct rows), `solid-black`, `solid-white` (whole frames), `stripes` (8 px vertical black and white stripes, a 1 px red column at x 0 and green at x 319), `checker` (1 px checkerboard: a one-byte shift turns it into colored noise, a one-pixel shift inverts it), `gradient` (red ramp in 32 steps left to right, green ramp in 64 steps top to bottom), `marks` (an arrow to the native top, an asymmetric F built from rectangles so a mirror shows, the corner colors), `odd-region` (a 33x17 white window at (7, 9) on black), `setup-test` (the PP-03 setup test frame at rotation 0 through the real conversion). Sibling: `src/agent_desk/views/system/mock.py` (a table of named frames).

### __main__.py
- Sibling: `src/agent_desk/inputs/ch57x/__main__.py`. List mode prints identity, serial, name and status for each candidate and exits 0. `--pattern NAME` and `--series` need exactly one available screen (or exit 1 with a fixed line), print the HELLO reply length, send, and print the expected description; `--series` waits for Enter between patterns. `--rotation` only for `setup-test`.

### Test helpers
- `FakeTransport`: records every `write` (bytes) and its size, counts `close`; a scripted HELLO reply; `fail_after(n)` raises `LinkError` after n bytes. `decode_stream(data)` reads 6-byte headers and, for a bitmap, the `w * h * 2` payload that follows, returning `(opcode, box, payload)` tuples; it is what lets a test say "only this rectangle was sent". Sibling: `tests/host_helpers.py`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/displays.py` | Add `DisplayHost` (moved) and `DisplayDriver(DisplayProbe)`; `Rotation`, `OpenedDisplay` and `DisplayProbe` already exist from FN-10 (create them as FN-10 writes them if absent) |
| `src/agent_desk/displays/virtual/display.py` | Import `DisplayHost` from `core/displays.py` instead of defining it |
| `src/agent_desk/theme.py` | `Calibration` dataclass and the `CALIBRATION` tokens |
| `src/agent_desk/daemon/server.py` | `displays: Sequence[DisplayDriver] = ()`, `_start_displays` after `_start_inputs` (select and rotation from the config, then `start`, never fatal), the same two calls where FN-08 applies a valid reload, stop display drivers right after the input drivers |
| `src/agent_desk/cli.py` | `_run` builds the Turing driver next to the pad driver and passes `displays=` |
| `pyproject.toml` | `[project.entry-points."agent_desk.displays"]` `turing = "agent_desk.displays.turing:create_driver"`; `pyusb` in the dependencies; `types-pyserial` in `dev`; the mypy override for `usb` and `usb.*` |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | `turing.experimentalMac`, `turing.libusbMissing`, `devices.note.experimentalMac`, `devices.note.otherModel` |
| `README.md` | "Display: the Turing 3.5\" screen" section (USB-A, `brew install libusb` on macOS and why the serial port is not used there, selection, rotation values, the experimental status and its criterion, the debug tool, the transit window of a frame), a hardware status table, and "Credits" naming the MIT project and saying the GPL library was not used |
| `issues/FN-14-turing-display-driver.md` | "Spike result" after step 1, "Manual check" after step 8, delivery notes |
| `issues/_index.md` | FN-14 to `done` at delivery |

Catalog texts:
- `turing.experimentalMac`: en "The Turing screen driver is experimental on macOS. The virtual display is the supported screen: run `agent-desk open`." / pt-BR "O driver da tela Turing é experimental no macOS. A tela virtual é a tela suportada: rode `agent-desk open`." / es "El controlador de la pantalla Turing es experimental en macOS. La pantalla virtual es la pantalla compatible: ejecuta `agent-desk open`."
- `turing.libusbMissing`: en "The Turing screen needs libusb on macOS: run `brew install libusb`, then replug the screen." / pt-BR "A tela Turing precisa do libusb no macOS: rode `brew install libusb` e reconecte a tela." / es "La pantalla Turing necesita libusb en macOS: ejecuta `brew install libusb` y vuelve a conectar la pantalla."
- `devices.note.experimentalMac`: "experimental on macOS" / "experimental no macOS" / "experimental en macOS".
- `devices.note.otherModel`: "another screen model on the same USB chip, not supported" / "outro modelo de tela no mesmo chip USB, não suportado" / "otro modelo de pantalla con el mismo chip USB, no compatible".

Do not touch the host, the views, `ViewState`, the virtual display's server or page, or FN-08's matching rule.

## Data Requirements
- None new. The driver reads FN-08's `[devices.display]` and `[display] rotation`; no new config key, file or environment variable.

## Testing Strategy
Everything runs with the fake transport and fake port listing, on any OS. Nothing in the test suite opens a real serial port or a real USB device: `open_transport`, pyusb's `find` and `comports` are always injected, and `create_driver()` is only called by the CLI and the license test (which does not start it).
- `test_turing_protocol.py`, golden bytes computed from the MIT encoding during planning:
  - HELLO `45 45 45 45 45 45`; whole-frame header (native box `(0, 0, 320, 480)`) `00 00 04 fd df c5`; a full-width 40-row strip at native y 200 (`(0, 200, 320, 240)`) `00 0c 84 fc ef c5`; the odd window `(7, 9, 40, 26)` `01 c0 90 9c 19 c5`; brightness 1.0 `00 00 00 00 00 6e`, 0.88 `07 c0 00 00 00 6e`, 0.0 `3f c0 00 00 00 6e`.
  - RGB565 little-endian: red `00 f8`, green `e0 07`, blue `1f 00`, white `ff ff`, (8, 4, 8) `21 08`, (7, 3, 7) `00 00` (truncation, not rounding); a 2x2 image comes out row-major.
  - Refusals: a negative field, a field over 1023, an empty box, a box past 320x480, an opcode outside the three (`ValueError`, paired with the three that pass).
  - Chunks are whole rows, at most the chunk size (2,560 and 16,384) unless one row is larger (then one row), and join back to the payload.
  - Round trip: `decode_stream` of `bitmap_header(box)` returns the box for 200 seeded random boxes.
- `test_turing_geometry.py`: `frame_size` and `orientation_key` for the four rotations; `to_native` always 320x480; golden bytes of a 2x1 frame with red at (0, 0) and blue at (1, 0): rotation 0 gives native 1x2 `00 f8 1f 00`, 90 gives 2x1 `00 f8 1f 00`, 180 gives 1x2 `1f 00 00 f8`, 270 gives 2x1 `1f 00 00 f8`; where the frame's top-left pixel lands (rotation 0 at native (319, 0), 90 at (0, 0), 180 at (0, 479), 270 at (319, 479)); the property that cropping the native image at `native_box(box)` equals turning the cropped frame, for 200 seeded boxes per rotation.
- `test_turing_ports.py`: the model's serial is `available`, `selected` when it matches the selection (FN-08's `match()`), with the macOS note only when the platform is `darwin` (paired with `linux`); another serial on the same ids is `unsupported` with `devices.note.otherModel`; other ids and ports without a vendor id are skipped; no `Candidate` field holds the device path. Location parser: `20-2.1` to `0x14210000`, `1-1.2:1.0` to `0x01120000`, and `None` for `""`, `20-`, `20-16`, `x-1`, `256-1`, `20-1.2\n`, six levels, and `Port_#0001.Hub_#0002`. Hostile serial and product (control characters, bidi marks, 10,000 characters) never break the listing and never reach a log line.
- `test_turing_driver.py` (`threaded=False`, direct `call_soon`, a fake clock):
  - No selection: nothing opened, nothing attached; paired: with a selection and the screen present, the port opens with the sequence (buffers reset, HELLO, brightness) and the display attaches; its first push is one whole-frame bitmap of 307,200 payload bytes.
  - **Acceptance 2**: after a first frame, a frame that differs only inside a 10x10 box at rotation 0 produces exactly one bitmap whose box is `native_box` of that box and whose payload is 200 bytes; nothing else is written.
  - Coalescing: three pushes with no `step()` in between become one transfer with the union box and the newest pixels.
  - Pacing: consecutive transfers are at least `MIN_GAP` apart on the fake clock; every chunk is whole rows.
  - Transport choice: `darwin` opens the USB transport, `linux` the serial one (paired); on `darwin` with no libusb backend, nothing is opened, the serial port is never tried, and exactly one log and one stderr message come out over two polls.
  - Failure: `fail_after` mid-frame closes the port, detaches the display, and the next `push` on it raises `DisplayGone`; the pending slot is empty after the link changes.
  - Hot-plug: the identity disappears from the listing while idle: detached within one poll; it reappears (another location, same identity): a new display attaches with a whole frame. A second identical screen without a stored location: detached and one ambiguity log; with a stored location the right one stays.
  - `select(other)` closes the link; `set_rotation(90)` replaces the display with a 320x480 one and pushes a whole frame.
  - `stop()`: brightness 0 is the last thing written, the port is closed, a second `stop()` is a no-op, and a push after `stop()` writes nothing (paired with the push before it that did).
  - Experimental warning: on `darwin`, two link-ups give exactly one warning log and one stderr message (checked in the three locales); on `linux`, none.
  - Logs: after a run with hostile strings, the captured log text contains no serial, location, device path or reply byte.
  - One threaded smoke test with the real thread and fakes: attach happens within 2 s and `stop()` joins.
- `test_turing_daemon.py`: a real `Daemon` (`web_port=0`, `drivers=(FakeDriver(),)`, `displays=(TuringDriver(fakes),)`), a pending request, a selection in a test config: key1 decides nothing before the Turing display accepted a frame, decides `allow` after (paired); after the fake port fails, key1 decides nothing again; the hook round trip works with a driver whose listing raises.
- `test_turing_transports.py` (fake pyusb devices and a fake `Serial`): the USB transport picks the device whose serial and location match among two with the same ids, claims the class-10 interface, never calls `detach_kernel_driver` (paired with the claim that it does call), writes whole-row chunks of at most 16,384 bytes to the OUT endpoint, maps a pyusb error and a busy claim to `LinkError` with fixed text, and releases on close; the serial transport opens with the plan's settings and flushes after each chunk.
- `test_turing_license.py`: `protocol.py` and `README.md` carry the MIT project's URL and "MIT"; no file under `src` imports the reference library's packages (a grep for its module names); `pyproject.toml` lists no such dependency; `OPCODES` is exactly the three values.
- Mutation pass (throwaway runner in the scratchpad, as in FN-02 and FN-07): drop each shift and mask in `command`, swap the pixel byte order, round instead of truncate, use exclusive ends in the header, break each rotation's box formula, drop the union in the coalescing, drop the dead-display raise, drop the presence check, allow an attach without a selection, drop the once flag of the warning, use `match` instead of `fullmatch` in the location parser, drop the opcode allowlist, drop the dim on stop, call `detach_kernel_driver`, skip the serial check when picking the USB device, fall back to serial on macOS without libusb. Each must break a test.

## Implementation Order
1. **Spike on the real screen, with a human gate (riskiest first; nothing in the repo yet).**
   - 1a. Read-only identification: with the screen on a USB-A port, list `list_ports.comports()` (vid, pid, serial, location, product, manufacturer) and read `ioreg -p IOUSB -l -w0` for the device (driver bound, speed, max packet size); check with `lsof` that no process holds the port. Record the fields, not paths. If the screen is not listed, stop: cable or port, as the registry says.
   - 1b. Write `FN-14/probe.py` in the scratchpad: pyserial, Pillow and numpy only, the encoding written from this plan's Architecture Decisions, the patterns listed under `patterns.py`, a reference PNG saved for each, and flags for the variants of hypotheses 4, 5, 6, 7 and 9 (`--header-gap-ms`, `--dtr`, `--rts`, `--drain`, `--swap-bytes`, `--bgr`, `--baud`) plus `--band-rows N` for hypothesis 2. It prints `in_waiting` and the elapsed time after every step. It sends only the three allowed opcodes.
   - 1c. **Human gate.** Power-cycle the screen. Run the patterns in the listed order with the default strategy, one at a time. After each, ask the owner with `AskUserQuestion` what the screen shows, options: "Matches the reference", "Right place and shape, wrong colors", "Shifted, repeated or slanted lines", "Noise or nothing recognizable", "Nothing changed" (plus their own words), and say which corner was native top-left. Then run only the variants the answers point to (the hypothesis list says which). Do not repeat flow control, chunk size or orientation rounds. Time box: 90 minutes `[assumed]`. If a Linux machine or a Linux VM with USB passthrough is at hand, run the same series there once; it is the single most telling comparison (hypothesis 10) and doubles as the manual check criterion.
   - 1d. Write "Spike result" in this issue (identity fields, HELLO reply or not, each pattern's answer, the variants tried, the conclusion), then take the branch:
     - **A, a variant renders every pattern correctly on macOS**: it becomes the link's default strategy, the hypothesis it confirms is written down, and the driver still ships experimental until the graduation criterion is met in step 8.
     - **B, small windows render and large ones do not**: the largest band height that rendered becomes `max_band_rows` in `link.py`, every update is cut into bands of that height each with its own header, and the probe confirms a whole frame sent as bands renders before going on.
     - **C, nothing renders correctly, not even `tiny`**: ship with the MIT strategy, experimental on macOS, with the garbling described precisely. The raw-USB question in the SPECS stays open as a follow-up for the owner, not part of this issue.
     - In every branch, if windows render wrong where whole frames render right, set `supports_partial = False`.
2. **Contract**: `DisplayHost` and `DisplayDriver(DisplayProbe)` in `core/displays.py` (`Rotation`, `OpenedDisplay`, `DisplayProbe` come from FN-10); the virtual display imports `DisplayHost`. Run `check` once. **Checkpoint: stop and show the owner the contract and the decisions "a display only joins by selection" and "accepted means queued on a live link" before continuing.**
3. `protocol.py`, `geometry.py` and their tests until green (golden bytes first); commit.
4. `ports.py`, the catalog keys, `tests/test_turing_ports.py`; commit.
5. `link.py`, `transports.py`, `display.py`, `driver.py`, `tests/turing_helpers.py`, `tests/test_turing_transports.py`, `tests/test_turing_driver.py` (the step-driven tests first, the threaded smoke test last), `pyusb` and the mypy override; commit.
6. `CALIBRATION` in `theme.py`, `patterns.py`, `__main__.py` (it replaces the probe for anything repeatable), `tests/test_turing_license.py`; commit.
7. Daemon and CLI wiring, entry point, `types-pyserial`, `tests/test_turing_daemon.py`, README; commit.
8. **Manual check on the real screen.** On macOS (raw USB): `python -m agent_desk.displays.turing` lists it and writes nothing; `agent-desk devices` shows it as `available` with the macOS note, then `selected` after the config selects it; `agent-desk run` prints the experimental message once; unplug and replug while it runs (the log says disconnected and connected, the virtual display keeps working, the hook round trip still answers); stop the daemon and the screen goes dark; with the daemon holding the screen, opening the serial port from another process is refused; run `--series` and record what it shows against the graduation criterion. On Linux or Windows when available: `--series`, then a live session with the four rotations checked through the setup test frame's arrow. Record everything under "Manual check".
9. Mutation pass, `check` once, `uv run mypy --strict --platform linux src tests`, delivery notes.

## Security Considerations
- The screen takes part in the approval safety rule: a frame it accepted lets a key answer that request. So it joins only by an explicit selection, it is detached the moment a write fails or the identity is gone or ambiguous, and the window between "accepted" and "on the glass" (one transfer) is documented. A garbled screen on macOS counts as accepted once selected, which is why the selection goes through FN-10's readable test frame and why the experimental warning prints once in every run.
- Only the three opcodes from the MIT source can be sent; `command()` refuses the rest, and a test pins the set.
- The link is exclusive, so no other process can interleave bytes with a frame: pyserial's lock on the serial path, and on macOS the claimed USB interface, which makes the OS refuse the serial port to everyone else (measured in the spike).
- On macOS the driver never falls back to the serial port, because that path garbles frames and a garbled frame still counts as accepted.
- `stop()` dims the screen so a stale approval frame never looks live after the daemon exits.
- Device strings (serial, product) are untrusted: sanitized when printed by `devices`, never in a log line. The port path never leaves the open call.
- License: no GPL code, import or bytes; attribution of the MIT source in `protocol.py` and the README, checked by a test. Reading the GPL library is allowed by the issue but not needed for any step of this plan.
- No network, no secret, no new listener.

## Pattern to Copy
- `src/agent_desk/inputs/ch57x/driver.py` (thread to loop hand-off, lifecycle), `src/agent_desk/displays/virtual/display.py` (a display that attaches itself), `src/agent_desk/inputs/ch57x/__main__.py` (debug tool), `tests/test_ch57x_driver.py` and `tests/test_input_daemon.py` (fakes and a real `Daemon`).

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 70 new tests.
- Command: `uv run pytest tests/test_turing_protocol.py tests/test_turing_geometry.py tests/test_turing_ports.py tests/test_turing_driver.py tests/test_turing_daemon.py tests/test_turing_license.py -q` passes.
- Command: `grep -rn "turing_smart_screen\|from library" src` prints nothing (only `src`: the license test itself names those modules).
- Command: `uv build` then `unzip -l dist/*.whl | grep displays/turing` lists the package, and `unzip -p dist/*.whl '*entry_points.txt'` shows `turing = agent_desk.displays.turing:create_driver`.
- Command: with no screen plugged in, `uv run python -m agent_desk.displays.turing` exits 0 and lists nothing; `AGENT_DESK_CONFIG=/nonexistent uv run agent-desk devices` exits 0.
- Manual check: step 8, on the real screen, recorded in this issue; the Linux or Windows part when available (acceptance criterion 5).

## Out of Scope
- Detaching Apple's driver (needs root), raw USB on Linux or Windows (the serial port stays there), a capture of the vendor's Windows software, and any kernel or driver work on macOS.
- SET_ORIENTATION, touch, any other Turing revision or size (5", rev B, rev C), a brightness setting in the config, a driver for Windows location strings.
- FN-10's test-frame flow itself; this issue only implements the `open(identity, rotation)` it calls, and `select()` and `set_rotation()` for the daemon.
- An acknowledgement from a display to the host when a frame reaches the glass (a host contract change, its own issue if the owner wants it).
- Changing the host, the views, FN-08's matching rule or config schema.
- Removing the experimental label (a later change, gated by the criterion above).

## Checkpoint
- `Checkpoint: sim` after step 2: the display driver contract and the two safety decisions are shared by FN-10 and any future display. The human gate in step 1 comes before it and is about the hardware, not the contract.

## Delivery notes

- **Deviations from the plan:**
  - On raw USB the pixel chunks are whole 64-byte packets (16,384 bytes, only the last one short), not whole rows. Found in the manual check (a staircase on a partial window) and fixed with a test; the serial transport keeps whole rows. `Transport` carries `packet_bytes` for this.
  - `geometry.orientation_key` was not written: `setup.model.rotation_label(size, rotation)` already names the orientation, and the patterns and tests use it.
  - `EXPERIMENTAL_ON` lives in `ports.py` (the listing needs it for the note) and the driver imports it.
  - `types-pyserial` was added in step 4, when `ports.py` first imported pyserial, not in step 7.
  - `tests/test_turing_tool.py` was added for the patterns and the debug tool, which the plan did not list a test file for.
- **Upstream commit read:** `6f2470c5779c1ffaeed01fb83ac6d067c5698835` of usb-lcd-dashboard, recorded in `protocol.py`.
- **Mutation pass:** 24 of 24 mutants killed (the plan's list plus "whole rows instead of packets on USB" and "no link check in the pending slot").
- **What "accepted" means, in numbers:** a frame is queued on a live link when `push` returns; it reaches the glass within one transfer, about 0.2 s for a strip and up to about 2.4 s for a whole frame (also in the README).
- **Follow-up for the owner:** the screen's blemish sits on the bottom-right corner of the landscape layout and covers part of the approval view's footer ("semana", "próximo"). Moving information off that corner is a views change, out of scope here.
- **Still open for graduation on macOS:** `--series` through a hub and the 30-minute live run.
