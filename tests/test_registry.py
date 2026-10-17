import logging
from importlib.metadata import EntryPoint

import pytest

from agent_desk.core.registry import GROUPS, load_group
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
