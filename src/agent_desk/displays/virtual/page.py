"""The virtual display page, as markup and a stylesheet generated from the theme.

The page is built, not written by hand: every color, size, radius and spacing in the stylesheet
comes from the theme and every string from the message catalogs, so there is no second copy of
either to drift. There is no script in this module's output; the server issue adds the one that
makes the controls act.

Two properties matter because this is the page that approves commands once it is wired:
everything interpolated is HTML-escaped (a label may one day come from a plugin), and the
stylesheet is a separate file, never an inline `<style>`, so the server can send a strict
Content-Security-Policy with no `unsafe-inline`.
"""

import html
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agent_desk.i18n import DEFAULT_LOCALE, LOCALES, resolve_locale, t
from agent_desk.theme import Palette, font_path, get_theme
from agent_desk.views.contract import Bindings

# The theme has the font file but no web font-family token yet; this is its single use.
FONT_FAMILY = '"JetBrains Mono", ui-monospace, monospace'
FONT_FILES = {400: Path(font_path("regular")).name, 700: Path(font_path("bold")).name}
KEY_SLOTS = 3
_TONES = ("success", "destructive", "muted")

Status = Literal["connected", "disconnected"]


@dataclass(frozen=True, slots=True)
class PageState:
    status: Status
    read_only: bool

    @property
    def controls_enabled(self) -> bool:
        return self.status == "connected" and not self.read_only


@dataclass(frozen=True, slots=True)
class FrameRef:
    """The frame image the page shows: a relative path and its native size."""

    src: str
    width: int
    height: int


def _e(text: str) -> str:
    return html.escape(text, quote=True)


def _lang(loc: str | None) -> str:
    use = loc or resolve_locale()
    return use if use in LOCALES else DEFAULT_LOCALE


@dataclass(frozen=True, slots=True)
class KeySlot:
    """One of the three key buttons: what it says, its tone and what a screen reader hears."""

    number: int
    key: str
    label: str
    tone: str
    aria: str
    used: bool


@dataclass(frozen=True, slots=True)
class ControlsState:
    """The three keys and the knob label. The one description of the controls: the page's HTML is
    built from it and so is the JSON the event stream sends, so the two cannot disagree."""

    keys: tuple[KeySlot, ...]
    knob: str

    def to_dict(self) -> dict[str, object]:
        return {
            "keys": [
                {
                    "key": slot.key,
                    "label": slot.label,
                    "tone": slot.tone,
                    "aria": slot.aria,
                    "used": slot.used,
                }
                for slot in self.keys
            ],
            "knob": self.knob,
        }


def controls_state(bindings: Bindings, loc: str | None = None) -> ControlsState:
    slots: list[KeySlot] = []
    for index in range(KEY_SLOTS):
        number = index + 1
        if index < len(bindings.keys):
            binding = bindings.keys[index]
            tone = binding.tone if binding.tone in _TONES else "muted"
            aria = t("virtual.key.aria", loc, number=binding.key, label=binding.label)
            slots.append(KeySlot(number, binding.key, binding.label, tone, aria, True))
        else:
            aria = t("virtual.key.unused", loc, number=number)
            slots.append(KeySlot(number, str(number), "", "muted", aria, False))
    return ControlsState(tuple(slots), bindings.hint.removeprefix(bindings.hint_short).strip())


def _key(slot: KeySlot, enabled: bool) -> str:
    name, target = _e(slot.aria), f'data-input="key{slot.number}"'
    if not slot.used:
        return (
            f'<button type="button" class="key" aria-label="{name}" {target} '
            f'data-unused="true" disabled><kbd>{slot.number}</kbd><span class="label"></span>'
            "</button>"
        )
    off = "" if enabled else " disabled"
    return (
        f'<button type="button" class="key tone-{slot.tone}" aria-label="{name}" {target}'
        f'{off}><kbd>{_e(slot.key)}</kbd><span class="label">{_e(slot.label)}</span></button>'
    )


def _knob(label: str, enabled: bool, loc: str | None) -> str:
    off = "" if enabled else " disabled"
    caption = f'<span class="knob-label">{_e(label)}</span>'
    parts = (
        ("ccw", "◀", "virtual.knob.ccw"),
        ("press", "●", "virtual.knob.press"),
        ("cw", "▶", "virtual.knob.cw"),
    )
    buttons = "".join(
        f'<button type="button" class="knob-{part}" aria-label="{_e(t(key, loc))}" '
        f'data-input="knob_{part}"{off}>{glyph}</button>'
        for part, glyph, key in parts
    )
    group = _e(t("virtual.knob.label", loc))
    return (
        f'<div class="knob" role="group" aria-label="{group}">'
        f'<div class="knob-buttons">{buttons}</div>{caption}</div>'
    )


