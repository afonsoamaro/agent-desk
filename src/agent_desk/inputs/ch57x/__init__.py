"""The CH57x macropad input driver."""

import sys

from agent_desk.core.inputs import InputDriver
from agent_desk.inputs.ch57x.driver import Access, Ch57xDriver, HidBackend, InputPermissionError

__all__ = ["Access", "Ch57xDriver", "HidBackend", "InputPermissionError", "create_driver"]


def create_driver(*, request_access: bool = False) -> InputDriver | None:
    """The driver for this machine: the IOKit one on macOS, nothing elsewhere (yet).

    `request_access` (the run-at-login service) asks for Input Monitoring once when the system
    has not been asked yet; a terminal run does not, so its behavior is unchanged.
    """
    if sys.platform != "darwin":
        return None
    from agent_desk.inputs.ch57x.block import HidutilGuard
    from agent_desk.inputs.ch57x.iokit import (
        IOKitBackend,
        check_listen_access,
        request_listen_access,
    )

    request = request_listen_access if request_access else None
    return Ch57xDriver(
        IOKitBackend(), check_listen_access, request_access=request, guard=HidutilGuard()
    )
