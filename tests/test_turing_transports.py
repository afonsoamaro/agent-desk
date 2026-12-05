"""The two transports against fake pyusb and pyserial objects: nothing real is opened."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

import pytest
import serial
import usb.core

from agent_desk.core.devices import Identity
from agent_desk.displays.turing.link import LinkError
from agent_desk.displays.turing.ports import PRODUCT_ID, SERIAL, VENDOR_ID, Present
from agent_desk.displays.turing.transports import (
    BAUD,
    SERIAL_CHUNK,
    USB_CHUNK,
    SerialTransport,
    UsbDeviceLike,
    UsbTransport,
    open_transport,
)
from tests.turing_helpers import FakeTransport

# --- fake pyusb ------------------------------------------------------------------------------


@dataclass
class Endpoint:
    bEndpointAddress: int
    bmAttributes: int = 2
    writes: list[bytes] = field(default_factory=list)
    reply: bytes = b""
    error: Exception | None = None
    short: bool = False

    def write(self, data: bytes, timeout: int) -> int:
        if self.error is not None:
            raise self.error
        self.writes.append(bytes(data))
        return len(data) - 1 if self.short else len(data)

    def read(self, size: int, timeout: int) -> Iterable[int]:
        if self.error is not None:
            raise self.error
        if not self.reply:
            raise usb.core.USBTimeoutError("timeout")
        return list(self.reply[:size])


@dataclass
class Interface:
    bInterfaceNumber: int
    bInterfaceClass: int
    endpoints: list[Endpoint]

    def __iter__(self) -> Iterator[Endpoint]:
        return iter(self.endpoints)


@dataclass
class Configuration:
    interfaces: list[Interface]

    def __iter__(self) -> Iterator[Interface]:
        return iter(self.interfaces)


@dataclass
class Device:
    serial_number: str | None = SERIAL
    bus: int | None = 20
    port_numbers: tuple[int, ...] | None = (2, 1)
    detached: list[int] = field(default_factory=list)
    comm: Interface = field(
        default_factory=lambda: Interface(0, 2, [Endpoint(0x82, bmAttributes=3)])
    )
    data: Interface = field(
        default_factory=lambda: Interface(1, 10, [Endpoint(0x03), Endpoint(0x84)])
    )

    def get_active_configuration(self) -> Configuration:
        return Configuration([self.comm, self.data])

    def detach_kernel_driver(self, interface: int) -> None:
        self.detached.append(interface)

    @property
    def out(self) -> Endpoint:
        return self.data.endpoints[0]

    @property
    def into(self) -> Endpoint:
        return self.data.endpoints[1]


@dataclass
class Api:
    devices: list[Device]
    claimed: list[tuple[int, int]] = field(default_factory=list)
    released: list[tuple[int, int]] = field(default_factory=list)
    disposed: list[int] = field(default_factory=list)
    claim_error: Exception | None = None
    find_error: Exception | None = None
    asked: list[tuple[int, int]] = field(default_factory=list)

    def find(self, vendor_id: int, product_id: int) -> Iterable[UsbDeviceLike]:
        self.asked.append((vendor_id, product_id))
        if self.find_error is not None:
            raise self.find_error
        return list(self.devices)

    def claim(self, device: UsbDeviceLike, interface: int) -> None:
        if self.claim_error is not None:
            raise self.claim_error
        self.claimed.append((id(device), interface))

    def release(self, device: UsbDeviceLike, interface: int) -> None:
        self.released.append((id(device), interface))

    def dispose(self, device: UsbDeviceLike) -> None:
        self.disposed.append(id(device))


SCREEN = Identity(VENDOR_ID, PRODUCT_ID, SERIAL)


def test_usb_claims_the_data_interface_and_never_detaches_the_driver() -> None:
    device = Device()
    api = Api([device])
    transport = UsbTransport.open(SCREEN, api=api)
    assert api.asked == [(VENDOR_ID, PRODUCT_ID)]
    assert api.claimed == [(id(device), 1)]  # paired: the claim is made...
    assert device.detached == []  # ...and the kernel driver is left alone
    assert (transport.chunk_bytes, transport.packet_bytes) == (USB_CHUNK, 64)


def test_usb_picks_the_screen_by_serial_and_location() -> None:
    other_model = Device(serial_number="USB5INCH")
    at_one = Device(port_numbers=(1,))
    at_two = Device(port_numbers=(2, 1))
    api = Api([other_model, at_one, at_two])
    transport = UsbTransport.open(Identity(VENDOR_ID, PRODUCT_ID, SERIAL, 0x14210000), api=api)
    transport.write(b"abc")
    assert at_two.out.writes == [b"abc"]
    assert at_one.out.writes == [] and other_model.out.writes == []


def test_usb_without_a_location_refuses_two_identical_screens() -> None:
    api = Api([Device(port_numbers=(1,)), Device(port_numbers=(2,))])
    with pytest.raises(LinkError, match="not found"):
        UsbTransport.open(SCREEN, api=api)
    assert api.claimed == []


def test_usb_with_no_screen_is_a_link_error() -> None:
    with pytest.raises(LinkError):
        UsbTransport.open(SCREEN, api=Api([Device(serial_number="USB5INCH")]))


def test_usb_writes_to_the_out_endpoint_and_reads_the_in_endpoint() -> None:
    device = Device()
    device.into.reply = b"\x45\x45"
    transport = UsbTransport.open(SCREEN, api=Api([device]))
    transport.write(b"\x01\x02")
    assert device.out.writes == [b"\x01\x02"]
    assert transport.read(6, 0.5) == b"\x45\x45"


def test_usb_read_timeout_is_an_empty_reply() -> None:
    transport = UsbTransport.open(SCREEN, api=Api([Device()]))
    assert transport.read(6, 0.5) == b""


def test_a_busy_claim_is_a_fixed_link_error() -> None:
    api = Api([Device()], claim_error=usb.core.USBError("Access denied (insufficient permissions)"))
    with pytest.raises(LinkError) as caught:
        UsbTransport.open(SCREEN, api=api)
    assert str(caught.value) == "turing display busy"
    assert len(api.disposed) == 1


@pytest.mark.parametrize("error", [usb.core.USBError("boom"), ValueError("No backend available")])
def test_a_listing_error_is_a_link_error(error: Exception) -> None:
    with pytest.raises(LinkError):
        UsbTransport.open(SCREEN, api=Api([], find_error=error))


def test_a_device_without_a_data_interface_is_refused() -> None:
    device = Device()
    device.data = Interface(1, 3, [Endpoint(0x03)])
    with pytest.raises(LinkError):
        UsbTransport.open(SCREEN, api=Api([device]))


def test_usb_write_errors_and_short_writes_are_link_errors() -> None:
    device = Device()
    transport = UsbTransport.open(SCREEN, api=Api([device]))
    device.out.short = True
    with pytest.raises(LinkError):
        transport.write(b"abcd")
    device.out.short = False
    device.out.error = usb.core.USBError("pipe")
    with pytest.raises(LinkError) as caught:
        transport.write(b"abcd")
    assert str(caught.value) == "turing display write failed"


def test_usb_close_releases_once() -> None:
    device = Device()
    api = Api([device])
    transport = UsbTransport.open(SCREEN, api=api)
    transport.close()
    transport.close()
    assert api.released == [(id(device), 1)]
    assert api.disposed == [id(device)]


# --- fake pyserial ---------------------------------------------------------------------------


class Port:
    def __init__(self, error: Exception | None = None) -> None:
        self.port: str | None = None
        self.baudrate = 0
        self.rtscts = False
        self.timeout: float | None = None
        self.write_timeout: float | None = None
        self.exclusive: bool | None = None
        self.calls: list[str] = []
        self.written: list[bytes] = []
        self.error = error

    def open(self) -> None:
        self.calls.append("open")
        if self.error is not None:
            raise self.error

    def write(self, data: bytes) -> int | None:
        self.calls.append("write")
        self.written.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        self.calls.append("flush")

    def read(self, size: int) -> bytes:
        return b""

    def reset_input_buffer(self) -> None:
        self.calls.append("reset_input")

    def reset_output_buffer(self) -> None:
        self.calls.append("reset_output")

    def close(self) -> None:
        self.calls.append("close")


def test_serial_opens_with_the_mit_settings_exclusively() -> None:
    port = Port()
    slept: list[float] = []
    transport = SerialTransport.open("/dev/ttyACM0", factory=lambda: port, sleep=slept.append)
    assert (port.port, port.baudrate, port.rtscts, port.exclusive) == (
        "/dev/ttyACM0",
        BAUD,
        True,
        True,
    )
    assert port.calls == ["open", "reset_input", "reset_output"]
    assert slept == [0.1]
    assert (transport.chunk_bytes, transport.packet_bytes) == (SERIAL_CHUNK, None)


def test_serial_flushes_after_each_write() -> None:
    port = Port()
    transport = SerialTransport.open("/dev/ttyACM0", factory=lambda: port, sleep=lambda _: None)
    transport.write(b"a")
    transport.write(b"b")
    assert port.calls[-4:] == ["write", "flush", "write", "flush"]


def test_a_serial_open_error_is_a_link_error_and_closes() -> None:
    port = Port(serial.SerialException("could not exclusively lock port"))
    with pytest.raises(LinkError):
        SerialTransport.open("/dev/ttyACM0", factory=lambda: port, sleep=lambda _: None)
    assert port.calls[-1] == "close"


# --- the choice ------------------------------------------------------------------------------

PRESENT = Present(SCREEN, "screen", "/dev/cu.usbmodem1")


@pytest.mark.parametrize(("platform", "expected"), [("darwin", "usb"), ("linux", "serial")])
def test_macos_uses_raw_usb_and_others_the_serial_port(platform: str, expected: str) -> None:
    used: list[str] = []

    def usb_open(identity: Identity) -> FakeTransport:
        used.append("usb")
        assert identity == SCREEN
        return FakeTransport()

    def serial_open(device: str) -> FakeTransport:
        used.append("serial")
        assert device == "/dev/cu.usbmodem1"
        return FakeTransport()

    open_transport(PRESENT, platform, usb_open=usb_open, serial_open=serial_open)
    assert used == [expected]


def test_macos_never_falls_back_to_the_serial_port() -> None:
    used: list[str] = []

    def usb_open(identity: Identity) -> FakeTransport:
        raise LinkError("turing display busy")

    def serial_open(device: str) -> FakeTransport:
        used.append("serial")
        return FakeTransport()

    with pytest.raises(LinkError):
        open_transport(PRESENT, "darwin", usb_open=usb_open, serial_open=serial_open)
    assert used == []
