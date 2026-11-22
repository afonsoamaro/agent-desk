import sys

import pytest

from agent_desk.inputs.ch57x import Ch57xDriver, create_driver


def test_there_is_no_driver_off_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert create_driver() is None


@pytest.mark.skipif(sys.platform != "darwin", reason="IOKit only exists on macOS")
def test_macos_gets_the_ch57x_driver_and_creating_it_opens_nothing() -> None:
    driver = create_driver()
    assert isinstance(driver, Ch57xDriver) and driver.name == "ch57x"
    driver.stop()  # never started: safe


def test_the_driver_is_registered_under_the_inputs_group() -> None:
    from importlib.metadata import entry_points

    found = {e.name: e.value for e in entry_points(group="agent_desk.inputs")}
    assert found.get("ch57x") == "agent_desk.inputs.ch57x:create_driver"


@pytest.mark.skipif(sys.platform != "darwin", reason="IOKit only exists on macOS")
def test_only_the_service_asks_for_the_permission() -> None:
    from agent_desk.inputs.ch57x.iokit import request_listen_access

    terminal = create_driver()
    service = create_driver(request_access=True)
    assert isinstance(terminal, Ch57xDriver) and isinstance(service, Ch57xDriver)
    assert terminal._request_access is None
    assert service._request_access is request_listen_access
