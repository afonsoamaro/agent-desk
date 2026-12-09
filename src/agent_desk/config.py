"""The config file: which devices to use, how the pad is remapped, and settings for later issues.

`~/.config/agent-desk/config.toml` (or `AGENT_DESK_CONFIG`) is read with `tomllib` and written
with `tomli-w`. It decides which device is listened to and what each control means, so it is
trusted input and checked like it: a regular file (never a link), owned by the user, writable by
nobody else, at most 1 MiB. Written atomically with mode 0600.

The schema is small and hand-checked. An unknown key anywhere is an error naming the key: a typo
in a file that controls inputs must not pass silently. Later issues add their own tables
(`[sources]`, `[usage]`, `[quota]`) here, with their own checks.

`ConfigStore` keeps the last valid config. The daemon polls it once a second; an edit that does
not validate leaves the running config as it was and says why once.
"""

import contextlib
import logging
import math
import os
import re
import stat
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args

import tomli_w

from agent_desk.core.devices import Identity, Role
from agent_desk.core.inputs import GenericInput
from agent_desk.core.reserved import CORNERS, LANDSCAPE, Reserved, fits
from agent_desk.core.sources import NAME_PATTERN, SourceLimits
from agent_desk.core.usage import Rates
from agent_desk.i18n import LOCALES, t
from agent_desk.safe_text import visible

MAX_FILE = 1024 * 1024
MAX_PLUGINS = 64 * 1024
MAX_SERIAL = 256
MAX_LOCATION = 0xFFFFFFFF
ROTATIONS = (0, 90, 180, 270)
INPUTS: tuple[GenericInput, ...] = get_args(GenericInput)
ROLES: tuple[Role, ...] = get_args(Role)
_TOP = ("locale", "devices", "display", "bindings", "views", "usage", "quota", "sources", "plugins")
_USAGE = ("provider", "refresh_seconds", "week_start", "transcripts_dir", "prices")
_RATES = ("input", "output", "cache_read", "cache_write")
_MODEL_KEY = re.compile(r"[a-z0-9][a-z0-9.\-]{0,127}")
_PROVIDER_NAME = re.compile(r"[a-z0-9][a-z0-9_.\-]{0,63}")
MAX_RATE = 10000
REFRESH = (60, 3600)
_QUOTA = ("provider", "stale_seconds")
_SOURCES = ("decide", "observe")
_SOURCE_NAME = re.compile(NAME_PATTERN)
STALE = (60, 86400)
WeekStart = Literal["monday", "sunday"]
_DEVICE = ("id", "serial", "location")
_OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH

_log = logging.getLogger("agent_desk.config")


class ConfigError(Exception):
    """The file cannot be used. `code` is a catalog key suffix (`config.error.<code>`); `key` is
    the dotted key at fault, `line` the 1-based line of a syntax error."""

    def __init__(
        self, code: str, *, key: str | None = None, line: int | None = None, **params: str
    ) -> None:
        super().__init__(code)
        self.code = code
        self.key = key
        self.line = line
        self.params = params

    def __reduce__(self) -> tuple[Any, ...]:
        return (_rebuild, (self.code, self.key, self.line, self.params))

    @property
    def fingerprint(self) -> tuple[str, str | None, int | None]:
        return (self.code, self.key, self.line)

    def message(self, path: Path, loc: str | None = None) -> str:
        params: dict[str, object] = {
            "path": visible(str(path)),
            "name": visible(self.key or ""),
            "line": self.line or 0,
        }
        params.update({name: visible(value) for name, value in self.params.items()})
        if "expected" in params:
            params["expected"] = t(f"config.type.{params['expected']}", loc)
        return t(f"config.error.{self.code}", loc, **params)


def _rebuild(code: str, key: str | None, line: int | None, params: dict[str, str]) -> ConfigError:
    return ConfigError(code, key=key, line=line, **params)


