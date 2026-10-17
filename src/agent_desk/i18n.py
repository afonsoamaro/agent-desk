"""Message catalogs and lookup.

Catalogs are flat JSON files (`messages/<locale>.json`). A value is either a string or a
plural object keyed by CLDR category (`one`, `other`). Interpolation uses `{name}` fields.
Plural rules: `en` and `es` use `one` for exactly 1; `pt-BR` uses `one` for 0 and 1 (CLDR).
A missing key falls back to `en`, then to the key itself.
"""

import json
import locale
import os
from collections.abc import Mapping
from functools import cache
from importlib.resources import files

LOCALES = ("en", "pt-BR", "es")
DEFAULT_LOCALE = "en"

Message = str | dict[str, str]


@cache
def _catalog(loc: str) -> dict[str, Message]:
    raw = files("agent_desk").joinpath("messages", f"{loc}.json").read_text(encoding="utf-8")
    data: dict[str, Message] = json.loads(raw)
    return data


def resolve_locale(env: Mapping[str, str] | None = None) -> str:
    """`AGENT_DESK_LOCALE`, then the system locale, mapped onto a supported locale."""
    e = os.environ if env is None else env
    raw = e.get("AGENT_DESK_LOCALE")
    if not raw:
        raw = (locale.getlocale()[0] if env is None else None) or e.get("LANG") or ""
    tag = raw.replace("_", "-").split(".")[0].lower()
    if tag.startswith("pt"):
        return "pt-BR"
    if tag.startswith("es"):
        return "es"
    return DEFAULT_LOCALE


def plural_category(loc: str, count: int) -> str:
    if loc == "pt-BR":
        return "one" if count in (0, 1) else "other"
    return "one" if count == 1 else "other"


def t(key: str, loc: str | None = None, **params: object) -> str:
    """Look up `key`. Plural entries need a `count` param."""
    use = loc or resolve_locale()
    if use not in LOCALES:
        use = DEFAULT_LOCALE
    message = _catalog(use).get(key)
    if message is None:
        message = _catalog(DEFAULT_LOCALE).get(key)
    if message is None:
        return key
    if isinstance(message, dict):
        count = params.get("count")
        if not isinstance(count, int):
            raise TypeError(f"message {key!r} is plural and needs an integer 'count'")
        message = message.get(plural_category(use, count)) or message["other"]
    return message.format_map(params)
