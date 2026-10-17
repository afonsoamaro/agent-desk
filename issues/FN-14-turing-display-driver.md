# [FN-14] Turing 3.5" display driver (experimental on macOS)

## Type
Functional · hardware

## Description
Drive the 3.5" USB IPS screens sold as "Turing Smart Screen" / "UsbMonitor" (VID `0x1a86`, PID `0x5722`, serial `USB35INCHIPSV2`, 320×480 panel) over USB serial.

Spike findings on macOS (Apple Silicon): every frame rendered garbled with every code path tried, including the reference library's own example, through a hub and directly, with and without flow control, with chunk sizes from 5 KB to 64 B and with explicit orientation commands. The same screen worked on Windows with the vendor's software. The screen also does not power up over USB-C to USB-C; it needs a USB-A port. This driver therefore ships marked **experimental on macOS**.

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