def render_page(
    bindings: Bindings,
    state: PageState,
    *,
    frame: FrameRef,
    loc: str | None = None,
    live: bool = False,
    quota_text: str = "",
) -> str:
    """One whole HTML document for the page in `state`, in the language of `loc`.

    `quota_text` is the quota as a sentence for screen readers (the frame image already shows
    it): a polite live region, visually hidden, that the script updates when the sentence changes.

    With `live` the page also loads its script and carries the three status strings as `data-`
    attributes, so the script holds no string of its own. The static preview has no script."""
    enabled = state.controls_enabled
    controls = controls_state(bindings, loc)
    keys = "".join(_key(slot, enabled) for slot in controls.keys)
    status_text = _e(t(f"virtual.status.{state.status}", loc))
    reason = ""
    if live or (state.status == "connected" and state.read_only):
        hidden = "" if state.status == "connected" and state.read_only else " hidden"
        reason = f'<span class="reason"{hidden}>{_e(t("virtual.status.readOnly", loc))}</span>'
    status_data = ""
    script = ""
    if live:
        status_data = (
            f' data-connected="{_e(t("virtual.status.connected", loc))}"'
            f' data-disconnected="{_e(t("virtual.status.disconnected", loc))}"'
        )
        script = '<script src="page.js" defer></script>\n'
    shape = "landscape" if frame.width >= frame.height else "portrait"
    alt = _e(t("virtual.frame.alt", loc))
    pad = _e(t("virtual.pad.label", loc))
    knob = _knob(controls.knob, enabled, loc)
    hints_label = _e(t("virtual.hints.label", loc))
    hints_keys = _e(t("virtual.hints.keys", loc))
    return (
        "<!doctype html>\n"
        f'<html lang="{_lang(loc)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(t('app.name', loc))}</title>\n"
        '<link rel="stylesheet" href="page.css">\n'
        f"{script}"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        f'<p class="status" role="status" data-state="{state.status}"{status_data}>'
        f'<span class="dot" aria-hidden="true"></span><span>{status_text}</span>{reason}</p>\n'
        '<div class="layout">\n'
        f'<figure class="screen is-{shape}">'
        f'<img class="frame" src="{_e(frame.src)}" width="{frame.width}" '
        f'height="{frame.height}" alt="{alt}">'
        "</figure>\n"
        f'<div class="pad" role="group" aria-label="{pad}">{keys}{knob}</div>\n'
        "</div>\n"
        f'<p class="hints"><span class="hints-label">{hints_label}</span> '
        f'<span class="hints-keys">{hints_keys}</span></p>\n'
        f'<p class="quota-text" aria-live="polite">{_e(quota_text)}</p>\n'
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def _colors(palette: Palette, indent: str = "") -> str:
    pairs = {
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
    return "".join(f"{indent}  --{name}: {value};\n" for name, value in pairs.items())


def render_css() -> str:
    """The stylesheet. The two blocks of custom properties come first and are the only place a
    color or a pixel size is written; every rule after them reads `var(--...)`."""
    light, dark = get_theme("light"), get_theme("dark")
    space, fonts = light.material.spacing, light.font_sizes
    fontfaces = "".join(
        _block(
            "@font-face",
            (
                'font-family: "JetBrains Mono"',
                f"font-weight: {weight}",
                "font-display: swap",
                f'src: url("fonts/{name}") format("truetype")',
            ),
        )
        for weight, name in FONT_FILES.items()
    )
    sizes = (
        f"  --space-xs: {space.xs}px;\n  --space-sm: {space.sm}px;\n"
        f"  --space-md: {space.md}px;\n  --space-lg: {space.lg}px;\n"
        f"  --radius: {light.material.radius}px;\n"
        f"  --border-width: {light.material.border_width}px;\n"
        f"  --fs-small: {fonts.small}px;\n  --fs-body: {fonts.body}px;\n"
        f"  --font: {FONT_FAMILY};\n"
        "  --touch: 44px;\n  --key-height: 56px;\n  --dot: 10px;\n"
        "  --focus-width: 3px;\n  --focus-offset: 2px;\n  --disabled-opacity: 0.5;\n"
        "  --hidden-size: 1px;\n"
        "  --page-max: 1100px;\n  --pad-min: 240px;\n"
        "  --screen-max-landscape: 960px;\n  --screen-max-portrait: 640px;\n"
    )
    scheme = f":root {{\n  color-scheme: light dark;\n{_colors(light.palette)}{sizes}}}\n"
    dark_block = f"  :root {{\n{_colors(dark.palette, '  ')}  }}\n"
    return (
        fontfaces
        + scheme
        + f"@media (prefers-color-scheme: dark) {{\n{dark_block}}}\n"
        + "".join(_block(selector, declarations) for selector, declarations in _RULES)
        + _media("(min-width: 900px)", _WIDE)
        + _media("(prefers-reduced-motion: no-preference)", _MOTION)
    )


Rule = tuple[str, tuple[str, ...]]


def _block(selector: str, declarations: tuple[str, ...], indent: str = "") -> str:
    body = "".join(f"{indent}  {declaration};\n" for declaration in declarations)
    return f"{indent}{selector} {{\n{body}{indent}}}\n"


def _media(condition: str, rules: tuple[Rule, ...]) -> str:
    inner = "".join(_block(selector, declarations, "  ") for selector, declarations in rules)
    return f"@media {condition} {{\n{inner}}}\n"


_RULES: tuple[Rule, ...] = (
    ("*, *::before, *::after", ("box-sizing: border-box",)),
    (
        "body",
        (
            "margin: 0",
            "background: var(--bg)",
            "color: var(--fg)",
            "font: 400 var(--fs-body) / 1.4 var(--font)",
        ),
    ),
    ("main", ("max-width: var(--page-max)", "margin: 0 auto", "padding: var(--space-md)")),
    (
        ".status",
        (
            "display: flex",
            "flex-wrap: wrap",
            "align-items: center",
            "gap: var(--space-sm)",
            "margin: 0 0 var(--space-md)",
            "font-size: var(--fs-small)",
            "color: var(--muted-fg)",
        ),
    ),
    (
        ".dot",
        (
            "width: var(--dot)",
            "height: var(--dot)",
            "border-radius: 50%",
            "background: var(--success)",
        ),
    ),
    ('.status[data-state="disconnected"] .dot', ("background: var(--destructive)",)),
    (".reason", ("color: var(--warning)",)),
    (
        # read by screen readers, never shown: the frame image already carries the numbers
        ".quota-text",
        (
            "position: absolute",
            "width: var(--hidden-size)",
            "height: var(--hidden-size)",
            "margin: 0",
            "padding: 0",
            "overflow: hidden",
            "clip-path: inset(50%)",
            "white-space: nowrap",
            "border: 0",
        ),
    ),
    (
        ".layout",
        ("display: grid", "grid-template-columns: minmax(0, 1fr)", "gap: var(--space-md)"),
    ),
    (".screen", ("margin: 0", "width: 100%")),
    (".screen.is-landscape", ("max-width: var(--screen-max-landscape)",)),
    (".screen.is-portrait", ("max-width: var(--screen-max-portrait)",)),
    (
        ".frame",
        (
            "display: block",
            "width: 100%",
            "height: auto",
            "image-rendering: crisp-edges",
            "image-rendering: pixelated",
            "background: var(--muted)",
            "border: var(--border-width) solid var(--border)",
            "border-radius: var(--radius)",
        ),
    ),
    (
        ".pad",
        (
            "display: grid",
            "grid-template-columns: repeat(3, minmax(0, 1fr))",
            "gap: var(--space-sm)",
        ),
    ),
    (
        "button",
        (
            "font: 700 var(--fs-body) / 1 var(--font)",
            "color: var(--fg)",
            "background: var(--bg)",
            "border: var(--border-width) solid var(--border)",
            "border-radius: var(--radius)",
            "min-height: var(--key-height)",
            "min-width: var(--touch)",
            "padding: var(--space-sm) var(--space-md)",
            "cursor: pointer",
        ),
    ),
    ("button:hover:not(:disabled)", ("border-color: var(--primary)",)),
    ("button:active:not(:disabled)", ("background: var(--muted)",)),
    ("button:disabled", ("opacity: var(--disabled-opacity)", "cursor: not-allowed")),
    (
        "button:focus-visible",
        ("outline: var(--focus-width) solid var(--primary)", "outline-offset: var(--focus-offset)"),
    ),
    (
        ".key",
        (
            "display: flex",
            "flex-direction: column",
            "align-items: center",
            "justify-content: center",
            "gap: var(--space-xs)",
        ),
    ),
    (".key kbd", ("font: inherit",)),
    (".key .label", ("font-size: var(--fs-small)", "font-weight: 400")),
    (".tone-success .label", ("color: var(--success)",)),
    (".tone-destructive .label", ("color: var(--destructive)",)),
    (".tone-muted .label", ("color: var(--muted-fg)",)),
    (
        ".knob",
        (
            "grid-column: 1 / -1",
            "display: flex",
            "flex-direction: column",
            "gap: var(--space-xs)",
        ),
    ),
    (
        ".knob-buttons",
        (
            "display: flex",
            "border: var(--border-width) solid var(--border)",
            "border-radius: var(--radius)",
            "overflow: hidden",
        ),
    ),
    (".knob-buttons button", ("flex: 1", "border: 0", "border-radius: 0")),
    (".knob-buttons button + button", ("border-left: var(--border-width) solid var(--border)",)),
    (
        ".knob-label",
        ("text-align: center", "font-size: var(--fs-small)", "color: var(--muted-fg)"),
    ),
    (
        ".hints",
        ("margin: var(--space-md) 0 0", "font-size: var(--fs-small)", "color: var(--muted-fg)"),
    ),
    (".hints-keys", ("color: var(--fg)",)),
)

_WIDE: tuple[Rule, ...] = (
    (
        ".layout",
        (
            "grid-template-columns: minmax(0, 2fr) minmax(var(--pad-min), 1fr)",
            "align-items: start",
        ),
    ),
    (".pad", ("grid-template-columns: minmax(0, 1fr)",)),
    (
        ".key",
        ("flex-direction: row", "justify-content: flex-start", "gap: var(--space-md)"),
    ),
)

_MOTION: tuple[Rule, ...] = (
    ("button", ("transition: background-color 0.12s ease, border-color 0.12s ease",)),
)
