"""What `agent-desk devices` and setup both print: the drivers of a group and one line per
device a driver sees."""

from collections.abc import Iterable
from importlib.metadata import EntryPoint

from agent_desk.core.devices import Candidate, DeviceLister, Identity, needs_location
from agent_desk.core.registry import load_group
from agent_desk.i18n import t
from agent_desk.safe_text import visible

NAME_CHARS = 64


def listers(group: str, eps: Iterable[EntryPoint] | None = None) -> list[tuple[str, DeviceLister]]:
    """The drivers of `group` that can list devices. A factory that raises, or a driver that is
    not a `DeviceLister`, is left out: one broken plugin never hides the others."""
    found: list[tuple[str, DeviceLister]] = []
    for name, factory in load_group(group, eps).items():
        try:
            driver = factory() if callable(factory) else None
        except Exception:
            driver = None
        if isinstance(driver, DeviceLister):
            found.append((name, driver))
    return found


def candidate_line(candidate: Candidate, present: list[Identity], loc: str) -> str:
    """id, serial, `@location` when another identical device needs it, name, status, note."""
    identity = candidate.identity
    serial = visible(identity.serial, NAME_CHARS) if identity.serial else "-"
    parts = [identity.id_text(), serial]
    if identity.location is not None and needs_location(identity, present):
        parts.append(f"@{identity.location}")
    parts += [visible(candidate.name, NAME_CHARS), t(f"devices.status.{candidate.status}", loc)]
    text = "  ".join(parts)
    return f"{text} ({t(candidate.note, loc)})" if candidate.note else text
