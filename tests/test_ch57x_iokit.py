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
    backend.start(lambda *_: None, lambda: None, lambda: None)
    assert threading.active_count() == before + 1
    backend.stop()
    backend.stop()  # safe twice
    assert threading.active_count() == before


def test_the_module_never_asks_to_seize_the_device() -> None:
    source = (Path(__file__).parent.parent / "src/agent_desk/inputs/ch57x/iokit.py").read_text()
    assert "Seize" not in source and "OPEN_SHARED = 0" in source
    assert "hid." not in source and "import hid" not in source
