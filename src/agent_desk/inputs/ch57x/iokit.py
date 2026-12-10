"""IOKit through ctypes: the macOS `HidBackend` for the CH57x pad. Imported on macOS only.

The manager is opened with `kIOHIDOptionsTypeNone`, a shared open: the pad is read without being
captured, so no root is needed and the keys keep reaching other apps (hence the remap, and
`block.py`). The other option, seizing the device, is never used. Callbacks run on a run loop
owned by one thread of this module and are handed to the driver as plain Python values.
"""

import ctypes
import ctypes.util
import sys
import threading
from typing import Any

from agent_desk.core.devices import DeviceInfo, Identity
from agent_desk.inputs.ch57x.driver import Access, AttachHandler, DetachHandler, ValueHandler
from agent_desk.inputs.ch57x.usages import PRODUCT_ID as PRODUCT_ID
from agent_desk.inputs.ch57x.usages import VENDOR_ID as VENDOR_ID

if sys.platform != "darwin":
    raise ImportError("the IOKit backend only exists on macOS")

OPEN_SHARED = 0  # kIOHIDOptionsTypeNone
LISTEN_EVENT = 1  # kIOHIDRequestTypeListenEvent
_UTF8 = 0x08000100
_SINT32 = 3
_SINT64 = 4
_TEXT_LIMIT = 512

_iokit = ctypes.CDLL(ctypes.util.find_library("IOKit") or "IOKit")
_cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation") or "CoreFoundation")
_libc = ctypes.CDLL(None)

_vp = ctypes.c_void_p
_value_cb = ctypes.CFUNCTYPE(None, _vp, ctypes.c_int32, _vp, _vp)  # context, result, sender, value
_device_cb = ctypes.CFUNCTYPE(
    None, _vp, ctypes.c_int32, _vp, _vp
)  # context, result, sender, device


def _sig(lib: ctypes.CDLL, name: str, restype: Any, *argtypes: Any) -> Any:
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = restype, list(argtypes)
    return fn


_check_access = _sig(_iokit, "IOHIDCheckAccess", ctypes.c_int, ctypes.c_int)
_request_access = _sig(_iokit, "IOHIDRequestAccess", ctypes.c_bool, ctypes.c_int)
_mgr_create = _sig(_iokit, "IOHIDManagerCreate", _vp, _vp, ctypes.c_uint32)
_mgr_matching = _sig(_iokit, "IOHIDManagerSetDeviceMatching", None, _vp, _vp)
_mgr_on_value = _sig(_iokit, "IOHIDManagerRegisterInputValueCallback", None, _vp, _value_cb, _vp)
_mgr_on_attach = _sig(
    _iokit, "IOHIDManagerRegisterDeviceMatchingCallback", None, _vp, _device_cb, _vp
)
_mgr_on_detach = _sig(
    _iokit, "IOHIDManagerRegisterDeviceRemovalCallback", None, _vp, _device_cb, _vp
)
_mgr_schedule = _sig(_iokit, "IOHIDManagerScheduleWithRunLoop", None, _vp, _vp, _vp)
_mgr_unschedule = _sig(_iokit, "IOHIDManagerUnscheduleFromRunLoop", None, _vp, _vp, _vp)
_mgr_open = _sig(_iokit, "IOHIDManagerOpen", ctypes.c_int32, _vp, ctypes.c_uint32)
_mgr_close = _sig(_iokit, "IOHIDManagerClose", ctypes.c_int32, _vp, ctypes.c_uint32)
_value_element = _sig(_iokit, "IOHIDValueGetElement", _vp, _vp)
_value_int = _sig(_iokit, "IOHIDValueGetIntegerValue", ctypes.c_long, _vp)
_value_time = _sig(_iokit, "IOHIDValueGetTimeStamp", ctypes.c_uint64, _vp)
_element_page = _sig(_iokit, "IOHIDElementGetUsagePage", ctypes.c_uint32, _vp)
_element_usage = _sig(_iokit, "IOHIDElementGetUsage", ctypes.c_uint32, _vp)
_element_device = _sig(_iokit, "IOHIDElementGetDevice", _vp, _vp)
_device_property = _sig(_iokit, "IOHIDDeviceGetProperty", _vp, _vp, _vp)
_mgr_devices = _sig(_iokit, "IOHIDManagerCopyDevices", _vp, _vp)

