import re
from html.parser import HTMLParser
from importlib.metadata import entry_points
from pathlib import Path

import pytest
from PIL import Image

from agent_desk.cli import main
from agent_desk.core.views import FilePreviewable, View
from agent_desk.displays.virtual.page import FrameRef, PageState, render_css, render_page
from agent_desk.displays.virtual.preview import VirtualDisplayPreview
from agent_desk.i18n import LOCALES, t
from agent_desk.theme import DARK, LIGHT, Palette
from agent_desk.views.approval import ApprovalView
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.contract import Bindings
from agent_desk.views.strip import Binding

FRAME = FrameRef("frame-landscape.png", 480, 320)
STATES = {
    "enabled": PageState("connected", False),
    "read-only": PageState("connected", True),
    "disconnected": PageState("disconnected", False),
}
FILES = {
    "index.html",
    "portrait.html",
    "read-only.html",
    "disconnected.html",
    "page.css",
    "frame-landscape.png",
    "frame-portrait.png",
    "fonts/JetBrainsMono-Regular.ttf",
    "fonts/JetBrainsMono-Bold.ttf",
}
FORBIDDEN_TAGS = {"script", "form", "iframe", "style", "object", "embed"}


class _Page(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self.feed(source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.text.append(data.strip())

    def of(self, tag: str) -> list[dict[str, str | None]]:
        return [attrs for name, attrs in self.tags if name == tag]


def _bindings(loc: str = "en") -> Bindings:
    return approval_bindings(has_request=True, confirming=False, loc=loc)


def _html(state: PageState, loc: str = "en", bindings: Bindings | None = None) -> str:
    return render_page(bindings or _bindings(loc), state, frame=FRAME, loc=loc)


# --- the markup does nothing and holds nothing it should not -------------------------------


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("state", list(STATES.values()), ids=list(STATES))
def test_the_page_has_no_script_form_style_or_handler(loc: str, state: PageState) -> None:
    source = _html(state, loc)
    page = _Page(source)
    assert not {name for name, _ in page.tags} & FORBIDDEN_TAGS
    for _, attrs in page.tags:
        assert not any(name.startswith("on") or name == "style" for name in attrs)
    assert not re.search(r"https?://", source + render_css())
    assert "javascript:" not in source.lower()


def test_the_only_references_are_relative_files() -> None:
    page = _Page(_html(STATES["enabled"]))
    assert page.of("link") == [{"rel": "stylesheet", "href": "page.css"}]
    assert [a["src"] for a in page.of("img")] == ["frame-landscape.png"]
    css = render_css()
    assert sorted(re.findall(r'url\("([^"]+)"\)', css)) == [
        "fonts/JetBrainsMono-Bold.ttf",
        "fonts/JetBrainsMono-Regular.ttf",
    ]


# --- the controls ---------------------------------------------------------------------------


def test_there_are_six_buttons_with_names_and_all_enabled_when_connected_with_a_token() -> None:
    buttons = _Page(_html(STATES["enabled"])).of("button")
    assert len(buttons) == 6
    assert all(b.get("aria-label") for b in buttons)
    assert all(b["type"] == "button" for b in buttons)
    assert not any("disabled" in b for b in buttons)


@pytest.mark.parametrize("name", ["read-only", "disconnected"])
def test_every_button_is_really_disabled_without_a_token_or_a_connection(name: str) -> None:
    buttons = _Page(_html(STATES[name])).of("button")
    assert len(buttons) == 6 and all("disabled" in b for b in buttons)


def test_the_keys_show_the_labels_of_the_strip_in_order() -> None:
    page = _Page(_html(STATES["enabled"]))
    keys = [b for b in page.of("button") if "key" in (b.get("class") or "")]
    expected = [f"Key {b.key}: {b.label}" for b in _bindings().keys]
    assert [k["aria-label"] for k in keys] == expected
    assert [b.label for b in _bindings().keys] == ["ALLOW", "DENY", "TERMINAL"]
    assert [(k["class"] or "").split()[-1] for k in keys] == [
        "tone-success",
        "tone-destructive",
        "tone-muted",
    ]


def test_a_key_with_no_binding_is_empty_and_disabled() -> None:
    two = Bindings(_bindings().keys[:2], "◀▶ next", "◀▶")
    keys = [
        b
        for b in _Page(_html(STATES["enabled"], bindings=two)).of("button")
        if "key" in (b.get("class") or "")
    ]
    assert len(keys) == 3
    assert "disabled" in keys[2] and keys[2]["aria-label"] == "Key 3: not in use"
    assert "disabled" not in keys[0]


def test_the_knob_has_three_named_controls_and_its_label_comes_from_the_strip() -> None:
    page = _Page(_html(STATES["enabled"]))
    knob = [b["aria-label"] for b in page.of("button") if "knob-" in (b.get("class") or "")]
    assert knob == ["Knob counter-clockwise", "Knob press", "Knob clockwise"]
    assert "next" in page.text and {"◀", "●", "▶"} <= set(page.text)


# --- status, image, language ----------------------------------------------------------------


def test_the_status_line_says_what_is_going_on() -> None:
    enabled = _Page(_html(STATES["enabled"]))
    assert "Connected" in enabled.text and not any("Read-only" in x for x in enabled.text)
    read_only = _Page(_html(STATES["read-only"]))
    assert "Connected" in read_only.text
    assert t("virtual.status.readOnly", "en") in read_only.text
    gone = _Page(_html(STATES["disconnected"]))
    assert "Disconnected" in gone.text and "Connected" not in gone.text
    for page in (enabled, read_only, gone):
        assert any(a.get("role") == "status" for a in page.of("p"))


def test_the_image_has_alt_size_and_a_relative_source() -> None:
    (img,) = _Page(_html(STATES["enabled"])).of("img")
    assert img["alt"] == "Current frame of the desk display"
    assert (img["width"], img["height"]) == ("480", "320")
    assert not (img["src"] or "").startswith(("/", "http"))


@pytest.mark.parametrize("loc", LOCALES)
def test_every_string_on_the_page_comes_from_the_catalogs(loc: str) -> None:
    bindings = _bindings(loc)
    allowed = {
        t("app.name", loc),
        t("virtual.status.connected", loc),
        t("virtual.status.readOnly", loc),
        t("virtual.hints.label", loc),
        t("virtual.hints.keys", loc),
        *{b.label for b in bindings.keys},
        *{b.key for b in bindings.keys},
        bindings.hint.removeprefix(bindings.hint_short).strip(),
        "◀",
        "●",
        "▶",
    }
    page = _Page(_html(STATES["read-only"], loc))
    assert set(page.text) <= allowed
    (img,) = page.of("img")
    assert img["alt"] == t("virtual.frame.alt", loc)
    for attrs in page.tags:
        label = attrs[1].get("aria-label")
        if label:
            assert label in {
                *(t("virtual.key.aria", loc, number=b.key, label=b.label) for b in bindings.keys),
                t("virtual.pad.label", loc),
                t("virtual.knob.label", loc),
                t("virtual.knob.ccw", loc),
                t("virtual.knob.press", loc),
                t("virtual.knob.cw", loc),
            }


def test_each_language_renders_and_sets_lang() -> None:
    pages = {loc: _html(STATES["enabled"], loc) for loc in LOCALES}
    assert len(set(pages.values())) == 3
    for loc, source in pages.items():
        assert f'<html lang="{loc}">' in source
    assert "Conectado" in pages["pt-BR"] and "Conectado" in pages["es"]
    assert "Somente leitura" in _html(STATES["read-only"], "pt-BR")


# --- nothing interpolated can become markup -------------------------------------------------


def test_a_hostile_label_is_text_and_never_an_element() -> None:
    hostile = '<img src=x onerror=alert(1)> "q"'
    bindings = Bindings((Binding("1", hostile, "success"),), "◀▶ <b>next</b>", "◀▶")
    source = _html(STATES["enabled"], bindings=bindings)
    page = _Page(source)
    assert len(page.of("img")) == 1  # only the frame
    assert not page.of("b")
    assert "<img src=x" not in source and "&lt;img src=x" in source
    assert hostile in page.text  # shown as text, exactly


def test_an_unknown_tone_cannot_inject_a_class() -> None:
    bindings = Bindings((Binding("1", "OK", 'x" onclick="y'),), "◀▶ next", "◀▶")  # type: ignore[arg-type]
    page = _Page(_html(STATES["enabled"], bindings=bindings))
    key = next(b for b in page.of("button") if "key" in (b.get("class") or ""))
    assert key["class"] == "key tone-muted" and "onclick" not in key


# --- the stylesheet ---------------------------------------------------------------------------


def _tokens(css: str, dark: bool) -> dict[str, str]:
    if dark:
        block = re.search(r"@media \(prefers-color-scheme: dark\) \{.*?\n\}\n", css, re.S)
    else:
        block = re.search(r"\n:root \{.*?\n\}\n", css, re.S)
    assert block is not None
    return dict(re.findall(r"--([\w-]+): (#[0-9a-fA-F]+);", block.group(0)))


def _expected(palette: Palette) -> dict[str, str]:
    return {
        "bg": palette.background,
        "fg": palette.foreground,
        "primary": palette.primary,
        "primary-fg": palette.primary_foreground,
        "muted": palette.muted,
        "muted-fg": palette.muted_foreground,
        "destructive": palette.destructive,
        "border": palette.border,
        "success": palette.success,
        "warning": palette.warning,
    }


def _rules_only(css: str) -> str:
    css = re.sub(r"\n:root \{.*?\n\}\n", "\n", css, count=1, flags=re.S)
    return re.sub(r"@media \(prefers-color-scheme: dark\) \{.*?\n\}\n", "", css, flags=re.S)


def test_the_custom_properties_are_the_theme_palettes() -> None:
    css = render_css()
    assert _tokens(css, dark=False) == _expected(LIGHT)
    assert _tokens(css, dark=True) == _expected(DARK)
    assert "color-scheme: light dark" in css


def test_no_color_literal_outside_the_custom_properties() -> None:
    rules = _rules_only(render_css())
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", rules)
    assert "var(--bg)" in rules and "var(--primary)" in rules


def test_no_size_in_pixels_outside_the_custom_properties() -> None:
    rules = _rules_only(render_css())
    declarations = re.sub(r"@media \([^)]*\)", "@media", rules)  # a breakpoint is not a size
    assert not re.findall(r"\d+(?:\.\d+)?px\b", declarations)


def test_the_page_follows_the_scheme_and_respects_reduced_motion() -> None:
    css = render_css()
    assert "@media (prefers-color-scheme: dark)" in css
    guard = css.index("@media (prefers-reduced-motion: no-preference)")
    assert [m.start() for m in re.finditer("transition", css)] and all(
        m.start() > guard for m in re.finditer("transition", css)
    )


def test_the_frame_is_scaled_without_smoothing_and_focus_is_visible() -> None:
    css = render_css()
    assert "image-rendering: pixelated" in css and "image-rendering: crisp-edges" in css
    assert "button:focus-visible" in css and "outline:" in css
    assert "min-height: var(--key-height)" in css and "--touch: 44px" in css


def test_the_stylesheet_is_a_separate_file_and_never_inline() -> None:
    assert "<style" not in _html(STATES["enabled"])


# --- the preview ------------------------------------------------------------------------------


def test_the_preview_writes_the_pages_the_stylesheet_the_frames_and_the_fonts(
    tmp_path: Path,
) -> None:
    out = tmp_path / "page"
    assert main(["preview", "virtual-display", "--out", str(out)], eps=[]) == 0
    written = {str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()}
    assert written == FILES
    assert (out / "fonts" / "JetBrainsMono-Regular.ttf").stat().st_size > 10_000


def test_the_preview_frames_are_the_pp01_frames(tmp_path: Path) -> None:
    out = tmp_path / "page"
    assert main(["preview", "virtual-display", "--out", str(out)], eps=[]) == 0
    expected = ApprovalView(mode="dark", loc="en").mock_frames()
    for name, key in (("frame-landscape", "long-landscape"), ("frame-portrait", "long-portrait")):
        with Image.open(out / f"{name}.png") as image:
            assert image.convert("RGB").tobytes() == expected[key].tobytes()


def test_the_four_pages_differ_and_point_at_the_right_frame(tmp_path: Path) -> None:
    files = VirtualDisplayPreview(loc="en").mock_files()
    pages = {
        n: files[n].decode()
        for n in ("index.html", "portrait.html", "read-only.html", "disconnected.html")
    }
    assert len(set(pages.values())) == 4
    assert 'src="frame-portrait.png"' in pages["portrait.html"]
    assert "is-portrait" in pages["portrait.html"] and "is-landscape" in pages["index.html"]


def test_the_preview_is_previewable_but_not_a_view_the_host_would_load() -> None:
    preview = VirtualDisplayPreview()
    assert isinstance(preview, FilePreviewable)
    view: View = preview  # mock_frames() is the preview contract
    assert set(view.mock_frames()) == {"frame-landscape", "frame-portrait"}
    assert "virtual-display" not in {e.name for e in entry_points(group="agent_desk.views")}


@pytest.mark.parametrize("loc", ["pt-BR", "es"])
def test_the_preview_runs_in_every_language(
    tmp_path: Path, loc: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_DESK_LOCALE", loc)
    out = tmp_path / "page"
    assert main(["preview", "virtual-display", "--out", str(out)], eps=[]) == 0
    assert f'lang="{loc}"' in (out / "index.html").read_text()
