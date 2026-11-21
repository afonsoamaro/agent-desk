import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path

import pytest

from agent_desk.displays.virtual.page import FrameRef, PageState, render_css, render_page
from agent_desk.i18n import LOCALES, t
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.contract import Bindings

FRAME = FrameRef("frame.png?seq=0", 480, 320)
SCRIPT = files("agent_desk.displays.virtual").joinpath("page.js").read_text(encoding="utf-8")
INPUTS = ["key1", "key2", "key3", "knob_ccw", "knob_press", "knob_cw"]


class _Page(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.data: list[str] = []
        self._in_script = False
        self.script_text: list[str] = []
        self.feed(source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._in_script = tag == "script"

    def handle_endtag(self, tag: str) -> None:
        self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.script_text.append(data)
        elif data.strip():
            self.data.append(data.strip())

    def of(self, tag: str) -> list[dict[str, str | None]]:
        return [attrs for name, attrs in self.tags if name == tag]


def _live(loc: str = "en", bindings: Bindings | None = None, state: PageState | None = None) -> str:
    return render_page(
        bindings or approval_bindings(has_request=True, confirming=False, loc=loc),
        state or PageState("connected", True),
        frame=FRAME,
        loc=loc,
        live=True,
    )


# --- the live page ----------------------------------------------------------------------------


def test_the_live_page_loads_exactly_one_external_script_and_has_no_inline_one() -> None:
    page = _Page(_live())
    scripts = page.of("script")
    assert scripts == [{"src": "page.js", "defer": None}]
    assert not page.script_text  # nothing between the tags
    assert not [a for _, a in page.tags if any(k.startswith("on") or k == "style" for k in a)]


def test_the_static_preview_still_has_no_script_and_no_data_strings() -> None:
    source = render_page(
        approval_bindings(has_request=True, confirming=False, loc="en"),
        PageState("connected", False),
        frame=FRAME,
        loc="en",
    )
    assert "<script" not in source and "data-connected" not in source


@pytest.mark.parametrize("loc", LOCALES)
def test_the_script_gets_its_strings_from_the_page_not_from_itself(loc: str) -> None:
    page = _Page(_live(loc))
    (status,) = [a for a in page.of("p") if a.get("role") == "status"]
    assert status["data-connected"] == t("virtual.status.connected", loc)
    assert status["data-disconnected"] == t("virtual.status.disconnected", loc)
    assert t("virtual.status.readOnly", loc) in page.data


def test_the_live_page_starts_in_the_safe_state_every_button_off_and_the_reason_shown() -> None:
    page = _Page(_live())
    buttons = page.of("button")
    assert len(buttons) == 6 and all("disabled" in b for b in buttons)
    assert sorted(b["data-input"] or "" for b in buttons) == sorted(INPUTS)
    (reason,) = [a for a in page.of("span") if a.get("class") == "reason"]
    assert "hidden" not in reason


def test_a_connected_page_with_a_token_state_hides_the_reason_but_keeps_the_markup() -> None:
    page = _Page(_live(state=PageState("connected", False)))
    (reason,) = [a for a in page.of("span") if a.get("class") == "reason"]
    assert "hidden" in reason  # the script shows it again if an action is refused


def test_an_unused_key_is_marked_and_has_an_empty_label_the_script_can_fill() -> None:
    one = Bindings(
        approval_bindings(has_request=True, confirming=False, loc="en").keys[:1], "◀▶ next", "◀▶"
    )
    source = _live(bindings=one)
    assert source.count('data-unused="true"') == 2
    assert source.count('<span class="label"></span>') == 2


# --- the script's own rules ---------------------------------------------------------------------

FORBIDDEN = [
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "eval(",
    "new Function",
    'setTimeout("',
    "localStorage",
    "sessionStorage",
    "indexedDB",
    "document.cookie",
    "XMLHttpRequest",
    "WebSocket",
    "importScripts",
    "postMessage",
    "window.open",
    "location.href",
    "location.assign",
    "location.replace",
]


@pytest.mark.parametrize("pattern", FORBIDDEN)
def test_the_script_never_builds_html_or_stores_or_navigates(pattern: str) -> None:
    assert pattern not in SCRIPT


def test_the_script_talks_only_to_its_own_origin() -> None:
    assert not re.search(r"https?://", SCRIPT)
    assert 'fetch("action"' in SCRIPT and 'new EventSource("events")' in SCRIPT
    assert 'credentials: "omit"' in SCRIPT


def test_the_script_takes_the_token_out_of_the_address_bar_and_keeps_it_in_memory() -> None:
    assert "history.replaceState" in SCRIPT and "location.hash" in SCRIPT
    assert "X-Agent-Desk-Token" in SCRIPT
    assert not re.search(r"\b(?:console|alert)\b.*token", SCRIPT)


def test_the_script_knows_the_six_inputs_and_the_six_shortcuts() -> None:
    for name in INPUTS:
        assert name in SCRIPT
    for key in ("ArrowLeft", "ArrowRight", "Enter"):
        assert key in SCRIPT
    assert "event.repeat" in SCRIPT and "ctrlKey" in SCRIPT and "metaKey" in SCRIPT


def test_the_script_holds_no_visible_string_of_its_own() -> None:
    for loc in LOCALES:
        for key in (
            "virtual.status.connected",
            "virtual.status.disconnected",
            "virtual.status.readOnly",
            "virtual.frame.alt",
            "virtual.knob.label",
            "virtual.hints.label",
        ):
            assert t(key, loc) not in SCRIPT, (loc, key)


def test_a_refused_action_turns_the_tab_read_only() -> None:
    assert "response.status === 403" in SCRIPT
    assert re.search(r"token = null;\s*render\(\);", SCRIPT)
    assert "let readOnly" not in SCRIPT and "readOnly = true" not in SCRIPT  # no second flag


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_script_parses(tmp_path: Path) -> None:
    path = tmp_path / "page.js"
    path.write_text(SCRIPT, encoding="utf-8")
    result = subprocess.run(
        ["node", "--check", str(path)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr


def test_the_script_ships_inside_the_package() -> None:
    assert files("agent_desk.displays.virtual").joinpath("page.js").is_file()
    assert json.dumps(SCRIPT)  # readable text


# --- the quota sentence ---------------------------------------------------------------------


def test_the_quota_sentence_is_a_polite_live_region_and_is_escaped() -> None:
    page = render_page(
        approval_bindings(has_request=True, confirming=False, loc="en"),
        PageState("connected", True),
        frame=FRAME,
        loc="en",
        live=True,
        quota_text='<b>25%</b> "x"',
    )
    assert (
        '<p class="quota-text" aria-live="polite">&lt;b&gt;25%&lt;/b&gt; &quot;x&quot;</p>' in page
    )
    assert "<b>" not in page


def test_the_quota_sentence_is_visually_hidden_without_a_color() -> None:
    css = render_css()
    rule = css[css.index(".quota-text {") : css.index("}", css.index(".quota-text {"))]
    for declaration in ("position: absolute", "clip-path: inset(50%)", "overflow: hidden"):
        assert declaration in rule
    assert "color" not in rule and "display: none" not in rule
