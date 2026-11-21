# Data providers

A data provider supplies the numbers a view draws: the usage view's (`usage`) and the quota indicator's (`quota`). agent-desk ships one of each: `transcripts`, which reads Claude Code's local session transcripts, and `statusline`, which takes the reports `agent-desk statusline` pushes over the socket. A plugin can replace either, without touching the views.

Providers only supply numbers to draw. They can never approve, deny or defer a request: that is what decision sources do, in their own entry-point group and with their own contract.

## The contract

```python
from agent_desk.core.providers import DataProvider, ProviderKind


class DataProvider[T](Protocol):
    def read(self, now: datetime.datetime) -> T | None: ...
    def close(self) -> None: ...


type ProviderFactory = Callable[[ProviderKind, Mapping[str, object]], DataProvider[object] | None]
```

- `read(now)` returns the whole current value, not a delta, or `None` when there is nothing yet. `now` is an aware UTC datetime.
- `close()` releases what the provider holds. It is called once, when the daemon stops.
- The factory gets the kind the daemon needs and the plugin's own `[plugins.<name>]` table from the config, and returns a provider, or `None` when it does not supply that kind.

## Kinds

| Kind | `read` returns | Validated by |
|---|---|---|
| `usage` | `agent_desk.core.usage.UsageData`: today and this week, per project and in total, and when it was read | `agent_desk.core.usage.check_usage` |
| `quota` | `agent_desk.core.quota.QuotaReading`: the session window and the week (`Window(used, resets_at)` or `None` each) and `as_of`, when the numbers were current | `agent_desk.core.quota.check_quota` |

A `QuotaReading` carries percent **already used**, 0 to 100 (a float is fine; the screen rounds down). `resets_at` and `as_of` are seconds since the epoch. Return the time the numbers were true, not the time of the call: the daemon shows "no data" for a reading older than `quota.stale_seconds`, one dated more than a minute ahead of its clock (the validator drops it), and a window whose `resets_at` has passed.

## What the daemon guarantees, and what it checks

- `read` runs on a worker thread, never on the event loop, never twice at once, and at most once per refresh interval (`usage.refresh_seconds`, 60 by default, for `usage`; every 15 seconds for `quota`).
- A read has a timeout. A read still running at the next tick makes that tick skip, so a slow provider costs one thread, never more.
- Every value goes through the kind's validator before any view sees it: exact types, counts within bounds, names of at most 256 characters, a finite cost, an aware `read_at` (`usage`); finite percentages from 0 to 100 and sane times (`quota`). A value that fails it is dropped and the last good one is kept.
- Raising is allowed. The daemon keeps the last good value and logs one line with the exception's class name, never its message.
- Strings a provider returns (project names) are escaped on screen like every other outside text.

## Rules for a provider

- Never write to what you read, and never log content, paths, names, models or ids. Counts are fine.
- Return quickly when nothing changed: the daemon calls you every interval.
- Keep memory bounded by what you show, not by what you read.

## Configuration

```toml
[usage]
provider = "my-provider"     # the entry point's name; "transcripts" is the built-in, "none" switches the data off

[quota]
provider = "my-quota"        # "statusline" is the built-in, "none" switches the numbers off

[plugins.my-provider]        # handed to the factory as its settings
endpoint = "..."
```

Only the entry point the config names is imported: an installed plugin you did not name never runs. `[usage]` and `[quota]` are read when `agent-desk run` starts; a change needs a restart, except the price table (below), which applies at the next read. With a quota plugin configured, status line reports are ignored (one log line says so).

Secrets a plugin needs (an API key, a token) come from the plugin's own environment variable, never from the config file: the file is plain text in your home folder, and agent-desk neither reads nor stores credentials.

## A minimal provider

```python
import datetime
from collections.abc import Mapping

from agent_desk.core.providers import ProviderKind
from agent_desk.core.usage import EMPTY_PERIOD, UsageData


class EmptyUsage:
    def read(self, now: datetime.datetime) -> UsageData:
        return UsageData("ready", EMPTY_PERIOD, EMPTY_PERIOD, now)

    def close(self) -> None:
        pass


def create(kind: ProviderKind, settings: Mapping[str, object]) -> EmptyUsage | None:
    return EmptyUsage() if kind == "usage" else None
```

```toml
# pyproject.toml of the plugin
[project.entry-points."agent_desk.providers"]
empty-usage = "my_plugin:create"
```

A quota provider has the same shape:

```python
import datetime
import os
from collections.abc import Mapping

from agent_desk.core.providers import ProviderKind
from agent_desk.core.quota import QuotaReading, Window


class FixedQuota:
    def __init__(self, token: str | None) -> None:
        self._token = token  # from the plugin's own environment variable, never from the config

    def read(self, now: datetime.datetime) -> QuotaReading | None:
        if self._token is None:
            return None  # no data: the indicator shows "-"
        return QuotaReading(Window(25.0, None), Window(87.0, None), as_of=now.timestamp())

    def close(self) -> None:
        pass


def create(kind: ProviderKind, settings: Mapping[str, object]) -> FixedQuota | None:
    return FixedQuota(os.environ.get("MY_QUOTA_TOKEN")) if kind == "quota" else None
```
