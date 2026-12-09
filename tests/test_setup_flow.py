"""`run_setup` end to end, over fake pads, fake displays, a fake remap and scripted answers."""

import logging
import os
import re
from pathlib import Path

import pytest
from PIL import Image

from agent_desk import config
from agent_desk.config import Config
from agent_desk.core.devices import DeviceInfo, Identity
from agent_desk.core.reserved import Reserved
from agent_desk.i18n import t
from agent_desk.inputs.ch57x.driver import Access
from agent_desk.inputs.ch57x.maps import AGENT_DESK, FACTORY, PadMap
from agent_desk.remap import RemapOutcome
from agent_desk.setup import pad as pad_steps
from agent_desk.setup import run_setup
from agent_desk.setup.model import rotation_label
from agent_desk.views.system.frames import render_setup_test
from tests.ch57x_helpers import PAD, PORT_A, TWIN, FakeBackend
from tests.console_helpers import EndOfInput, Interrupt, Item, PadPress, ScriptedConsole, Timeout
from tests.setup_helpers import (
    SCREEN,
    SCREEN_B,
    THEME,
    FakeDisplayProbe,
    FakeListerOnly,
    FakeRemap,
    make_deps,
    press_on_ask,
    usage_of,
)


def key(pad_map: PadMap, control: str, device: DeviceInfo = PAD) -> PadPress:
    page, usage = usage_of(pad_map, control)  # type: ignore[arg-type]
    return PadPress(page, usage, device)


YES = key(AGENT_DESK, "key1")
NO = key(AGENT_DESK, "key2")


@pytest.fixture(autouse=True)
def _short_attach_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pad_steps, "ATTACH_WAIT", 0.1)


def path_of(tmp_path: Path) -> Path:
    return tmp_path / "agent-desk" / "config.toml"


def write_config(tmp_path: Path, text: str) -> Path:
    path = path_of(tmp_path)
    path.parent.mkdir(mode=0o700)
    path.write_text(text)
    path.chmod(0o600)
    return path


# --- happy path ---------------------------------------------------------------------------


def test_first_run_with_two_pads_a_display_and_a_remap(tmp_path: Path) -> None:
    backend = FakeBackend((PAD, TWIN))
    console = ScriptedConsole(
        [
            key(FACTORY, "key1", TWIN),  # the second pad sends the first key: it is the pad
            key(AGENT_DESK, "key1", TWIN),  # remapped now: key 1, yes, this is the screen
            key(AGENT_DESK, "key2", TWIN),  # no, the arrow is not up
            key(AGENT_DESK, "key1", TWIN),  # yes, now it is
            None,  # keep the bindings
            None,  # show usage
            None,  # write
        ],
        on_say=press_on_ask(backend, AGENT_DESK, device=TWIN),
    )
    probe = FakeDisplayProbe()
    remap = FakeRemap(RemapOutcome.VERIFIED)
    deps = make_deps(tmp_path, console, backend=backend, probes=[probe], remap=remap)

    assert run_setup(deps) == 0

    written = config.read(path_of(tmp_path))
    assert written.devices["pad"] == TWIN.identity  # with its location: two identical pads
    assert written.devices["display"] == SCREEN
    assert written.rotation == 90
    assert written.bindings == {} and written.views_enabled is None
    assert remap.calls == 1 and remap.listeners_stopped_at_call == [True]
    assert backend.started == 2  # one listener before the remap, a fresh one after
    assert backend.stopped == backend.started
    assert probe.rotations == [0, 0, 90]  # the key frame, the test frame, the next rotation
    assert probe.all_closed()
    assert t("remap.verify.done", "en") in console.lines
    assert t("setup.written", "en", path=str(path_of(tmp_path))) in console.lines
    assert t("setup.note.inputMonitoring", "en", app="iTerm.app") in console.lines