_cf_release = _sig(_cf, "CFRelease", None, _vp)
_cf_str = _sig(_cf, "CFStringCreateWithCString", _vp, _vp, ctypes.c_char_p, ctypes.c_uint32)
_cf_num = _sig(_cf, "CFNumberCreate", _vp, _vp, ctypes.c_int, _vp)
_cf_dict = _sig(_cf, "CFDictionaryCreateMutable", _vp, _vp, ctypes.c_long, _vp, _vp)
_cf_dict_set = _sig(_cf, "CFDictionarySetValue", None, _vp, _vp, _vp)
_cf_type = _sig(_cf, "CFGetTypeID", ctypes.c_ulong, _vp)
_cf_number_type = _sig(_cf, "CFNumberGetTypeID", ctypes.c_ulong)()
_cf_string_type = _sig(_cf, "CFStringGetTypeID", ctypes.c_ulong)()
_cf_num_get = _sig(_cf, "CFNumberGetValue", ctypes.c_bool, _vp, ctypes.c_int, _vp)
_cf_str_get = _sig(
    _cf, "CFStringGetCString", ctypes.c_bool, _vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32
)
_cf_set_count = _sig(_cf, "CFSetGetCount", ctypes.c_long, _vp)
_cf_set_values = _sig(_cf, "CFSetGetValues", None, _vp, _vp)
_loop_current = _sig(_cf, "CFRunLoopGetCurrent", _vp)
_loop_run = _sig(_cf, "CFRunLoopRun", None)
_loop_stop = _sig(_cf, "CFRunLoopStop", None, _vp)
_KEY_CALLBACKS = ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryKeyCallBacks")
_VALUE_CALLBACKS = ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryValueCallBacks")
_DEFAULT_MODE = _vp.in_dll(_cf, "kCFRunLoopDefaultMode")


