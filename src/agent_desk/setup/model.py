"""The pure side of setup: turning the loaded config and the answers into the new config.

No terminal, no device, no file. Every function returns a new value and changes only the field
its step owns; everything else (locale, plugin tables, view names that are not installed, any
key a later issue adds) is carried over through `dataclasses.replace`, never rebuilt.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Literal, get_args

from agent_desk.config import Config
from agent_desk.core.devices import Identity, Role
from agent_desk.core.displays import Rotation
from agent_desk.core.inputs import GenericInput
from agent_desk.views.orientation import orientation_of
from agent_desk.views.system.frames import OrientationKey

Change = Literal["pad", "display", "rotation", "bindings", "views"]
CHANGES: tuple[Change, ...] = get_args(Change)

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)
BUTTONS: tuple[GenericInput, ...] = ("key1", "key2", "key3", "knob_press")
ALWAYS_ON = "approval"  # without it the device cannot answer anything


def changes(old: Config, new: Config) -> list[Change]:
    """What setup changed, in the order of the steps. Empty means the file stays as it is."""
    found: list[Change] = []
    for role in ("pad", "display"):
        if old.devices.get(role) != new.devices.get(role):
            found.append(role)
    if old.rotation != new.rotation:
        found.append("rotation")
    if dict(old.bindings) != dict(new.bindings):
        found.append("bindings")
    if old.views_enabled != new.views_enabled:
        found.append("views")
    return found


def with_device(config: Config, role: Role, identity: Identity | None) -> Config:
    """`config` with `role` set to `identity`, or removed when it is None."""
    devices = {r: i for r, i in config.devices.items() if r != role}
    if identity is not None:
        devices[role] = identity
    if devices == dict(config.devices):
        return config
    return replace(config, devices=devices)


def with_rotation(config: Config, rotation: Rotation) -> Config:
    return config if config.rotation == rotation else replace(config, rotation=rotation)


def as_rotation(value: int) -> Rotation:
    """A rotation read from the config (already checked by it), 0 for anything else."""
    for rotation in ROTATIONS:
        if rotation == value:
            return rotation
    return 0


def next_rotation(rotation: Rotation) -> Rotation:
    """The next one clockwise, wrapping after 270."""
    return ROTATIONS[(ROTATIONS.index(rotation) + 1) % len(ROTATIONS)]


def rotation_label(size: tuple[int, int], rotation: Rotation) -> OrientationKey:
    """The orientation the test frame names, from what the opened display reports.

    `size` is the display's size after the driver turned it, so the label follows the panel,
    whatever its native orientation; 180 and 270 are the flipped variants.
    """
    flipped = rotation in (180, 270)
    if orientation_of(size) == "landscape":
        return "landscapeFlipped" if flipped else "landscape"
    return "portraitFlipped" if flipped else "portrait"


def bindings_from_choices(
    choices: Mapping[GenericInput, GenericInput],
) -> dict[GenericInput, GenericInput]:
    """The `[bindings]` table from a re-learn: `choices` maps each button role (what the control
    should act as) to the physical control pressed for it.

    Only a permutation of the four buttons is accepted, so no two controls can ever mean the
    same thing. The result maps physical to acts-as, without the pairs that change nothing.
    Raises `ValueError` for a partial map, a repeated control or a knob turn.
    """
    if set(choices) != set(BUTTONS):
        raise ValueError("every button role needs exactly one control")
    if sorted(choices.values()) != sorted(BUTTONS):
        raise ValueError("the controls must be the four buttons, each once")
    return {physical: role for role in BUTTONS if (physical := choices[role]) != role}


def with_bindings(config: Config, bindings: Mapping[GenericInput, GenericInput]) -> Config:
    if dict(config.bindings) == dict(bindings):
        return config
    return replace(config, bindings=dict(bindings))


def views_shown(current: Sequence[str] | None, installed: Sequence[str]) -> dict[str, bool]:
    """Whether each installed view is on now: no list in the config means all of them."""
    return {name: current is None or name in current for name in installed}


def views_after(
    current: Sequence[str] | None, installed: Sequence[str], answers: Mapping[str, bool]
) -> tuple[str, ...] | None:
    """The `[views] enabled` list after setup asked about each installed view.

    A view not in `answers` keeps its state. `approval` is always on. A name in the config
    that is not installed is kept where it was (its plugin may come back). With every view on
    and no list before, there is still no list, so a first run writes nothing for views.
    """
    shown = views_shown(current, installed)
    shown.update({name: on for name, on in answers.items() if name in shown})
    if ALWAYS_ON in shown:
        shown[ALWAYS_ON] = True
    if current is None and all(shown.values()):
        return None
    kept = [n for n in current or () if n not in shown or shown[n]]
    if ALWAYS_ON not in kept:
        kept.insert(0, ALWAYS_ON)
    kept += [n for n in sorted(shown) if shown[n] and n not in kept]
    return tuple(kept)


def with_views(config: Config, views: tuple[str, ...] | None) -> Config:
    if config.views_enabled == views:
        return config
    return replace(config, views_enabled=views)
