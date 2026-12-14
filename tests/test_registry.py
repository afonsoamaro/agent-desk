import logging
import sys
from importlib.metadata import EntryPoint

import pytest

from agent_desk.core import registry
from agent_desk.core.registry import CONSENT_GROUPS, GROUPS, load_enabled, load_group
from tests.plugins.dummy import DummyPlugin


def _ep(group: str, name: str, value: str = "tests.plugins.dummy:DummyPlugin") -> EntryPoint:
    return EntryPoint(name=name, value=value, group=group)


@pytest.mark.parametrize("group", GROUPS)
def test_loads_a_dummy_plugin_from_each_group(group: str) -> None:
    assert load_group(group, [_ep(group, "dummy")]) == {"dummy": DummyPlugin}


def test_broken_plugin_is_skipped_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    group = GROUPS[0]
    eps = [
        _ep(group, "broken", "tests.plugins.broken:Nope"),
        _ep(group, "good"),
    ]
    with caplog.at_level(logging.ERROR, logger="agent_desk.registry"):
        loaded = load_group(group, eps)
    assert loaded == {"good": DummyPlugin}
    assert any("broken" in r.getMessage() for r in caplog.records)


def test_duplicate_name_keeps_the_first(caplog: pytest.LogCaptureFixture) -> None:
    group = GROUPS[1]
    first = _ep(group, "same")
    second = _ep(group, "same", "tests.plugins.broken:Nope")
    with caplog.at_level(logging.WARNING, logger="agent_desk.registry"):
        assert load_group(group, [first, second]) == {"same": DummyPlugin}


# --- consent: sources and providers load by name only ---------------------------------------

BROKEN = "tests.plugins.broken:factory"


def test_the_consent_groups_are_sources_and_providers() -> None:
    assert {"agent_desk.sources", "agent_desk.providers"} == CONSENT_GROUPS
    assert set(GROUPS) >= CONSENT_GROUPS


def test_load_all_never_touches_a_consent_group(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def record(group: str) -> dict[str, object]:
        asked.append(group)
        return {}

    monkeypatch.setattr(registry, "load_group", record)
    result = registry.load_all()
    assert set(asked) == set(GROUPS) - CONSENT_GROUPS
    assert not CONSENT_GROUPS & set(result)


def test_load_enabled_never_imports_an_unnamed_plugin() -> None:
    sys.modules.pop("tests.plugins.broken", None)
    eps = [
        EntryPoint("dummy", "tests.plugins.dummy:DummyPlugin", "agent_desk.sources"),
        EntryPoint("broken", BROKEN, "agent_desk.sources"),
    ]
    assert load_enabled("agent_desk.sources", ["dummy"], eps) == {"dummy": DummyPlugin}
    assert "tests.plugins.broken" not in sys.modules


def test_load_enabled_reports_every_skipped_name(caplog: pytest.LogCaptureFixture) -> None:
    eps = [
        EntryPoint("twice", "tests.plugins.dummy:DummyPlugin", "agent_desk.sources"),
        EntryPoint("twice", "tests.plugins.sources:GoodSource", "agent_desk.sources"),
        EntryPoint("broken", BROKEN, "agent_desk.sources"),
    ]
    problems: list[tuple[str, str]] = []
    names = ["absent", "twice", "broken"]
    loaded = load_enabled("agent_desk.sources", names, eps, lambda n, c: problems.append((n, c)))
    assert loaded == {}
    assert problems == [("absent", "not_installed"), ("twice", "ambiguous"), ("broken", "failed")]
    assert not any("this plugin is broken" in r.getMessage() for r in caplog.records)


def test_a_plugin_that_fails_to_load_logs_the_type_and_not_the_message(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def load(_self: EntryPoint) -> object:
        raise RuntimeError("MARKER-7f3a")

    monkeypatch.setattr(EntryPoint, "load", load)
    with caplog.at_level(logging.ERROR, logger="agent_desk.registry"):
        assert load_group(GROUPS[0], [_ep(GROUPS[0], "bad")]) == {}
    assert "RuntimeError" in caplog.text
    assert "MARKER-7f3a" not in caplog.text
