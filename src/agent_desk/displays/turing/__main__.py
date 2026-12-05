"""The screen's debug tool: `python -m agent_desk.displays.turing [--pattern NAME | --series]`.

With no flag it lists the screens it sees and never opens a port. `--pattern` and `--series` write
to the one supported screen plugged in, through the same transport and link the driver uses, and
print what each pattern should look like; `--series` waits for Enter between patterns. Developer
tooling for the hardware check and for diagnosing a new platform: English text, like the pad's.
"""

import argparse
import sys
from collections.abc import Callable, Sequence

from serial.tools import list_ports

from agent_desk.displays.turing.link import LinkError, Transport, TuringLink
from agent_desk.displays.turing.patterns import NAMES, pattern
from agent_desk.displays.turing.ports import (
    PortInfoLike,
    Present,
    candidates,
    list_present,
    supported,
)
from agent_desk.displays.turing.transports import USB_PLATFORMS, libusb_available, open_transport
from agent_desk.safe_text import visible
from agent_desk.setup.model import ROTATIONS, as_rotation


def _describe(present: Sequence[Present], platform: str) -> list[str]:
    lines = []
    for candidate in candidates(None, present, platform):
        identity = candidate.identity
        serial = visible(identity.serial, 64) if identity.serial is not None else "-"
        location = f"0x{identity.location:08x}" if identity.location is not None else "-"
        note = f" ({candidate.note})" if candidate.note else ""
        lines.append(
            f"{identity.id_text()} serial {serial} location {location}"
            f" name {visible(candidate.name, 64)} status {candidate.status}{note}"
        )
    return lines


def main(
    argv: Sequence[str] | None = None,
    *,
    comports: Callable[[], Sequence[PortInfoLike]] = list_ports.comports,
    open_port: Callable[[Present, str], Transport] = open_transport,
    platform: str = sys.platform,
    libusb: Callable[[], bool] = libusb_available,
    wait: Callable[[str], str] = input,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent_desk.displays.turing")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--pattern", choices=NAMES)
    what.add_argument("--series", action="store_true")
    parser.add_argument("--rotation", type=int, choices=ROTATIONS, default=0)
    args = parser.parse_args(argv)

    present = list_present(comports)
    if args.pattern is None and not args.series:
        for line in _describe(present, platform):
            print(line)
        return 0

    screens = [p for p in present if supported(p)]
    if len(screens) != 1:
        print(f"expected exactly one supported screen, found {len(screens)}")
        return 1
    if platform in USB_PLATFORMS and not libusb():
        print("libusb not found: run `brew install libusb`")
        return 1
    try:
        link = TuringLink(open_port(screens[0], platform))
    except LinkError as exc:
        print(f"could not open the screen: {exc}")
        return 1
    try:
        print("hello answered" if link.handshake() else "hello not answered")
        names = NAMES if args.series else (args.pattern,)
        for i, name in enumerate(names):
            shown = pattern(name, as_rotation(args.rotation))
            for box in shown.windows:
                link.send(shown.frame, box)
            print(f"{name}: {shown.expected}", flush=True)
            if args.series and i < len(names) - 1:
                wait("Enter for the next pattern ")
    except LinkError as exc:
        print(f"the screen stopped answering: {exc}")
        return 1
    finally:
        link.close()  # no dim: the pattern stays on the glass to be looked at
    return 0


if __name__ == "__main__":
    sys.exit(main())
