"""Generic inputs: what a pad, a keyboard or a browser page can say to the engine.

A driver turns whatever its device sends into one of six `GenericInput` values and hands it to a
sink with a timestamp. The engine never sees a device: this is the only vocabulary it speaks.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

GenericInput = Literal["key1", "key2", "key3", "knob_press", "knob_cw", "knob_ccw"]


@dataclass(frozen=True, slots=True)
class InputEvent:
    input: GenericInput
    ts: float  # seconds, on the driver's monotonic clock


class InputSink(Protocol):
    """Where a driver delivers inputs (the view host)."""

    def input(self, event: InputEvent) -> None: ...


class InputDriver(Protocol):
    """A source of inputs. `start` begins delivering to `sink`; `stop` ends it and is safe to
    call twice. A driver that cannot read its device keeps running and says so itself."""

    name: str

    def start(self, sink: InputSink) -> None: ...

    def stop(self) -> None: ...
