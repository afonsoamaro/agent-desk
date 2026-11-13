import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="IOKit only exists on macOS")


def test_the_access_check_answers_with_an_access_value() -> None:
    from agent_desk.inputs.ch57x.driver import Access
    from agent_desk.inputs.ch57x.iokit import check_listen_access

    assert isinstance(check_listen_access(), Access)


def test_the_manager_starts_and_stops_without_a_pad_and_without_leaking_its_thread() -> None:
    import threading

    from agent_desk.inputs.ch57x.driver import Access
    from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

    if check_listen_access() is not Access.GRANTED:
        pytest.skip("Input Monitoring is not granted to this process")
    before = threading.active_count()
    backend = IOKitBackend()
    backend.start(lambda *_: None, lambda _device: None, lambda _device_id: None)
    assert threading.active_count() == before + 1
    backend.stop()
    backend.stop()  # safe twice
    assert threading.active_count() == before


def test_the_module_never_asks_to_seize_the_device() -> None:
    source = (Path(__file__).parent.parent / "src/agent_desk/inputs/ch57x/iokit.py").read_text()
    assert "Seize" not in source and "OPEN_SHARED = 0" in source
    assert "hid." not in source and "import hid" not in source


def test_enumerate_opens_nothing_and_lists_each_pad_once() -> None:
    import threading

    from agent_desk.inputs.ch57x.iokit import IOKitBackend

    before = threading.active_count()
    found = IOKitBackend().enumerate()
    assert threading.active_count() == before
    ids = [d.identity for d in found]
    assert len(ids) == len(set(ids))  # three interfaces of one pad are one entry
    assert all(i.id_text() == "1189:8890" for i in ids)


def test_the_interfaces_of_one_pad_are_one_device_until_the_last_goes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_desk.core.devices import DeviceInfo, Identity
    from agent_desk.inputs.ch57x import iokit

    pad_a = Identity(0x1189, 0x8890, location=0x01100000)
    pad_b = Identity(0x1189, 0x8890, location=0x00100000)
    seen = {10: pad_a, 11: pad_a, 12: pad_a, 20: pad_b}
    monkeypatch.setattr(iokit, "_describe", lambda interface: (seen[interface], None))
    interfaces = iokit._Interfaces()
    assert interfaces.attach(10) == DeviceInfo(10, pad_a)
    assert interfaces.attach(11) is None and interfaces.attach(12) is None
    assert interfaces.attach(20) == DeviceInfo(20, pad_b)  # an identical pad elsewhere
    assert [interfaces.device_of(i) for i in (10, 11, 12, 20, 99)] == [10, 10, 10, 20, None]
    assert interfaces.detach(10) is None and interfaces.detach(11) is None
    assert interfaces.detach(12) == 10  # the last interface: the pad is gone
    assert interfaces.detach(12) is None  # twice is harmless
    assert interfaces.attach(11) == DeviceInfo(11, pad_a)  # plugged in again: a new id
