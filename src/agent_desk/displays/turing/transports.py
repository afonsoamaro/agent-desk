"""The only module that talks to the OS about the screen: raw USB on macOS, serial elsewhere.

On macOS the screen's serial port garbles frames whatever the pacing (Apple's CDC serial driver;
measured in the FN-14 spike), while bulk writes straight to the data interface render whole frames
right. So the macOS transport claims the CDC data interface (class 10) through libusb without
detaching Apple's driver, which needs no root, and the claim is exclusive: while it is held, the
OS refuses the serial port to every other process. The serial transport is the MIT source's
strategy and is used on every other platform.

Library errors never leave this module: each becomes a `LinkError` with fixed text.
"""

import contextlib
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Protocol

import serial
import usb.backend.libusb1
import usb.core
import usb.util

from agent_desk.core.devices import Identity
from agent_desk.displays.turing.link import LinkError, Transport
from agent_desk.displays.turing.ports import Present, pack_location

USB_PLATFORMS = frozenset({"darwin"})
CDC_DATA_CLASS = 10
BULK = 2
DIRECTION_IN = 0x80
USB_CHUNK = 16384  # 256 full-speed packets
USB_PACKET = 64
SERIAL_CHUNK = 2560
TIMEOUT = 2.0
BAUD = 115200

# --- raw USB --------------------------------------------------------------------------------


class EndpointLike(Protocol):
    bEndpointAddress: int
    bmAttributes: int

    def write(self, data: bytes, timeout: int) -> int: ...

    def read(self, size: int, timeout: int) -> Iterable[int]: ...


class InterfaceLike(Protocol):
    bInterfaceNumber: int
    bInterfaceClass: int

    def __iter__(self) -> Iterator[EndpointLike]: ...


class ConfigurationLike(Protocol):
    def __iter__(self) -> Iterator[InterfaceLike]: ...


class UsbDeviceLike(Protocol):
    @property
    def serial_number(self) -> str | None: ...
    @property
    def bus(self) -> int | None: ...
    @property
    def port_numbers(self) -> tuple[int, ...] | None: ...

    def get_active_configuration(self) -> ConfigurationLike: ...


class UsbApi(Protocol):
    def find(self, vendor_id: int, product_id: int) -> Iterable[UsbDeviceLike]: ...

    def claim(self, device: UsbDeviceLike, interface: int) -> None: ...

    def release(self, device: UsbDeviceLike, interface: int) -> None: ...

    def dispose(self, device: UsbDeviceLike) -> None: ...


class PyUsb:
    """pyusb itself. Never detaches a kernel driver: that needs root and is not needed."""

    def find(self, vendor_id: int, product_id: int) -> Iterable[UsbDeviceLike]:
        found: Iterable[UsbDeviceLike] = usb.core.find(
            find_all=True, idVendor=vendor_id, idProduct=product_id
        )
        return list(found)

    def claim(self, device: UsbDeviceLike, interface: int) -> None:
        usb.util.claim_interface(device, interface)

    def release(self, device: UsbDeviceLike, interface: int) -> None:
        usb.util.release_interface(device, interface)

    def dispose(self, device: UsbDeviceLike) -> None:
        usb.util.dispose_resources(device)


def libusb_available() -> bool:
    """Whether pyusb finds a libusb 1.0 backend (on macOS: `brew install libusb`)."""
    try:
        return usb.backend.libusb1.get_backend() is not None
    except Exception:
        return False


def _location(device: UsbDeviceLike) -> int | None:
    bus, ports = device.bus, device.port_numbers
    if bus is None or not ports:
        return None
    return pack_location(bus, ports)


def _same_screen(device: UsbDeviceLike, identity: Identity) -> bool:
    if device.serial_number != identity.serial:
        return False
    return identity.location is None or _location(device) == identity.location


