"""The Turing 3.5" USB screen (VID 0x1A86, PID 0x5722, serial `USB35INCHIPSV2`).

The wire protocol is adapted from usb-lcd-dashboard (MIT), see `protocol.py`.
"""

import sys

from agent_desk.displays.turing.display import DisplayGone, TuringDisplay
from agent_desk.displays.turing.driver import TuringDriver
from agent_desk.displays.turing.link import LinkError

__all__ = ["DisplayGone", "LinkError", "TuringDisplay", "TuringDriver", "create_driver"]


def create_driver(*, loc: str | None = None) -> TuringDriver:
    """The driver for this machine: raw USB on macOS, the serial port elsewhere."""
    return TuringDriver(platform=sys.platform, loc=loc)