@dataclass(frozen=True, slots=True)
class UsageConfig:
    """`[usage]`: where the usage view's numbers come from. Prices are the user's own, in US
    dollars per million tokens; without them no cost is shown (no guessed prices)."""

    provider: str = "transcripts"
    refresh_seconds: int = 60
    week_start: WeekStart = "monday"
    transcripts_dir: str | None = None
    prices: Mapping[str, Rates] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class QuotaConfig:
    """`[quota]`: where the quota indicator's numbers come from, and how long one stays current.
    `statusline` is the built-in source (Claude Code's status line input), `none` turns it off,
    any other name is an installed provider."""

    provider: str = "statusline"
    stale_seconds: int = 900


@dataclass(frozen=True, slots=True)
class SourcesConfig:
    """`[sources]`: the decision sources to load. `decide` may see every request and answer it;
    `observe` may see every request and never answer. Settings live in `[plugins.<name>]`."""

    decide: tuple[str, ...] = ()
    observe: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Config:
    locale: str | None = None
    devices: Mapping[Role, Identity] = field(default_factory=dict)
    rotation: int = 0
    bindings: Mapping[GenericInput, GenericInput] = field(default_factory=dict)
    views_enabled: tuple[str, ...] | None = None
    plugins: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    usage: UsageConfig = field(default_factory=UsageConfig)
    quota: QuotaConfig = field(default_factory=QuotaConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    reserved: Reserved | None = None  # `[display.reserved]`: a corner of the panel to keep empty

    def binding_map(self) -> dict[GenericInput, GenericInput]:
        """What each physical input acts as. Every input is present; validation made it a
        permutation, so no two controls ever mean the same thing."""
        return {i: self.bindings.get(i, i) for i in INPUTS}


# --- parsing ------------------------------------------------------------------------------


def _only(table: Mapping[str, Any], allowed: tuple[str, ...], prefix: str) -> None:
    for key in table:
        if key not in allowed:
            raise ConfigError("unknown_key", key=f"{prefix}{key}")


def _table(value: object, key: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError("type", key=key, expected="table")
    return value


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _identity(raw: object, key: str) -> Identity:
    table = _table(raw, key)
    _only(table, _DEVICE, f"{key}.")
    if "id" not in table:
        raise ConfigError("missing_key", key=f"{key}.id")
    text = table["id"]
    if not isinstance(text, str):
        raise ConfigError("type", key=f"{key}.id", expected="string")
    try:
        vendor, product = Identity.parse_id(text)
    except ValueError:
        raise ConfigError("id", key=f"{key}.id") from None
    serial = table.get("serial")
    if serial is not None and not (isinstance(serial, str) and 0 < len(serial) <= MAX_SERIAL):
        raise ConfigError("serial", key=f"{key}.serial")
    location = table.get("location")
    if location is not None and not (_is_int(location) and 0 <= location <= MAX_LOCATION):
        raise ConfigError("location", key=f"{key}.location")
    return Identity(vendor, product, serial, location)


def _input(value: object, key: str) -> GenericInput:
    if value not in INPUTS:
        raise ConfigError("input", key=key)
    return value


def _bindings(raw: object) -> dict[GenericInput, GenericInput]:
    table = _table(raw, "bindings")
    remap: dict[GenericInput, GenericInput] = {}
    for source, target in table.items():
        remap[_input(source, f"bindings.{source}")] = _input(target, f"bindings.{source}")
    acting: dict[GenericInput, GenericInput] = {}
    for physical in INPUTS:  # every input, in a fixed order, so the error is stable
        target = remap.get(physical, physical)
        if target in acting:
            raise ConfigError(
                "duplicate_binding",
                key=f"bindings.{acting[target]}",
                other=f"bindings.{physical}",
                target=target,
            )
        acting[target] = physical
    return remap


def _plugin_value(value: object, key: str, *, in_list: bool = False) -> None:
    if isinstance(value, str | bool | int | float):
        return
    if isinstance(value, list) and not in_list:
        for item in value:
            _plugin_value(item, key, in_list=True)
        return
    raise ConfigError("plugin_value", key=key)


def _plugins(raw: object) -> dict[str, dict[str, Any]]:
    table = _table(raw, "plugins")
    plugins: dict[str, dict[str, Any]] = {}
    for name, settings in table.items():
        section = _table(settings, f"plugins.{name}")
        for key, value in section.items():
            _plugin_value(value, f"plugins.{name}.{key}")
        plugins[name] = section
    if len(tomli_w.dumps({"plugins": plugins}).encode("utf-8")) > MAX_PLUGINS:
        raise ConfigError("plugins_too_large", key="plugins")
    return plugins


def _rate(value: object, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError("rate", key=key)
    if not math.isfinite(value) or not 0 <= value <= MAX_RATE:
        raise ConfigError("rate", key=key)
    return float(value)


def _prices(raw: object) -> dict[str, Rates]:
    table = _table(raw, "usage.prices")
    prices: dict[str, Rates] = {}
    for model, row in table.items():
        key = f"usage.prices.{model}"
        if not _MODEL_KEY.fullmatch(model):
            raise ConfigError("model_key", key=key)
        rates = _table(row, key)
        _only(rates, _RATES, f"{key}.")
        for name in _RATES:
            if name not in rates:
                raise ConfigError("missing_key", key=f"{key}.{name}")
        prices[model] = Rates(*(_rate(rates[n], f"{key}.{n}") for n in _RATES))
    return prices


def _usage(raw: object) -> UsageConfig:
    table = _table(raw, "usage")
    _only(table, _USAGE, "usage.")
    usage = UsageConfig()
    provider = table.get("provider", usage.provider)
    if not isinstance(provider, str) or not _PROVIDER_NAME.fullmatch(provider):
        raise ConfigError("provider", key="usage.provider")
    refresh = table.get("refresh_seconds", usage.refresh_seconds)
    if not _is_int(refresh) or not REFRESH[0] <= refresh <= REFRESH[1]:
        raise ConfigError("refresh", key="usage.refresh_seconds")
    week_start = table.get("week_start", usage.week_start)
    if week_start not in ("monday", "sunday"):
        raise ConfigError("week_start", key="usage.week_start")
    folder = table.get("transcripts_dir")
    if folder is not None and not (
        isinstance(folder, str) and 0 < len(folder) <= 4096 and os.path.isabs(folder)
    ):
        raise ConfigError("transcripts_dir", key="usage.transcripts_dir")
    prices = _prices(table["prices"]) if "prices" in table else {}
    return UsageConfig(provider, refresh, week_start, folder, prices)


def _quota(raw: object) -> QuotaConfig:
    table = _table(raw, "quota")
    _only(table, _QUOTA, "quota.")
    quota = QuotaConfig()
    provider = table.get("provider", quota.provider)
    if not isinstance(provider, str) or not _PROVIDER_NAME.fullmatch(provider):
        raise ConfigError("quota_provider", key="quota.provider")
    stale = table.get("stale_seconds", quota.stale_seconds)
    if not _is_int(stale) or not STALE[0] <= stale <= STALE[1]:
        raise ConfigError("stale", key="quota.stale_seconds")
    return QuotaConfig(provider, stale)


def _sources(raw: object) -> SourcesConfig:
    table = _table(raw, "sources")
    _only(table, _SOURCES, "sources.")
    lists: dict[str, tuple[str, ...]] = {}
    seen: set[str] = set()
    for key in _SOURCES:
        names = table.get(key, [])
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ConfigError("type", key=f"sources.{key}", expected="names")
        for name in names:
            if not _SOURCE_NAME.fullmatch(name):
                raise ConfigError("source_name", key=f"sources.{key}")
            if name in seen:
                raise ConfigError("source_twice", key=f"sources.{key}")
            seen.add(name)
        lists[key] = tuple(names)
    if len(seen) > SourceLimits().max_sources:
        raise ConfigError("too_many_sources", key="sources")
    return SourcesConfig(lists["decide"], lists["observe"])


_RESERVED = ("corner", "width", "height")


def _reserved(raw: object) -> Reserved:
    """`[display.reserved]`: a corner and its size in pixels, as seen at rotation 0."""
    table = _table(raw, "display.reserved")
    _only(table, _RESERVED, "display.reserved.")
    for name in _RESERVED:
        if name not in table:
            raise ConfigError("missing_key", key=f"display.reserved.{name}")
    corner = table["corner"]
    if corner not in CORNERS:
        raise ConfigError("reserved_corner", key="display.reserved.corner")
    sizes: dict[str, int] = {}
    for name, limit in (("width", LANDSCAPE[0]), ("height", LANDSCAPE[1])):
        value = table[name]
        if not _is_int(value) or not 1 <= value <= limit:
            raise ConfigError("reserved_size", key=f"display.reserved.{name}", limit=str(limit))
        sizes[name] = value
    reserved = Reserved(corner, sizes["width"], sizes["height"])
    if not fits(reserved):
        raise ConfigError("reserved_room", key="display.reserved")
    return reserved


def parse(text: str) -> Config:
    """A config from the text of the file. Raises `ConfigError` naming the key at fault."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError("syntax", line=exc.lineno) from None
    _only(data, _TOP, "")
    locale = data.get("locale")
    if locale is not None and locale not in LOCALES:
        raise ConfigError("locale", key="locale")
    devices: dict[Role, Identity] = {}
    if "devices" in data:
        table = _table(data["devices"], "devices")
        _only(table, ROLES, "devices.")
        for role in ROLES:
            if role in table:
                devices[role] = _identity(table[role], f"devices.{role}")
    rotation = 0
    reserved: Reserved | None = None
    if "display" in data:
        display = _table(data["display"], "display")
        _only(display, ("rotation", "reserved"), "display.")
        rotation = display.get("rotation", 0)
        if not _is_int(rotation) or rotation not in ROTATIONS:
            raise ConfigError("rotation", key="display.rotation")
        if "reserved" in display:
            reserved = _reserved(display["reserved"])
    bindings = _bindings(data["bindings"]) if "bindings" in data else {}
    views: tuple[str, ...] | None = None
    if "views" in data:
        table = _table(data["views"], "views")
        _only(table, ("enabled",), "views.")
        if "enabled" in table:
            enabled = table["enabled"]
            if not isinstance(enabled, list) or not all(isinstance(v, str) for v in enabled):
                raise ConfigError("type", key="views.enabled", expected="names")
            views = tuple(enabled)
    plugins = _plugins(data["plugins"]) if "plugins" in data else {}
    usage = _usage(data["usage"]) if "usage" in data else UsageConfig()
    quota = _quota(data["quota"]) if "quota" in data else QuotaConfig()
    sources = _sources(data["sources"]) if "sources" in data else SourcesConfig()
    return Config(
        locale, devices, rotation, bindings, views, plugins, usage, quota, sources, reserved
    )


def unknown_views(config: Config, known: frozenset[str]) -> list[str]:
    """Enabled views that are not installed: a warning, never an error (a plugin may be gone)."""
    return [v for v in config.views_enabled or () if v not in known]


# --- writing ------------------------------------------------------------------------------


def _identity_table(identity: Identity) -> dict[str, Any]:
    table: dict[str, Any] = {"id": identity.id_text()}
    if identity.serial is not None:
        table["serial"] = identity.serial
    if identity.location is not None:
        table["location"] = identity.location
    return table


def dump(config: Config) -> bytes:
    """The file for `config`: only what differs from the defaults, so a hand-edited file stays
    short."""
    data: dict[str, Any] = {}
    if config.locale is not None:
        data["locale"] = config.locale
    if config.devices:
        data["devices"] = {r: _identity_table(i) for r, i in config.devices.items()}
    display: dict[str, Any] = {}
    if config.rotation != 0:
        display["rotation"] = config.rotation
    if config.reserved is not None:
        r = config.reserved
        display["reserved"] = {"corner": r.corner, "width": r.width, "height": r.height}
    if display:
        data["display"] = display
    if config.bindings:
        data["bindings"] = dict(config.bindings)
    if config.views_enabled is not None:
        data["views"] = {"enabled": list(config.views_enabled)}
    usage = _usage_table(config.usage)
    if usage:
        data["usage"] = usage
    default_quota = QuotaConfig()
    quota = {
        name: getattr(config.quota, name)
        for name in _QUOTA
        if getattr(config.quota, name) != getattr(default_quota, name)
    }
    if quota:
        data["quota"] = quota
    sources = {
        key: list(getattr(config.sources, key)) for key in _SOURCES if getattr(config.sources, key)
    }
    if sources:
        data["sources"] = sources
    if config.plugins:
        data["plugins"] = {name: dict(s) for name, s in config.plugins.items()}
    return tomli_w.dumps(data).encode("utf-8")


def _usage_table(usage: UsageConfig) -> dict[str, Any]:
    """Only what differs from the defaults."""
    default = UsageConfig()
    table: dict[str, Any] = {}
    for name in ("provider", "refresh_seconds", "week_start", "transcripts_dir"):
        value = getattr(usage, name)
        if value != getattr(default, name):
            table[name] = value
    if usage.prices:
        table["prices"] = {
            model: {n: getattr(row, n) for n in _RATES} for model, row in usage.prices.items()
        }
    return table


def write(path: Path, config: Config) -> None:
    """Put the file in place atomically, mode 0600, in a folder only the user can enter."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(pending)  # a leftover of an earlier run of this very pid
    content = dump(config)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            os.write(fd, content)
        finally:
            os.close(fd)
        os.replace(pending, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pending)
        raise


# --- reading ------------------------------------------------------------------------------


def read(path: Path, uid: int | None = None) -> Config:
    """The config in `path`, or the defaults when there is no file. Raises `ConfigError` for a
    file that is not the user's alone, too large, not UTF-8 or not valid."""
    me = os.getuid() if uid is None else uid
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return Config()
    except OSError:
        if path.is_symlink():
            raise ConfigError("link") from None
        raise ConfigError("read") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ConfigError("not_regular")
        if info.st_uid != me:
            raise ConfigError("owner")
        if info.st_mode & _OTHERS_WRITE:
            raise ConfigError("writable")
        if info.st_size > MAX_FILE:
            raise ConfigError("too_large")
        raw = b""
        while chunk := os.read(fd, MAX_FILE + 1 - len(raw)):
            raw += chunk
            if len(raw) > MAX_FILE:
                raise ConfigError("too_large")
    finally:
        os.close(fd)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError("encoding") from None
    return parse(text)


Signature = tuple[int, int, int, int]


def _signature(path: Path) -> Signature | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)


_NEVER: Signature = (-1, -1, -1, -1)


class ConfigStore:
    """The last valid config of `path`. `poll` re-reads it when the file changed.

    An invalid file never replaces `current`: `error` says what is wrong, and the fixed log line
    is written once per distinct failure (`new_error` is True on the poll that found it).
    """

    def __init__(self, path: Path, uid: int | None = None) -> None:
        self.path = path
        self._uid = uid
        self.current = Config()
        self.error: ConfigError | None = None
        self.new_error = False
        self._seen: Signature | None = _NEVER
        self._reported: tuple[str, str | None, int | None] | None = None

    def poll(self) -> bool:
        """True when `current` changed."""
        self.new_error = False
        signature = _signature(self.path)
        if signature == self._seen:
            return False
        self._seen = signature
        try:
            fresh = read(self.path, self._uid)
        except ConfigError as exc:
            self.error = exc
            if exc.fingerprint != self._reported:
                self._reported = exc.fingerprint
                self.new_error = True
                _log.warning("config invalid: keeping the last valid one")
            return False
        self.error = None
        self._reported = None
        if fresh == self.current:
            return False
        self.current = fresh
        return True