class UsbTransport:
    """Bulk writes to the screen's CDC data interface, claimed without detaching the driver."""

    def __init__(
        self,
        api: UsbApi,
        device: UsbDeviceLike,
        interface: int,
        out: EndpointLike,
        into: EndpointLike | None,
        timeout: float,
    ) -> None:
        self.chunk_bytes = USB_CHUNK
        self.packet_bytes: int | None = USB_PACKET
        self._api = api
        self._device = device
        self._interface = interface
        self._out = out
        self._in = into
        self._timeout_ms = int(timeout * 1000)
        self._closed = False

    @classmethod
    def open(
        cls, identity: Identity, *, api: UsbApi | None = None, timeout: float = TIMEOUT
    ) -> UsbTransport:
        use = PyUsb() if api is None else api
        try:
            devices = [
                d
                for d in use.find(identity.vendor_id, identity.product_id)
                if _same_screen(d, identity)
            ]
        except (usb.core.USBError, ValueError) as exc:
            raise LinkError("turing display could not be listed over USB") from exc
        if len(devices) != 1:
            raise LinkError("turing display not found over USB")
        (device,) = devices
        try:
            data = next(
                i for i in device.get_active_configuration() if i.bInterfaceClass == CDC_DATA_CLASS
            )
        except (StopIteration, usb.core.USBError) as exc:
            raise LinkError("turing display has no data interface") from exc
        bulk = [e for e in data if e.bmAttributes & 3 == BULK]
        out = next((e for e in bulk if not e.bEndpointAddress & DIRECTION_IN), None)
        into = next((e for e in bulk if e.bEndpointAddress & DIRECTION_IN), None)
        if out is None:
            raise LinkError("turing display has no data interface")
        try:
            use.claim(device, data.bInterfaceNumber)
        except usb.core.USBError as exc:
            # refused while another process has the serial port open; the next poll retries
            with contextlib.suppress(Exception):
                use.dispose(device)
            raise LinkError("turing display busy") from exc
        return cls(use, device, data.bInterfaceNumber, out, into, timeout)

    def write(self, data: bytes) -> None:
        try:
            written = self._out.write(data, self._timeout_ms)
        except usb.core.USBError as exc:
            raise LinkError("turing display write failed") from exc
        if written != len(data):
            raise LinkError("turing display write failed")

    def read(self, size: int, timeout: float) -> bytes:
        if self._in is None:
            return b""
        try:
            return bytes(self._in.read(size, int(timeout * 1000)))
        except usb.core.USBTimeoutError:
            return b""
        except usb.core.USBError as exc:
            raise LinkError("turing display read failed") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):
            self._api.release(self._device, self._interface)
        with contextlib.suppress(Exception):
            self._api.dispose(self._device)


# --- serial port ----------------------------------------------------------------------------


class SerialLike(Protocol):
    port: str | None
    baudrate: int
    rtscts: bool
    timeout: float | None
    write_timeout: float | None
    exclusive: bool | None

    def open(self) -> None: ...

    def write(self, data: bytes) -> int | None: ...

    def flush(self) -> None: ...

    def read(self, size: int) -> bytes: ...

    def reset_input_buffer(self) -> None: ...

    def reset_output_buffer(self) -> None: ...

    def close(self) -> None: ...


class SerialTransport:
    """The MIT source's strategy: 115200, RTS/CTS, exclusive, whole-row chunks with a flush each."""

    def __init__(self, port: SerialLike) -> None:
        self.chunk_bytes = SERIAL_CHUNK
        self.packet_bytes: int | None = None
        self._port = port
        self._closed = False

    @classmethod
    def open(
        cls,
        device: str,
        *,
        factory: Callable[[], SerialLike] = serial.Serial,
        sleep: Callable[[float], None] = time.sleep,
    ) -> SerialTransport:
        port = factory()
        port.port = device
        port.baudrate = BAUD
        port.rtscts = True
        port.timeout = TIMEOUT
        port.write_timeout = TIMEOUT
        port.exclusive = True  # pyserial's lock: no other process interleaves bytes
        try:
            port.open()
            sleep(0.1)
            port.reset_input_buffer()
            port.reset_output_buffer()
        except (serial.SerialException, OSError, ValueError) as exc:
            with contextlib.suppress(Exception):
                port.close()
            raise LinkError("turing display could not be opened") from exc
        return cls(port)

    def write(self, data: bytes) -> None:
        try:
            self._port.write(data)
            self._port.flush()
        except (serial.SerialException, OSError) as exc:
            raise LinkError("turing display write failed") from exc

    def read(self, size: int, timeout: float) -> bytes:
        try:
            self._port.timeout = timeout
            return self._port.read(size)
        except (serial.SerialException, OSError) as exc:
            raise LinkError("turing display read failed") from exc

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            with contextlib.suppress(Exception):
                self._port.close()


def open_transport(
    present: Present,
    platform: str,
    *,
    usb_open: Callable[[Identity], Transport] = UsbTransport.open,
    serial_open: Callable[[str], Transport] = SerialTransport.open,
) -> Transport:
    """Raw USB where the serial path is known to garble frames, the serial port elsewhere.

    Never falls back from one to the other: on macOS a garbled frame would still count as one
    the screen accepted.
    """
    if platform in USB_PLATFORMS:
        return usb_open(present.identity)
    return serial_open(present.device)
