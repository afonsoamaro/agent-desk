"""The pad's steps: pick it by a press, offer the remap, check and rearrange the bindings."""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from agent_desk.console import Console, Pressed, PressSource, SetupConsole, TimedOut
from agent_desk.core.devices import DeviceInfo, Identity, match, stored_identity
from agent_desk.core.inputs import GenericInput
from agent_desk.i18n import t
from agent_desk.inputs.ch57x.driver import HidBackend
from agent_desk.inputs.ch57x.listen import PadListener
from agent_desk.inputs.ch57x.maps import MapKind, by_name
from agent_desk.remap import RemapOutcome, control_name, verify_controls
from agent_desk.safe_text import visible
from agent_desk.setup.answers import WORDS, meaning
from agent_desk.setup.model import BUTTONS, bindings_from_choices

ATTACH_WAIT = 3.0
NAME_CHARS = 64

_log = logging.getLogger("agent_desk.setup")

_ROLE_KEYS: dict[GenericInput, str] = {
    "key1": "setup.bindings.role.key1",
    "key2": "setup.bindings.role.key2",
    "key3": "setup.bindings.role.key3",
    "knob_press": "setup.bindings.role.knobPress",
}
# A remap that ended here wrote the pad, but its keys are not the agent-desk ones for sure.
_WROTE_UNSURE: dict[RemapOutcome, str] = {
    RemapOutcome.LEAKS: "setup.remap.result.leaks",
    RemapOutcome.WRITTEN_UNVERIFIED: "setup.remap.result.writtenUnverified",
    RemapOutcome.UPLOAD_FAILED: "setup.remap.result.uploadFailed",
}
WROTE_PAD = frozenset({RemapOutcome.VERIFIED, RemapOutcome.LEAKS, RemapOutcome.WRITTEN_UNVERIFIED})


@dataclass(frozen=True, slots=True)
class PadState:
    """The pad setup ends with. `device` is that pad as present now (None when it is not
    plugged in); `kind` is the map its press showed, None when nobody pressed it."""

    identity: Identity | None
    device: DeviceInfo | None = None
    kind: MapKind | None = None


def _name(device: DeviceInfo) -> str:
    return visible(device.name or device.identity.id_text(), NAME_CHARS)


def _present(listener: PadListener, current: Identity | None) -> PadState:
    """`current` as it is now: with its device when it is plugged in, without a kind."""
    if current is None:
        return PadState(None)
    devices = listener.devices()
    found = match(current, [d.identity for d in devices])
    device = next((d for d in devices if d.identity == found.identity), None)
    return PadState(current, device if found.kind == "found" else None)


def _end(console: Console, choice: str, kept: PadState, loc: str) -> PadState:
    if choice == "none":
        console.say(t("setup.pad.cleared", loc))
        return PadState(None)
    if kept.identity is not None:
        console.say(t("setup.pad.kept", loc))
    return kept


def _wait_for_devices(listener: PadListener) -> None:
    deadline = time.monotonic() + ATTACH_WAIT
    while not listener.devices() and time.monotonic() < deadline:
        time.sleep(0.05)


def pick_pad(
    console: SetupConsole,
    backend: HidBackend,
    listener: PadListener,
    current: Identity | None,
    loc: str,
    timeout: float | None,
) -> PadState:
    """The first device that sends a key is the pad, whatever key and whatever map.

    The listener must be started. Enter or `skip` keeps `current`, `none` clears it.
    """
    if backend.enumerate():
        _wait_for_devices(listener)  # IOKit attaches a moment after start
    kept = _present(listener, current)
    while True:
        if not backend.enumerate():
            choice = console.choose(t("setup.pad.none", loc), WORDS, "keep")
            if choice == "retry":
                continue
            return _end(console, choice, kept, loc)
        console.say(t("setup.pad.mediaWarning", loc))
        prompt = f"{t('system.setup.key.prompt', loc)} {t('setup.pad.prompt.options', loc)}"
        answer = console.await_answer(prompt, listener, {}, timeout)
        if isinstance(answer, Pressed):
            device = answer.press.device
            if device is None:  # a value from a device not seen attaching: ask again
                continue
            present = [d.identity for d in listener.devices()]
            if device.identity not in present:
                present.append(device.identity)
            console.say(t("setup.pad.selected", loc, name=_name(device)))
            return PadState(stored_identity(device.identity, present), device, answer.press.kind)
        if isinstance(answer, TimedOut):
            choice = console.choose(t("setup.pad.timeout", loc), WORDS, "keep")
            if choice == "retry":
                continue
            return _end(console, choice, kept, loc)
        said = meaning(answer, loc)
        if said in ("keep", "skip", "none"):
            return _end(console, said, kept, loc)


