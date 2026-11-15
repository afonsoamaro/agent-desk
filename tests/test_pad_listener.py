from agent_desk.inputs.ch57x.listen import PadListener
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE
from tests.ch57x_helpers import PAD, TWIN, FakeBackend

F13, F19 = 0x68, 0x6E
ARRAY_ELEMENT = 0xFFFFFFFF


def test_presses_arrive_in_order_with_their_device() -> None:
    backend = FakeBackend((PAD, TWIN))
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, F13, 1.0)
        backend.press(KEYBOARD_PAGE, F19, 1.1, device=TWIN)
        first, second = listener.next_press(1), listener.next_press(1)
    assert first is not None and second is not None
    assert (first.input, first.device, first.kind) == ("key1", PAD, "agent-desk")
    assert (second.input, second.device) == ("key2", TWIN)
    assert (first.page, first.usage, first.ts) == (KEYBOARD_PAGE, F13, 1.0)


def test_a_factory_press_is_classified_as_factory() -> None:
    backend = FakeBackend()
    with PadListener(backend) as listener:
        backend.press(CONSUMER_PAGE, 0xCD, 1.0)
        press = listener.next_press(1)
    assert press is not None and (press.input, press.kind) == ("key2", "factory")


def test_a_release_is_not_a_press() -> None:
    backend = FakeBackend()
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, F13, 1.0, value=0)
        assert listener.next_press(0.01) is None
        backend.press(KEYBOARD_PAGE, F13, 1.1)
        assert listener.next_press(1) is not None


def test_the_array_bookkeeping_the_pad_sends_with_every_press_is_ignored() -> None:
    # Measured on the pad: each press also reports usage 0 with value 1 and the array element.
    backend = FakeBackend()
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, ARRAY_ELEMENT, 1.0, value=F13)
        backend.press(KEYBOARD_PAGE, F13, 1.0)
        backend.press(KEYBOARD_PAGE, ARRAY_ELEMENT, 1.0, value=F13)
        backend.press(CONSUMER_PAGE, 0x00, 1.0)
        backend.press(KEYBOARD_PAGE, 0x01, 1.0)  # rollover error
        backend.press(KEYBOARD_PAGE, ARRAY_ELEMENT, 1.0, value=1)
        only = listener.next_press(1)
        assert only is not None and only.input == "key1"
        assert listener.next_press(0.01) is None


def test_a_doubled_report_within_30_ms_is_dropped_and_a_later_one_kept() -> None:
    backend = FakeBackend()
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, F13, 1.000)
        backend.press(KEYBOARD_PAGE, F13, 1.016)
        backend.press(KEYBOARD_PAGE, F13, 1.050)
        presses = [listener.next_press(0.05) for _ in range(3)]
    assert [p.ts for p in presses if p is not None] == [1.000, 1.050]


def test_an_unknown_usage_still_arrives() -> None:
    backend = FakeBackend()
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, 0x04, 1.0)  # the letter a: somebody else's map
        backend.press(KEYBOARD_PAGE, 0x04, 1.001)  # not debounced: no control to key it on
        first, second = listener.next_press(1), listener.next_press(1)
    assert first is not None and (first.input, first.kind) == (None, "unknown")
    assert second is not None


def test_a_value_from_a_device_not_seen_attaching_has_no_device() -> None:
    backend = FakeBackend(())
    with PadListener(backend) as listener:
        backend.press(KEYBOARD_PAGE, F13, 1.0)
        press = listener.next_press(1)
    assert press is not None and press.device is None


def test_devices_follow_attach_and_detach() -> None:
    backend = FakeBackend()
    with PadListener(backend) as listener:
        assert listener.devices() == [PAD]
        backend.plug(TWIN)
        assert listener.devices() == [PAD, TWIN]
        backend.unplug(PAD)
        assert listener.devices() == [TWIN]


def test_stop_twice_is_safe_and_stops_the_backend_once() -> None:
    backend = FakeBackend()
    listener = PadListener(backend)
    listener.start()
    listener.start()
    listener.stop()
    listener.stop()
    assert (backend.started, backend.stopped) == (1, 1)


def test_nothing_arrives_after_stop() -> None:
    backend = FakeBackend()
    listener = PadListener(backend)
    listener.start()
    listener.stop()
    backend.press(KEYBOARD_PAGE, F13, 1.0)  # a late callback from the backend's thread
    assert listener.next_press(0.01) is None
