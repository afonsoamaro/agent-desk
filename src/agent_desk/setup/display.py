"""The display's steps: which physical screen is the one, and which way up it is.

The virtual display is always on and needs nothing in the config. A physical display is offered
only through a driver that is a `DisplayProbe`; setup never rotates a frame itself, it opens the
device at a rotation and the driver turns what it is pushed. A display that fails to open or to
show a frame is skipped with one line: the flow never stops on a display error.

The configured display's test frame shows the configured reserved area in the warning color,
mapped by the rotation shown, with the rest of the frame laid out beside it like every frame.
"""

import contextlib
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from agent_desk.console import PressSource, SetupConsole
from agent_desk.core.devices import Candidate, Identity, match, stored_identity
from agent_desk.core.displays import DisplayProbe, OpenedDisplay, Rotation
from agent_desk.core.reserved import Reserved, frame_box
from agent_desk.i18n import t
from agent_desk.safe_text import visible
from agent_desk.setup.answers import WORDS, YES_NO, meaning
from agent_desk.setup.model import next_rotation, rotation_label
from agent_desk.theme import Theme
from agent_desk.views.reserved import mark, place
from agent_desk.views.system.frames import render_setup_key, render_setup_test

NAME_CHARS = 64

_log = logging.getLogger("agent_desk.setup")


@dataclass(frozen=True, slots=True)
class Physical:
    """A physical display setup can open, and the probe that opens it."""

    probe: DisplayProbe
    candidate: Candidate


@dataclass(frozen=True, slots=True)
class DisplayPick:
    """The display setup ends with. `opened` is the chosen one, still open at `rotation`, for
    the rotation step, and `device` the identity it was opened with (with its location, which
    `identity` may drop); both None when no physical display was chosen now."""

    identity: Identity | None
    opened: OpenedDisplay | None = None
    probe: DisplayProbe | None = None
    rotation: Rotation = 0
    device: Identity | None = None
    reserved: Reserved | None = None  # the configured reserved area, when this is that display


def find_physical(
    probes: Sequence[DisplayProbe], current: Identity | None
) -> tuple[list[Physical], list[Candidate]]:
    """The displays setup can open and the unsupported ones. A probe that raises is left out."""
    usable: list[Physical] = []
    unsupported: list[Candidate] = []
    for probe in probes:
        try:
            candidates = probe.candidates(current)
        except Exception:
            _log.warning("display probe failed to list devices")
            continue
        for candidate in candidates:
            if candidate.status == "unsupported":
                unsupported.append(candidate)
            else:
                usable.append(Physical(probe, candidate))
    return usable, unsupported


def close(display: OpenedDisplay | None) -> None:
    if display is None:
        return
    try:
        display.close()
    except Exception:
        _log.warning("display failed to close")


def _start(physical: Physical, current: Identity | None, rotation: Rotation) -> Rotation:
    """The configured rotation for the configured display, 0 for any other."""
    if current is None:
        return 0
    found = match(current, [physical.candidate.identity])
    return rotation if found.kind == "found" else 0


def _open_test(
    probe: DisplayProbe,
    identity: Identity,
    rotation: Rotation,
    theme: Theme,
    loc: str,
    reserved: Reserved | None = None,
) -> OpenedDisplay | None:
    opened: OpenedDisplay | None = None
    try:
        opened = probe.open(identity, rotation)
        size = opened.size
        label = rotation_label(size, rotation)
        box = None if reserved is None else frame_box(reserved, rotation, size)
        image = place(
            size,
            box,
            theme.palette.background,
            lambda inner: render_setup_test(inner, theme, loc, label),
        )
        if box is not None:
            mark(image, box, theme.palette.warning)
        opened.push(image, None)
    except Exception:
        _log.warning("display failed to open or show the test frame")
        close(opened)
        return None
    return opened


