"""IOKit through ctypes: the macOS `HidBackend` for the CH57x pad. Imported on macOS only.

The manager is opened with `kIOHIDOptionsTypeNone`, a shared open: the pad is read without being
captured, so no root is needed and the keys keep reaching other apps (hence the remap). The
other option, seizing the device, is never used. Callbacks run on a run loop owned by one thread
of this module and are handed to the driver as plain Python values.
"""

import ctypes
import ctypes.util
import sys
import threading
from collections.abc import Callable
from typing import Any

from agent_desk.inputs.ch57x.driver import Access, ValueHandler

if sys.platform != "darwin":
    raise ImportError("the IOKit backend only exists on macOS")

VENDOR_ID = 0x1189
PRODUCT_ID = 0x8890
OPEN_SHARED = 0  # kIOHIDOptionsTypeNone
LISTEN_EVENT = 1  # kIOHIDRequestTypeListenEvent
_UTF8 = 0x08000100
_SINT32 = 3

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

_cf_release = _sig(_cf, "CFRelease", None, _vp)
_cf_str = _sig(_cf, "CFStringCreateWithCString", _vp, _vp, ctypes.c_char_p, ctypes.c_uint32)
_cf_num = _sig(_cf, "CFNumberCreate", _vp, _vp, ctypes.c_int, _vp)
_cf_dict = _sig(_cf, "CFDictionaryCreateMutable", _vp, _vp, ctypes.c_long, _vp, _vp)
_cf_dict_set = _sig(_cf, "CFDictionarySetValue", None, _vp, _vp, _vp)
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


class IOKitBackend:
    """Reads the pad's HID values on a thread of its own, through one IOHIDManager."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._loop: int | None = None
        self._tick = _seconds_per_tick()
        self._devices = 0
        # The ctypes callbacks must outlive the manager: keep references.
        self._callbacks: list[object] = []

    def start(
        self,
        on_value: ValueHandler,
        on_attach: Callable[[], None],
        on_detach: Callable[[], None],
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
        on_attach: Callable[[], None],
        on_detach: Callable[[], None],
        opened: threading.Event,
        failure: list[int],
    ) -> None:
        def value_cb(_ctx: int, _result: int, _sender: int, value: int) -> None:
            element = _value_element(value)
            on_value(
                int(_element_page(element)),
                int(_element_usage(element)),
                int(_value_int(value)),
                _value_time(value) * self._tick,
            )

        def attach_cb(_ctx: int, _result: int, _sender: int, _device: int) -> None:
            self._devices += 1
            if self._devices == 1:  # the pad has three interfaces: one event, not three
                on_attach()

        def detach_cb(_ctx: int, _result: int, _sender: int, _device: int) -> None:
            self._devices = max(0, self._devices - 1)
            if self._devices == 0:
                on_detach()

        callbacks = (_value_cb(value_cb), _device_cb(attach_cb), _device_cb(detach_cb))
        self._callbacks = list(callbacks)
        manager = _mgr_create(None, 0)
        matching = _matching()
        _mgr_matching(manager, matching)
        _cf_release(matching)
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
