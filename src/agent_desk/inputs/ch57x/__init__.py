"""The CH57x macropad input driver."""

import sys

from agent_desk.core.inputs import InputDriver
from agent_desk.inputs.ch57x.driver import Access, Ch57xDriver, HidBackend, InputPermissionError

__all__ = ["Access", "Ch57xDriver", "HidBackend", "InputPermissionError", "create_driver"]


def create_driver() -> InputDriver | None:
    """The driver for this machine: the IOKit one on macOS, nothing elsewhere (yet)."""
    if sys.platform != "darwin":
        return None
    from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

    return Ch57xDriver(IOKitBackend(), check_listen_access)
