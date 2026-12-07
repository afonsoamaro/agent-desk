import json
import locale
import re
from importlib.resources import files

import pytest

from agent_desk.i18n import LOCALES, plural_category, resolve_locale, t

FIELD = re.compile(r"\{(\w+)\}")


def _load(loc: str) -> dict[str, str | dict[str, str]]:
    raw = files("agent_desk").joinpath("messages", f"{loc}.json").read_text(encoding="utf-8")
    data: dict[str, str | dict[str, str]] = json.loads(raw)
    return data


def _shape(value: str | dict[str, str]) -> tuple[str, frozenset[str]]:
    """Plural categories (or 'string') and the placeholder names used."""
    if isinstance(value, dict):
        fields = frozenset(f for text in value.values() for f in FIELD.findall(text))
        return ",".join(sorted(value)), fields
    return "string", frozenset(FIELD.findall(value))


def test_catalogs_have_identical_keys_categories_and_placeholders() -> None:
    reference = {k: _shape(v) for k, v in _load("en").items()}
    for loc in LOCALES:
        assert {k: _shape(v) for k, v in _load(loc).items()} == reference, loc


def test_pt_br_treats_zero_and_one_as_singular() -> None:
    assert plural_category("pt-BR", 0) == "one"
    assert plural_category("pt-BR", 1) == "one"
    assert plural_category("pt-BR", 2) == "other"


def test_en_and_es_treat_only_one_as_singular() -> None:
    for loc in ("en", "es"):
        assert plural_category(loc, 0) == "other"
        assert plural_category(loc, 1) == "one"


def test_plural_and_interpolation() -> None:
    assert t("devices.count", "en", count=1) == "1 device found"
    assert t("devices.count", "en", count=0) == "0 devices found"
    assert t("devices.count", "pt-BR", count=0) == "0 dispositivo encontrado"
    assert t("cli.not_implemented", "es", command="run") == "'run' aún no está implementado."


def test_plural_without_count_is_an_error() -> None:
    with pytest.raises(TypeError):
        t("devices.count", "en")


def test_unknown_locale_and_key_fall_back() -> None:
    assert t("devices.count", "fr", count=2) == "2 devices found"
    assert t("no.such.key", "en") == "no.such.key"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"AGENT_DESK_LOCALE": "pt-BR"}, "pt-BR"),
        ({"AGENT_DESK_LOCALE": "es_MX.UTF-8"}, "es"),
        ({"LANG": "pt_BR.UTF-8"}, "pt-BR"),
        ({"LANG": "de_DE.UTF-8"}, "en"),
        ({}, "en"),
        ({"AGENT_DESK_LOCALE": "es", "LANG": "pt_BR.UTF-8"}, "es"),
    ],
)
def test_resolve_locale(env: dict[str, str], expected: str) -> None:
    assert resolve_locale(env) == expected


def test_with_nothing_set_the_process_locale_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_DESK_LOCALE", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")  # only the process locale can say pt-BR
    monkeypatch.setattr(locale, "getlocale", lambda *a: ("pt_BR", "UTF-8"))
    assert resolve_locale() == "pt-BR"
    assert t("devices.count", count=2) == t("devices.count", "pt-BR", count=2)
    assert t("devices.count", count=2) != t("devices.count", "en", count=2)


def test_with_no_process_locale_lang_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_DESK_LOCALE", raising=False)
    monkeypatch.setattr(locale, "getlocale", lambda *a: (None, None))
    monkeypatch.setenv("LANG", "es_ES.UTF-8")
    assert resolve_locale() == "es"


def test_the_suite_is_pinned_to_english(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests/conftest.py sets AGENT_DESK_LOCALE=en, which wins over the process locale.
    monkeypatch.setattr(locale, "getlocale", lambda *a: ("pt_BR", "UTF-8"))
    assert resolve_locale() == "en"


def test_no_placeholder_is_named_like_a_parameter_of_t() -> None:
    # `t(key, loc, **params)`: a `{key}` or `{loc}` placeholder can never be filled.
    for loc in ("en", "pt-BR", "es"):
        for name, value in _load(loc).items():
            assert not _shape(value)[1] & {"key", "loc"}, (loc, name)
