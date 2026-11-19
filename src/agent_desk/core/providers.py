"""The data-provider contract: where a view's numbers come from.

A provider supplies one kind of data (`usage` here, `quota` in FN-18). The daemon calls `read`
on a worker thread, never on the event loop, never twice at once, at most once per the poller's
interval, and validates every value it returns against the kind's checker before any view sees
it. A provider is found by name: a built-in, or an entry point in `agent_desk.providers` whose
factory is given the kind the daemon needs and the plugin's own `[plugins.<name>]` table.

Providers only supply numbers to draw. They can never approve, deny or defer anything; that is
the decision sources' contract (FN-16), kept in a separate group on purpose.
"""

import datetime
from collections.abc import Callable, Mapping
from typing import Literal, Protocol

ProviderKind = Literal["usage", "quota"]
PROVIDER_GROUP = "agent_desk.providers"


class DataProvider[T](Protocol):
    """Supplies one kind of data to the views. `read` runs on a worker thread, never on the
    event loop, never twice at once, at most once per the poller's interval. It returns the whole
    current value (not a delta), or None when it has nothing yet. Raising is allowed: the poller
    logs a fixed line and keeps the last value. It must not log content, paths or names."""

    def read(self, now: datetime.datetime) -> T | None: ...

    def close(self) -> None: ...


type ProviderFactory = Callable[[ProviderKind, Mapping[str, object]], DataProvider[object] | None]