class _Timebase(ctypes.Structure):
    _fields_ = (("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32))


def _seconds_per_tick() -> float:
    info = _Timebase()
    _libc.mach_timebase_info(ctypes.byref(info))
    return float(info.numer) / float(info.denom) / 1e9


def check_listen_access() -> Access:
    """Whether this process may read input devices (the Input Monitoring permission)."""
    return {0: Access.GRANTED, 1: Access.DENIED}.get(_check_access(LISTEN_EVENT), Access.UNKNOWN)


def request_listen_access() -> bool:
    """Ask the system for Input Monitoring once. True only when it was granted; either way the
    binary is now listed under Privacy & Security > Input Monitoring."""
    return bool(_request_access(LISTEN_EVENT))


def _matching() -> int:
    """`{VendorID: 0x1189, ProductID: 0x8890}` as a CFDictionary. The caller releases it."""
    d = _cf_dict(None, 2, ctypes.byref(_KEY_CALLBACKS), ctypes.byref(_VALUE_CALLBACKS))
    for key, number in ((b"VendorID", VENDOR_ID), (b"ProductID", PRODUCT_ID)):
        k = _cf_str(None, key, _UTF8)
        n = _cf_num(None, _SINT32, ctypes.byref(ctypes.c_int32(number)))
        _cf_dict_set(d, k, n)
        _cf_release(k)
        _cf_release(n)
    return int(d)


def _property(device: int, name: bytes) -> int | str | None:
    """A device property as an int or a str (cut at 511 bytes); None when absent or other."""
    key = _cf_str(None, name, _UTF8)
    ref = _device_property(device, key)  # "Get": not ours to release
    _cf_release(key)
    if not ref:
        return None
    kind = _cf_type(ref)
    if kind == _cf_number_type:
        number = ctypes.c_int64()
        return int(number.value) if _cf_num_get(ref, _SINT64, ctypes.byref(number)) else None
    if kind == _cf_string_type:
        buffer = ctypes.create_string_buffer(_TEXT_LIMIT)
        if _cf_str_get(ref, buffer, _TEXT_LIMIT, _UTF8):
            return buffer.value.decode("utf-8", "replace")
    return None


def _describe(device: int) -> tuple[Identity, str | None]:
    """What a HID interface says about the device it belongs to. No path, no registry id."""
    vendor, product = _property(device, b"VendorID"), _property(device, b"ProductID")
    serial, location = _property(device, b"SerialNumber"), _property(device, b"LocationID")
    name = _property(device, b"Product")
    identity = Identity(
        vendor if isinstance(vendor, int) else VENDOR_ID,
        product if isinstance(product, int) else PRODUCT_ID,
        serial if isinstance(serial, str) and serial else None,
        location if isinstance(location, int) and location >= 0 else None,
    )
    return identity, name if isinstance(name, str) and name else None


class _Interfaces:
    """Collapses a pad's HID interfaces into one device.

    Interfaces with the same identity (same vendor, product, serial and location: one pad) share
    the id of the first one seen. A pad appears with its first interface and disappears with its
    last.
    """

    def __init__(self) -> None:
        self._owner: dict[int, int] = {}  # interface -> device id
        self._ids: dict[Identity, int] = {}
        self._count: dict[int, int] = {}

    def attach(self, interface: int) -> DeviceInfo | None:
        identity, name = _describe(interface)
        device_id = self._ids.get(identity)
        fresh = device_id is None
        if device_id is None:
            device_id = self._ids[identity] = interface
        self._owner[interface] = device_id
        self._count[device_id] = self._count.get(device_id, 0) + 1
        return DeviceInfo(device_id, identity, name) if fresh else None

    def detach(self, interface: int) -> int | None:
        device_id = self._owner.pop(interface, None)
        if device_id is None:
            return None
        self._count[device_id] -= 1
        if self._count[device_id] > 0:
            return None
        del self._count[device_id]
        self._ids = {i: d for i, d in self._ids.items() if d != device_id}
        return device_id

    def device_of(self, interface: int) -> int | None:
        return self._owner.get(interface)


def _new_manager() -> int:
    manager = _mgr_create(None, 0)
    matching = _matching()
    _mgr_matching(manager, matching)
    _cf_release(matching)
    return int(manager)


class IOKitBackend:
    """Reads the pads' HID values on a thread of its own, through one IOHIDManager."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._loop: int | None = None
        self._tick = _seconds_per_tick()
        # The ctypes callbacks must outlive the manager: keep references.
        self._callbacks: list[object] = []

    def enumerate(self) -> list[DeviceInfo]:
        """The pads connected now, one entry per pad. Opens nothing and reads no input."""
        manager = _new_manager()
        try:
            devices = _mgr_devices(manager)
            if not devices:
                return []
            try:
                count = _cf_set_count(devices)
                items = (_vp * count)()
                _cf_set_values(devices, items)
                interfaces = _Interfaces()
                found = [interfaces.attach(int(i)) for i in items if i]
                return [d for d in found if d is not None]
            finally:
                _cf_release(devices)
        finally:
            _cf_release(manager)

    def start(
        self,
        on_value: ValueHandler,
        on_attach: AttachHandler,
        on_detach: DetachHandler,
    ) -> None:
        opened = threading.Event()
        failure: list[int] = []
        self._thread = threading.Thread(
            target=self._run, args=(on_value, on_attach, on_detach, opened, failure), daemon=True
        )
        self._thread.start()
        opened.wait()
        if failure:
            self._thread.join()
            self._thread = None
            raise OSError(f"IOHIDManagerOpen failed: 0x{failure[0] & 0xFFFFFFFF:08x}")

    def stop(self) -> None:
        thread, loop = self._thread, self._loop
        if thread is None:
            return
        self._thread = None
        if loop is not None:
            _loop_stop(loop)
        thread.join(timeout=2.0)

    def _run(
        self,
        on_value: ValueHandler,
        on_attach: AttachHandler,
        on_detach: DetachHandler,
        opened: threading.Event,
        failure: list[int],
    ) -> None:
        interfaces = _Interfaces()

        def value_cb(_ctx: int, _result: int, sender: int, value: int) -> None:
            element = _value_element(value)
            # The sender is the interface the value came from (measured in the FN-08 spike); the
            # element's device is the same pointer and covers a sender that is missing.
            device_id = interfaces.device_of(int(sender or 0)) or interfaces.device_of(
                int(_element_device(element) or 0)
            )
            if device_id is None:
                return
            on_value(
                device_id,
                int(_element_page(element)),
                int(_element_usage(element)),
                int(_value_int(value)),
                _value_time(value) * self._tick,
            )

        def attach_cb(_ctx: int, _result: int, _sender: int, device: int) -> None:
            info = interfaces.attach(int(device))
            if info is not None:  # the pad has three interfaces: one event, not three
                on_attach(info)

        def detach_cb(_ctx: int, _result: int, _sender: int, device: int) -> None:
            gone = interfaces.detach(int(device))
            if gone is not None:
                on_detach(gone)

        callbacks = (_value_cb(value_cb), _device_cb(attach_cb), _device_cb(detach_cb))
        self._callbacks = list(callbacks)
        manager = _new_manager()
        _mgr_on_value(manager, callbacks[0], None)
        _mgr_on_attach(manager, callbacks[1], None)
        _mgr_on_detach(manager, callbacks[2], None)
        loop = _loop_current()
        _mgr_schedule(manager, loop, _DEFAULT_MODE)
        status = _mgr_open(manager, OPEN_SHARED)
        if status != 0:
            failure.append(status)
            opened.set()
            _mgr_unschedule(manager, loop, _DEFAULT_MODE)
            _cf_release(manager)
            return
        self._loop = int(loop)
        opened.set()
        try:
            _loop_run()
        finally:
            _mgr_close(manager, 0)
            _mgr_unschedule(manager, loop, _DEFAULT_MODE)
            _cf_release(manager)
            self._loop = None