def offer_remap(
    console: SetupConsole,
    state: PadState,
    listener: PadListener,
    reopen: Callable[[], PadListener],
    remap: Callable[[Console], RemapOutcome],
    loc: str,
) -> tuple[PadState, PadListener, RemapOutcome | None]:
    """Offer FN-09's remap for a pad that was pressed and does not send the agent-desk keys.

    The listener is stopped first, so the pad's presses during the remap reach only the
    remap's own check, and a new one is opened after it, which sees the new keys. The flow
    goes on whatever the outcome: a pad that was not remapped still works, it only leaks.
    """
    if state.kind is None or state.device is None or state.identity is None:
        return state, listener, None
    if state.kind == "agent-desk":
        console.say(t("setup.pad.alreadyRemapped", loc))
        return state, listener, None
    why = "setup.remap.whyFactory" if state.kind == "factory" else "setup.remap.whyUnknown"
    console.say(t(why, loc))
    listener.stop()
    outcome = remap(console)
    _log.info("setup remap finished")
    kind: MapKind = state.kind
    if outcome is RemapOutcome.VERIFIED:
        kind = "agent-desk"
    elif outcome in _WROTE_UNSURE:
        console.say(t(_WROTE_UNSURE[outcome], loc))
        kind = "unknown"
    fresh = reopen()
    _wait_for_devices(fresh)
    devices = fresh.devices()
    found = match(state.identity, [d.identity for d in devices])
    device = next((d for d in devices if d.identity == found.identity), None)
    if found.kind != "found" or device is None:
        console.say(t("setup.remap.notFoundAfter", loc))
        return replace(state, device=None, kind=kind), fresh, outcome
    return replace(state, device=device, kind=kind), fresh, outcome


def describe_bindings(bindings: Mapping[GenericInput, GenericInput], loc: str) -> str:
    """The `[bindings]` table as a line: "key 2 acts as key 1, key 1 acts as key 2"."""
    return ", ".join(
        t(
            "setup.bindings.pair",
            loc,
            physical=control_name(physical, loc),
            role=control_name(role, loc),
        )
        for physical, role in bindings.items()
    )


def check_bindings(
    console: SetupConsole,
    listener: PressSource,
    state: PadState,
    current: Mapping[GenericInput, GenericInput],
    loc: str,
    timeout: float | None,
) -> Mapping[GenericInput, GenericInput]:
    """Show the bindings, ask for each control once (FN-09's check), and offer to rearrange
    the four buttons. Only with a pad that is present and sends a map setup knows."""
    if state.device is None or state.kind not in ("agent-desk", "factory"):
        return current
    console.say(t("setup.bindings.defaults", loc))
    if current:
        console.say(t("setup.bindings.current", loc, list=describe_bindings(current, loc)))
    verify_controls(listener, console, by_name(state.kind).expected(), loc)
    if console.confirm(t("setup.bindings.keep", loc), default=True):
        return current
    choices: dict[GenericInput, GenericInput] = {}
    for role in BUTTONS:
        while True:
            prompt = t("setup.bindings.learn", loc, role=t(_ROLE_KEYS[role], loc))
            answer = console.await_answer(prompt, listener, {}, timeout)
            if not isinstance(answer, Pressed):
                console.say(t("setup.bindings.unchanged", loc))
                return current
            control = answer.press.input
            if control is None or control not in BUTTONS:
                console.say(t("setup.bindings.buttonsOnly", loc))
                continue
            if control in choices.values():
                console.say(t("setup.bindings.usedAlready", loc))
                continue
            choices[role] = control
            break
    return bindings_from_choices(choices)