def test_the_pad_is_the_first_device_that_sends_input_not_the_first_attached(
    tmp_path: Path,
) -> None:
    for pressed, other in ((PAD, TWIN), (TWIN, PAD)):
        backend = FakeBackend((PAD, TWIN))
        console = ScriptedConsole(
            [key(AGENT_DESK, "key3", pressed)],
            on_say=press_on_ask(backend, AGENT_DESK, device=pressed),
        )
        deps = make_deps(
            tmp_path / pressed.identity.id_text().replace(":", ""), console, backend=backend
        )
        assert run_setup(deps) == 0
        chosen = config.read(deps.config_path).devices["pad"]
        assert chosen == pressed.identity and chosen != other.identity


def test_one_pad_is_stored_without_its_port(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole([key(AGENT_DESK, "key1")], on_say=press_on_ask(backend, AGENT_DESK))
    deps = make_deps(tmp_path, console, backend=backend)
    assert run_setup(deps) == 0
    assert config.read(path_of(tmp_path)).devices["pad"] == Identity(0x1189, 0x8890)
    assert t("setup.pad.alreadyRemapped", "en") in console.lines
    assert deps.remap.calls == 0  # type: ignore[attr-defined]


# --- skipping -----------------------------------------------------------------------------


def _virtual_only(path: Path) -> None:
    assert path.exists()
    assert config.read(path) == Config()


def test_enter_everywhere_with_nothing_plugged_writes_a_virtual_only_config(
    tmp_path: Path,
) -> None:
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console)) == 0
    _virtual_only(path_of(tmp_path))
    assert t("setup.pad.none", "en") in console.questions
    assert t("setup.display.noneFound", "en") in console.lines
    assert t("setup.note.virtualOnly", "en") in console.lines


def test_skip_at_the_pad_step_leaves_no_pad_even_with_pads_plugged(tmp_path: Path) -> None:
    backend = FakeBackend((PAD, TWIN))
    console = ScriptedConsole(["skip"])
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    _virtual_only(path_of(tmp_path))
    assert backend.stopped == backend.started == 1


def test_none_at_the_pad_step_clears_a_configured_pad(tmp_path: Path) -> None:
    write_config(tmp_path, '[devices.pad]\nid = "1189:8890"\n')
    console = ScriptedConsole(["none"])
    assert run_setup(make_deps(tmp_path, console, backend=FakeBackend((PAD,)))) == 0
    _virtual_only(path_of(tmp_path))
    assert t("setup.pad.cleared", "en") in console.lines


def test_without_a_pad_backend_the_pad_step_is_skipped(tmp_path: Path) -> None:
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console, no_backend=True)) == 0
    _virtual_only(path_of(tmp_path))
    assert t("setup.pad.notSupported", "en") in console.lines