@contextlib.contextmanager
def key_frames(
    physical: Sequence[Physical],
    current: Identity | None,
    rotation: Rotation,
    theme: Theme,
    loc: str,
) -> Iterator[None]:
    """While the pad step waits, every physical display shows "press any key on the pad"."""
    shown: list[OpenedDisplay] = []
    try:
        for item in physical:
            opened: OpenedDisplay | None = None
            try:
                opened = item.probe.open(item.candidate.identity, _start(item, current, rotation))
                opened.push(render_setup_key(opened.size, theme, loc), None)
                shown.append(opened)
            except Exception:
                _log.warning("display failed to show the key frame")
                close(opened)
        yield
    finally:
        for opened in shown:
            close(opened)


def _question(key: str, loc: str) -> str:
    return f"{t(key, loc)} {t('setup.display.answerHint', loc)}"


def _keep_absent(console: SetupConsole, current: Identity | None, loc: str) -> DisplayPick:
    """A configured display that is not connected is kept, unless the person types none."""
    if current is None:
        return DisplayPick(None)
    choice = console.choose(t("setup.display.notConnected", loc), WORDS, "keep")
    return DisplayPick(None if choice == "none" else current)


def pick_display(
    console: SetupConsole,
    listener: PressSource,
    physical: Sequence[Physical],
    unsupported: Sequence[Candidate],
    current: Identity | None,
    rotation: Rotation,
    theme: Theme,
    loc: str,
    reserved: Reserved | None = None,
) -> DisplayPick:
    """Show the test frame on each physical display in turn and ask "is this the screen?".

    Yes keeps it open for the rotation step; no closes it and tries the next. Enter answers
    yes for the configured display and no for any other; `skip` keeps the configured one and
    `none` clears it.
    """
    console.say(t("setup.display.virtualAlways", loc))
    for candidate in unsupported:
        note = t(candidate.note, loc) if candidate.note else ""
        name = visible(candidate.name, NAME_CHARS)
        console.say(t("setup.display.unsupported", loc, name=name, note=note))
    if not physical:
        console.say(t("setup.display.noneFound", loc))
        return _keep_absent(console, current, loc)
    present = [p.candidate.identity for p in physical]
    configured = match(current, present).identity if current is not None else None
    for item in physical:
        identity = item.candidate.identity
        start = _start(item, current, rotation)
        shown = reserved if configured is not None and identity == configured else None
        opened = _open_test(item.probe, identity, start, theme, loc, shown)
        if opened is None:
            console.say(t("setup.display.failed", loc))
            continue
        chosen = False
        try:
            answer = console.await_answer(
                _question("system.setup.test.question", loc), listener, YES_NO, None
            )
            said = meaning(answer, loc)
            if said == "keep":
                said = "yes" if identity == configured else "no"
            if said == "yes":
                chosen = True
                stored = stored_identity(identity, present)
                return DisplayPick(stored, opened, item.probe, start, identity, shown)
            if said == "skip":
                return DisplayPick(current)
            if said == "none":
                return DisplayPick(None)
        finally:
            if not chosen:
                close(opened)
    if current is not None and configured is None:
        return _keep_absent(console, current, loc)
    return DisplayPick(None)


def pick_rotation(
    console: SetupConsole,
    listener: PressSource,
    pick: DisplayPick,
    current: Rotation,
    theme: Theme,
    loc: str,
) -> Rotation:
    """Cycle 0, 90, 180, 270 on the chosen display until the arrow points up.

    Yes picks the rotation shown; no reopens the display at the next one; Enter or `skip`
    keeps the configured rotation. Closes the display it ends with.
    """
    if pick.opened is None or pick.probe is None or pick.device is None:
        return current
    opened: OpenedDisplay | None = pick.opened
    rotation = pick.rotation
    try:
        while opened is not None:
            answer = console.await_answer(
                _question("setup.rotation.question", loc), listener, YES_NO, None
            )
            said = meaning(answer, loc)
            if said == "yes":
                label = rotation_label(opened.size, rotation)
                orientation = t(f"system.orientation.{label}", loc)
                console.say(t("setup.rotation.chosen", loc, orientation=orientation))
                return rotation
            if said in ("keep", "skip", "none"):
                return current
            close(opened)
            rotation = next_rotation(rotation)
            opened = _open_test(pick.probe, pick.device, rotation, theme, loc, pick.reserved)
        console.say(t("setup.display.failed", loc))
        return current
    finally:
        close(opened)
