"""The last steps: which views to show, the summary, the one write, and the notes after it."""

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from agent_desk import config
from agent_desk.config import Config
from agent_desk.console import Console
from agent_desk.core.devices import Identity
from agent_desk.i18n import t
from agent_desk.remap import RemapOutcome
from agent_desk.safe_text import visible
from agent_desk.setup.model import ALWAYS_ON, views_after, views_shown
from agent_desk.setup.pad import WROTE_PAD, describe_bindings

NAME_CHARS = 64

WriteResult = Literal["written", "unchanged", "declined"]


def pick_views(
    console: Console, installed: Sequence[str], current: tuple[str, ...] | None, loc: str
) -> tuple[str, ...] | None:
    """Ask about each installed view but `approval`, with its current state as the default."""
    console.say(t("setup.views.header", loc))
    names = sorted(installed)
    if ALWAYS_ON in names:
        console.say(t("setup.views.approvalAlways", loc))
    shown = views_shown(current, names)
    answers: dict[str, bool] = {}
    for name in names:
        if name == ALWAYS_ON:
            continue
        question = t("setup.views.question", loc, name=visible(name, NAME_CHARS))
        answers[name] = console.confirm(question, default=shown[name])
    return views_after(current, names, answers)


def _identity_text(identity: Identity) -> str:
    parts = [identity.id_text()]
    if identity.serial is not None:
        parts.append(visible(identity.serial, NAME_CHARS))
    if identity.location is not None:
        parts.append(f"@{identity.location}")
    return " ".join(parts)


def summary_lines(new: Config, loc: str) -> list[str]:
    lines = [t("setup.summary.header", loc)]
    pad = new.devices.get("pad")
    if pad is None:
        lines.append(t("setup.summary.noPad", loc))
    else:
        lines.append(t("setup.summary.pad", loc, id=_identity_text(pad)))
    display = new.devices.get("display")
    if display is None:
        lines.append(t("setup.summary.virtualOnly", loc))
    else:
        text = _identity_text(display)
        lines.append(t("setup.summary.display", loc, id=text, degrees=new.rotation))
    if new.bindings:
        bindings = describe_bindings(new.bindings, loc)
        lines.append(t("setup.summary.bindings", loc, list=bindings))
    else:
        lines.append(t("setup.summary.defaultBindings", loc))
    if new.views_enabled is None:
        lines.append(t("setup.summary.allViews", loc))
    else:
        names = ", ".join(visible(name, NAME_CHARS) for name in new.views_enabled)
        lines.append(t("setup.summary.views", loc, list=names))
    return [f"  {line}" if i else line for i, line in enumerate(lines)]


def confirm_and_write(
    console: Console, old: Config, new: Config, path: Path, existed: bool, loc: str
) -> WriteResult:
    """Write once, after the summary. A re-run that changed nothing leaves the file untouched,
    so a running daemon does not reload; a first run always writes, so the person ends with
    a file they can read."""
    if existed and new == old:
        console.say(t("setup.nothingChanged", loc))
        return "unchanged"
    for line in summary_lines(new, loc):
        console.say(line)
    shown_path = visible(str(path), 512)
    if not console.confirm(t("setup.write.confirm", loc, path=shown_path), default=True):
        return "declined"
    config.write(path, new)
    console.say(t("setup.written", loc, path=shown_path))
    return "written"


def say_notes(
    console: Console, new: Config, remap: RemapOutcome | None, app: str, loc: str
) -> None:
    if "pad" in new.devices:
        console.say(t("setup.note.inputMonitoring", loc, app=visible(app, NAME_CHARS)))
    else:
        console.say(t("setup.note.virtualOnly", loc))
    if remap is not None and remap not in WROTE_PAD:
        console.say(t("setup.note.remapLater", loc))