def test_without_the_permission_the_pad_is_not_opened(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole([])
    deps = make_deps(tmp_path, console, backend=backend, access=Access.DENIED)
    assert run_setup(deps) == 0
    assert backend.started == 0
    assert t("input.permissionMissing", "en", app="iTerm.app") in console.lines
    _virtual_only(path_of(tmp_path))


def test_a_pad_timeout_offers_to_wait_again(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole(
        [Timeout(), "r", key(AGENT_DESK, "key1")], on_say=press_on_ask(backend, AGENT_DESK)
    )
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    assert t("setup.pad.timeout", "en") in console.questions
    assert "pad" in config.read(path_of(tmp_path)).devices


def test_no_pad_then_one_plugged_and_retry(tmp_path: Path) -> None:
    backend = FakeBackend(())
    console = ScriptedConsole(
        ["r", key(AGENT_DESK, "key3")], on_say=press_on_ask(backend, AGENT_DESK)
    )
    ask = console._ask

    def plug_while_asking(prompt: str) -> Item:
        if prompt == t("setup.pad.none", "en"):
            backend.plug(PAD)  # plugged in while setup asks
        return ask(prompt)

    console._ask = plug_while_asking  # type: ignore[method-assign]
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    assert config.read(path_of(tmp_path)).devices["pad"] == Identity(0x1189, 0x8890)


# --- re-run -------------------------------------------------------------------------------

FULL = """locale = "pt-BR"
[devices.pad]
id = "1189:8890"
[devices.display]
id = "1d6b:0121"
serial = "USB35INCHIPSV2"
[display]
rotation = 90
[bindings]
key1 = "key2"
key2 = "key1"
[views]
enabled = ["gone", "approval", "usage"]
[plugins.usage]
refresh = 30
"""


def test_enter_everywhere_on_a_re_run_leaves_the_file_untouched(tmp_path: Path) -> None:
    path = write_config(tmp_path, FULL)
    before = path.read_bytes(), os.stat(path).st_mtime_ns
    probe = FakeDisplayProbe()
    console = ScriptedConsole([])
    deps = make_deps(tmp_path, console, backend=FakeBackend((PAD,)), probes=[probe])
    assert run_setup(deps) == 0
    assert (path.read_bytes(), os.stat(path).st_mtime_ns) == before
    assert t("setup.nothingChanged", "en") in console.lines
    assert probe.rotations == [90, 90]  # the configured display opens at its rotation
    assert probe.all_closed()


def test_changing_only_the_rotation_keeps_every_other_value(tmp_path: Path) -> None:
    path = write_config(tmp_path, FULL)
    old = config.read(path)
    probe = FakeDisplayProbe()
    console = ScriptedConsole([None, "y", "n", "y"])  # pad kept; this screen; 90 no; 180 yes
    assert run_setup(make_deps(tmp_path, console, backend=FakeBackend((PAD,)), probes=[probe])) == 0
    new = config.read(path)
    assert new.rotation == 180
    assert new == Config(old.locale, old.devices, 180, old.bindings, old.views_enabled, old.plugins)
    assert "refresh = 30" in path.read_text()


def test_a_re_run_answered_with_the_pad_keeps_the_configured_bindings_on_enter(
    tmp_path: Path,
) -> None:
    path = write_config(tmp_path, FULL)
    before = path.read_bytes()
    backend = FakeBackend((PAD,))
    # key1 and key2 are swapped in the config, but the check asks for the physical controls.
    console = ScriptedConsole([key(AGENT_DESK, "key3")], on_say=press_on_ask(backend, AGENT_DESK))
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    assert path.read_bytes() == before
    assert any("key 2 acts as key 1" in line for line in console.lines)


# --- remap --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "line", "later", "checked"),
    [
        (RemapOutcome.DECLINED, None, True, FACTORY),
        (RemapOutcome.DAEMON_RUNNING, None, True, FACTORY),
        (RemapOutcome.LEAKS, "setup.remap.result.leaks", False, None),
        (RemapOutcome.WRITTEN_UNVERIFIED, "setup.remap.result.writtenUnverified", False, None),
        (RemapOutcome.UPLOAD_FAILED, "setup.remap.result.uploadFailed", True, None),
        (RemapOutcome.VERIFIED, None, False, AGENT_DESK),
    ],
)
def test_every_remap_outcome_goes_on_with_the_pad_selected(
    tmp_path: Path,
    outcome: RemapOutcome,
    line: str | None,
    later: bool,
    checked: PadMap | None,
) -> None:
    backend = FakeBackend((PAD,))
    on_say = press_on_ask(backend, checked) if checked is not None else None
    console = ScriptedConsole([key(FACTORY, "key2")], on_say=on_say)
    deps = make_deps(tmp_path, console, backend=backend, remap=FakeRemap(outcome))
    assert run_setup(deps) == 0
    assert t("setup.remap.whyFactory", "en") in console.lines
    assert config.read(path_of(tmp_path)).devices["pad"] == Identity(0x1189, 0x8890)
    if line is not None:
        assert t(line, "en") in console.lines
    assert (t("setup.note.remapLater", "en") in console.lines) is later
    # The bindings check runs only with a map setup knows for sure.
    assert (t("remap.verify.done", "en") in console.lines) is (checked is not None)


def test_a_pad_with_unknown_keys_is_offered_the_remap_too(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole([PadPress(0x07, 0x04)])  # the letter a
    remap = FakeRemap(RemapOutcome.DECLINED)
    assert run_setup(make_deps(tmp_path, console, backend=backend, remap=remap)) == 0
    assert t("setup.remap.whyUnknown", "en") in console.lines
    assert remap.calls == 1


def test_a_pad_missing_after_the_remap_is_kept_with_a_warning(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))

    class Unplugging(FakeRemap):
        def __call__(self, console: object) -> RemapOutcome:
            backend.devices.clear()  # the next listener sees nothing
            return super().__call__(console)  # type: ignore[arg-type]

    console = ScriptedConsole([key(FACTORY, "key1")])
    deps = make_deps(tmp_path, console, backend=backend, remap=Unplugging(RemapOutcome.VERIFIED))
    assert run_setup(deps) == 0
    assert t("setup.remap.notFoundAfter", "en") in console.lines
    assert config.read(path_of(tmp_path)).devices["pad"] == Identity(0x1189, 0x8890)
    assert t("remap.verify.intro", "en") not in console.lines  # no pad, no check


# --- display ------------------------------------------------------------------------------


def test_the_first_display_answered_no_is_closed_and_the_second_is_chosen(
    tmp_path: Path,
) -> None:
    probe = FakeDisplayProbe([(SCREEN, "available"), (SCREEN_B, "available")])
    console = ScriptedConsole(["n", "y", "y"])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert config.read(path_of(tmp_path)).devices["display"] == SCREEN_B
    first, second = probe.opened
    assert first.identity == SCREEN and first.closed == 1
    assert second.identity == SCREEN_B and second.closed >= 1


def test_an_unsupported_display_is_listed_and_never_opened(tmp_path: Path) -> None:
    probe = FakeDisplayProbe([(SCREEN, "unsupported")])
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert probe.opened == []
    note = t("devices.note.ambiguous", "en")
    assert t("setup.display.unsupported", "en", name="Turing 3.5", note=note) in console.lines


@pytest.mark.parametrize("failure", ["fail_open", "fail_push", "fail_list"])
def test_a_display_that_fails_is_skipped_and_the_flow_goes_on(tmp_path: Path, failure: str) -> None:
    probe = FakeDisplayProbe()
    setattr(probe, failure, True)
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    _virtual_only(path_of(tmp_path))
    assert probe.all_closed()
    if failure != "fail_list":
        assert t("setup.display.failed", "en") in console.lines


def test_none_clears_a_configured_display(tmp_path: Path) -> None:
    write_config(tmp_path, '[devices.display]\nid = "1d6b:0121"\nserial = "USB35INCHIPSV2"\n')
    probe = FakeDisplayProbe()
    console = ScriptedConsole(["none"])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert "display" not in config.read(path_of(tmp_path)).devices


def test_a_configured_display_that_is_not_connected_is_kept_on_enter(tmp_path: Path) -> None:
    path = write_config(tmp_path, '[devices.display]\nid = "1d6b:0121"\nserial = "X"\n')
    before = path.read_bytes()
    console = ScriptedConsole([])
    probe = FakeDisplayProbe([(SCREEN_B, "available")])  # another one is there
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert path.read_bytes() == before
    assert t("setup.display.notConnected", "en") in console.questions


def test_a_lister_that_is_not_a_probe_is_listed_but_never_offered(tmp_path: Path) -> None:
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[FakeListerOnly()])) == 0
    assert any("Other" in line for line in console.lines)
    assert t("system.setup.test.question", "en") not in " ".join(console.questions)


