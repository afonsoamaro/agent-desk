# 0001. Read the macropad on macOS through IOKit and ctypes, inside the daemon

Status: accepted (checkpoint of FN-02).

## Context

The engine needs the pad's six controls as generic inputs. On macOS the pad is a keyboard, so there are two ways to read it without root, and one that does not work:

- Seizing the device (`kIOHIDOptionsTypeSeizeDevice`) returns `kIOReturnNotPrivileged` for a keyboard. Only root may do it. Not an option.
- The `hidapi` binding opens exclusively on macOS and does not expose the option, so it cannot read a keyboard interface at all.
- A **shared** open (`kIOHIDOptionsTypeNone`) works and delivers every value, but needs the Input Monitoring permission.

So the question is where the shared open lives: ctypes on IOKit and CoreFoundation inside the Python daemon, or a small Swift helper that streams events to the daemon as JSON lines.

## Decision

ctypes on IOKit, in the daemon process. One module (`inputs/ch57x/iokit.py`) touches IOKit and is imported on macOS only. The mapping, the debounce, the permission check and the hand-off to asyncio are plain Python behind a `HidBackend` Protocol, so they run and are tested on any OS.

## Measured on the owner's Mac (Apple Silicon, macOS 27.2, Python 3.14)

- No root. The manager opens in shared mode and the pad is read while it stays an ordinary keyboard.
- All six controls arrive and map to the generic inputs: keys `0x68`, `0x6E`, `0x6F` (F13, F19, F20), knob counter-clockwise `0x6B`, clockwise `0x6C`, press `0x6D` (F16, F17, F18), all on the keyboard usage page.
- From the device timestamp to delivery in the process: 0.2 to 2.2 ms over ten presses. The target was 50 ms.
- Each key press arrives twice, about 16 ms apart, then a release. A 30 ms debounce per input turns that into one event per tap and does not touch the knob, whose ticks are at least 55 ms apart.
- A held key repeats (release and press every 80 to 100 ms). The driver passes the repeats on; see Consequences.
- `IOHIDCheckAccess(kIOHIDRequestTypeListenEvent)` answers through ctypes, so the missing permission is detected before opening, with the app named in the message.

Not measured: the factory map (consumer usages), because the pad was already remapped and `ch57x-keyboard-tool` is not installed, so the order of the six consumer usages in the table comes from the issue and is unconfirmed. Running from a LaunchAgent was not tried.

## Alternative that lost: a Swift helper streaming JSON lines

- Packaging: a stranger who clones the repo would need a Swift toolchain, or we ship a signed binary per architecture. ctypes needs nothing beyond the Python the project already requires.
- The permission: Input Monitoring is granted per executable. With a helper, the helper holds it and the daemon has to launch it and survive it dying; with ctypes the daemon holds it, which is one grant and one process for the service installer to describe.
- Testability: a helper needs a process fake for every test. The Protocol seam gives the same coverage with a plain object.
- What it would have bought: isolation of a crash in IOKit callbacks. The callbacks do three integer reads and a call into Python, so the risk is small, and a failure to start already leaves the daemon running.

## Consequences

- The Input Monitoring permission belongs to the app that runs the daemon: a terminal today, the Python interpreter under a LaunchAgent later. FN-15 must tell the user which one to authorize.
- A pad that is not remapped also types into the focused app. The driver cannot prevent that; the remap (FN-09) does.
- A held key produces repeated inputs. The driver does not suppress them (a repeat is indistinguishable from a deliberate second press at this layer). Whether a repeat can reach the next request in the queue right after a decision is a question for the view host, tracked there and not in this driver.
- ctypes callbacks must be kept referenced for the life of the manager, and every foreign function needs its `argtypes` and `restype` declared; both are done in `iokit.py` and a smoke test starts and stops the manager.