@pytest.mark.parametrize(
    ("native", "labels"),
    [
        ((480, 320), ["landscape", "portrait", "landscapeFlipped", "portraitFlipped", "landscape"]),
        ((320, 480), ["portrait", "landscape", "portraitFlipped", "landscapeFlipped", "portrait"]),
    ],
)
def test_rotation_cycles_and_the_label_follows_what_the_display_reports(
    tmp_path: Path, native: tuple[int, int], labels: list[str]
) -> None:
    probe = FakeDisplayProbe(native=native)
    console = ScriptedConsole(["y", "n", "n", "n", "n", "y"])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert probe.rotations == [0, 90, 180, 270, 0]
    for display, label in zip(probe.opened, labels, strict=True):
        assert rotation_label(display.size, display.rotation) == label
        (pushed,) = display.pushes
        expected = render_setup_test(display.size, THEME, "en", label)
        assert pushed.size == display.size  # setup never turns a frame itself
        assert pushed.tobytes() == expected.tobytes()
    assert config.read(path_of(tmp_path)).rotation == 0
    assert probe.all_closed()


RESERVED = """[devices.display]
id = "1d6b:0121"
serial = "USB35INCHIPSV2"
[display.reserved]
corner = "bottom-right"
width = 60
height = 40
"""


def _warning_only(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    colors = image.crop(box).getcolors(maxcolors=1 << 16)
    expected = Image.new("RGB", (1, 1), THEME.palette.warning).getpixel((0, 0))
    return colors is not None and {c for _, c in colors} == {expected}


def test_the_test_frame_shows_the_configured_reserved_area_where_each_rotation_puts_it(
    tmp_path: Path,
) -> None:
    write_config(tmp_path, RESERVED)
    probe = FakeDisplayProbe()
    console = ScriptedConsole(["y", "n", "y"])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    assert probe.rotations == [0, 90]
    at_0, at_90 = (display.pushes[0] for display in probe.opened)
    assert _warning_only(at_0, (420, 280, 480, 320))  # bottom-right with the plug on top
    assert _warning_only(at_90, (0, 420, 40, 480))  # bottom-left in portrait
    assert not _warning_only(at_0, (0, 0, 60, 40))
    written = config.read(path_of(tmp_path))
    assert written.reserved == Reserved("bottom-right", 60, 40)
    assert written.rotation == 90


def test_a_display_that_is_not_the_configured_one_gets_no_mark(tmp_path: Path) -> None:
    write_config(tmp_path, RESERVED.replace('id = "1d6b:0121"', 'id = "1d6b:0999"'))
    probe = FakeDisplayProbe()
    console = ScriptedConsole(["y", "y"])
    assert run_setup(make_deps(tmp_path, console, no_backend=True, probes=[probe])) == 0
    (pushed,) = probe.opened[0].pushes
    plain = render_setup_test(pushed.size, THEME, "en", "landscape")
    assert pushed.tobytes() == plain.tobytes()


# --- bindings -----------------------------------------------------------------------------


def test_re_learning_yes_and_no_writes_both_swapped_controls(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole(
        [
            key(AGENT_DESK, "key1"),  # the pad
            False,  # do not keep the bindings
            key(AGENT_DESK, "key2"),  # acts as key 1
            key(AGENT_DESK, "key1"),  # acts as key 2
            key(AGENT_DESK, "key3"),
            key(AGENT_DESK, "knob_press"),
        ],
        on_say=press_on_ask(backend, AGENT_DESK),
    )
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    written = config.read(path_of(tmp_path))
    assert written.bindings == {"key2": "key1", "key1": "key2"}
    assert 'key2 = "key1"' in path_of(tmp_path).read_text()


def test_a_used_control_or_a_knob_turn_is_refused_and_asked_again(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole(
        [
            key(AGENT_DESK, "key1"),
            False,
            key(AGENT_DESK, "knob_cw"),  # refused: turns are not rearranged
            key(AGENT_DESK, "key1"),
            key(AGENT_DESK, "key1"),  # refused: already acts as key 1
            key(AGENT_DESK, "key2"),
            key(AGENT_DESK, "key3"),
            key(AGENT_DESK, "knob_press"),
        ],
        on_say=press_on_ask(backend, AGENT_DESK),
    )
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    assert t("setup.bindings.buttonsOnly", "en") in console.lines
    assert t("setup.bindings.usedAlready", "en") in console.lines
    assert config.read(path_of(tmp_path)).bindings == {}


def test_enter_during_the_re_learn_keeps_the_bindings(tmp_path: Path) -> None:
    path = write_config(tmp_path, FULL)
    before = path.read_bytes()
    backend = FakeBackend((PAD,))
    console = ScriptedConsole(
        # the pad, keep the display that is not plugged, re-learn, then Enter instead of a press
        [key(AGENT_DESK, "key3"), None, False, None],
        on_say=press_on_ask(backend, AGENT_DESK),
    )
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 0
    assert t("setup.bindings.unchanged", "en") in console.lines
    assert path.read_bytes() == before


def test_a_press_from_the_other_pad_never_answers(tmp_path: Path) -> None:
    backend = FakeBackend((PAD, TWIN))
    page, usage = usage_of(AGENT_DESK, "key1")
    console = ScriptedConsole(
        [
            key(AGENT_DESK, "key3", TWIN),  # TWIN is the pad
            PadPress(page, usage, PAD, ignored=True),  # PAD's yes is dropped
            key(AGENT_DESK, "key2", TWIN),  # TWIN's no answers the display question
        ],
        on_say=press_on_ask(backend, AGENT_DESK, device=TWIN),
    )
    probe = FakeDisplayProbe()
    assert run_setup(make_deps(tmp_path, console, backend=backend, probes=[probe])) == 0
    assert "display" not in config.read(path_of(tmp_path)).devices


# --- views --------------------------------------------------------------------------------


def test_approval_is_never_asked_and_usage_can_be_turned_off(tmp_path: Path) -> None:
    console = ScriptedConsole([False])
    assert run_setup(make_deps(tmp_path, console, no_backend=True)) == 0
    assert config.read(path_of(tmp_path)).views_enabled == ("approval",)
    assert t("setup.views.question", "en", name="usage") in console.questions
    assert t("setup.views.question", "en", name="approval") not in console.questions
    assert t("setup.views.approvalAlways", "en") in console.lines


# --- preflight ----------------------------------------------------------------------------


def test_a_running_daemon_refuses_before_any_device_is_opened(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    probe = FakeDisplayProbe()
    console = ScriptedConsole([])
    deps = make_deps(tmp_path, console, backend=backend, probes=[probe], daemon_running=True)
    assert run_setup(deps) == 1
    assert backend.started == 0 and probe.opened == []
    assert console.lines == [t("setup.daemonRunning", "en")]
    assert not path_of(tmp_path).exists()


def test_a_config_that_cannot_be_read_is_never_overwritten(tmp_path: Path) -> None:
    path = write_config(tmp_path, "rotation = [\n")
    before = path.read_bytes()
    console = ScriptedConsole([])
    assert run_setup(make_deps(tmp_path, console, backend=FakeBackend((PAD,)))) == 1
    assert path.read_bytes() == before
    assert console.lines[0].startswith(t("setup.configError", "en", detail="").strip())


def test_without_a_terminal_setup_refuses(tmp_path: Path) -> None:
    console = ScriptedConsole([], interactive=False)
    assert run_setup(make_deps(tmp_path, console)) == 1
    assert console.lines == [t("setup.noTerminal", "en")]
    assert not path_of(tmp_path).exists()


def test_declining_the_write_changes_nothing(tmp_path: Path) -> None:
    console = ScriptedConsole([None, False])  # show usage, do not write
    assert run_setup(make_deps(tmp_path, console, no_backend=True)) == 1
    assert not path_of(tmp_path).exists()
    assert t("setup.cancelled", "en") in console.lines


# --- cancel -------------------------------------------------------------------------------

SCRIPT: list[Item] = [YES, YES, YES, None, None, None]  # pad, screen, rotation, keep, usage, write


@pytest.mark.parametrize("at", range(len(SCRIPT)))
@pytest.mark.parametrize("stop", [Interrupt(), EndOfInput()])
def test_cancelling_at_any_question_changes_nothing_and_closes_everything(
    tmp_path: Path, at: int, stop: Item
) -> None:
    backend = FakeBackend((PAD,))
    items = list(SCRIPT)
    items[at] = stop
    console = ScriptedConsole(items, on_say=press_on_ask(backend, AGENT_DESK))
    probe = FakeDisplayProbe()
    assert run_setup(make_deps(tmp_path, console, backend=backend, probes=[probe])) == 1
    assert not path_of(tmp_path).exists()
    assert backend.stopped == backend.started == 1
    assert probe.all_closed()
    assert t("setup.cancelled", "en") in console.lines


def test_cancelling_after_a_remap_says_the_pad_stays_remapped(tmp_path: Path) -> None:
    backend = FakeBackend((PAD,))
    console = ScriptedConsole(
        [key(FACTORY, "key1"), None, Interrupt()], on_say=press_on_ask(backend, AGENT_DESK)
    )
    assert run_setup(make_deps(tmp_path, console, backend=backend)) == 1
    assert t("setup.remapped.beforeCancel", "en") in console.lines
    assert backend.stopped == backend.started == 2


# --- text ---------------------------------------------------------------------------------


def _full_run(tmp_path: Path, loc: str) -> ScriptedConsole:
    backend = FakeBackend((PAD, TWIN))
    console = ScriptedConsole(
        [key(FACTORY, "key1", TWIN), key(AGENT_DESK, "key1", TWIN), key(AGENT_DESK, "key1", TWIN)],
        on_say=press_on_ask(backend, AGENT_DESK, loc, TWIN),
        loc=loc,
    )
    probe = FakeDisplayProbe([(SCREEN, "available"), (SCREEN_B, "unsupported")])
    deps = make_deps(tmp_path, console, backend=backend, probes=[probe], loc=loc)
    assert run_setup(deps) == 0
    return console


def test_every_line_comes_from_the_catalogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import agent_desk.i18n as i18n

    class Markers(dict[str, str]):
        def get(self, key: str, default: object = None) -> str:
            return f"«{key}»"

    monkeypatch.setattr(i18n, "_catalog", lambda loc: Markers())
    console = _full_run(tmp_path, "en")
    # What is left is data: ids, serials, ports, names, the path and the separators.
    data = re.compile(r"[\s\w:.@()/\-«»,]*")
    for line in console.lines:
        rest = re.sub(r"«[^»]+»", "", line)
        assert data.fullmatch(rest), line
        assert "«" in line or rest.strip() == "" or line.startswith("  "), line


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
def test_every_placeholder_is_filled_in_every_language(tmp_path: Path, loc: str) -> None:
    console = _full_run(tmp_path, loc)
    for line in console.lines:
        assert not re.search(r"\{\w+\}", line), line
        assert not re.search(r"\b(setup|system|devices|remap|input)\.[a-zA-Z]", line), line


def test_hostile_names_are_escaped_and_capped_and_never_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    hostile = "\x1b[2J‮pad" + "x" * 10_000
    device = DeviceInfo(1, Identity(0x1189, 0x8890, location=PORT_A), hostile)
    backend = FakeBackend((device,))
    console = ScriptedConsole(
        [key(AGENT_DESK, "key3", device), False, None],
        on_say=press_on_ask(backend, AGENT_DESK, device=device),
    )
    deps = make_deps(tmp_path, console, backend=backend, views=("approval", hostile))
    with caplog.at_level(logging.DEBUG):
        assert run_setup(deps) == 0
    for line in console.lines:
        assert "\x1b" not in line and "‮" not in line, line[:80]
        assert len(line) < 1000
    logged = {r.getMessage() for r in caplog.records if r.name.startswith("agent_desk.setup")}
    assert logged <= {
        "setup started",
        "setup wrote config",
        "setup cancelled",
        "setup remap finished",
    }
    assert all("x" * 50 not in r.getMessage() for r in caplog.records)
