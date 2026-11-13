import asyncio
import logging
import os
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.config import Config, ConfigStore
from agent_desk.core.devices import Identity
from agent_desk.core.inputs import InputEvent, InputSink
from agent_desk.daemon.server import Daemon, RemapSink
from tests.daemon_helpers import short_dir

UID = os.getuid()
PAD = '[devices.pad]\nid = "1189:8890"\n'
OTHER = '[devices.pad]\nid = "1189:8891"\n'


def _write(path: Path, text: str) -> None:
    """Write in place and move the mtime forward: a poll must see it even within one tick."""
    before = path.stat().st_mtime_ns if path.exists() else 0
    path.write_text(text)
    path.chmod(0o600)
    os.utime(path, ns=(before + 1_000_000_000, before + 1_000_000_000))


def _replace(path: Path, text: str) -> None:
    """Put a new file in place by rename, keeping the size and the mtime: only the inode moves."""
    info = path.stat()
    fresh = path.with_name("fresh.toml")
    fresh.write_text(text)
    fresh.chmod(0o600)
    os.utime(fresh, ns=(info.st_atime_ns, info.st_mtime_ns))
    os.replace(fresh, path)


# --- ConfigStore --------------------------------------------------------------------------


def test_the_first_poll_reads_and_nothing_changed_is_false(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    assert store.poll() is True
    assert store.current.devices == {"pad": Identity(0x1189, 0x8890)}
    assert store.poll() is False


def test_an_edit_is_picked_up(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    _write(path, OTHER)
    assert store.poll() is True
    assert store.current.devices["pad"] == Identity(0x1189, 0x8891)


def test_a_replace_by_rename_with_the_same_size_and_mtime_is_noticed(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    _replace(path, OTHER)  # same length as PAD
    assert store.poll() is True
    assert store.current.devices["pad"].product_id == 0x8891


def test_an_invalid_edit_keeps_the_last_valid_config_and_says_so_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    with caplog.at_level(logging.WARNING, logger="agent_desk.config"):
        _write(path, PAD + "colour = 1\n")
        assert store.poll() is False
        assert store.new_error is True
        assert store.error is not None and store.error.key == "devices.pad.colour"
        assert store.current.devices == {"pad": Identity(0x1189, 0x8890)}
        _write(path, PAD + "colour = 2\n")  # saved again, same mistake
        assert store.poll() is False and store.new_error is False
    assert caplog.text.count("config invalid: keeping the last valid one") == 1
    assert "colour" not in caplog.text  # the log carries fixed text only


def test_a_fixed_edit_clears_the_error(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    _write(path, "[devices.pad\n")
    store.poll()
    assert store.error is not None
    _write(path, OTHER)
    assert store.poll() is True and store.error is None
    _write(path, "[devices.pad\n")  # the same mistake after a fix is reported again
    store.poll()
    assert store.new_error is True


def test_a_file_that_becomes_writable_by_others_is_refused_and_the_config_kept(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    _write(path, OTHER)
    path.chmod(0o666)
    assert store.poll() is False
    assert store.error is not None and store.error.code == "writable"
    assert store.current.devices["pad"].product_id == 0x8890


def test_a_removed_file_is_the_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, PAD)
    store = ConfigStore(path, UID)
    store.poll()
    path.unlink()
    assert store.poll() is True and store.current == Config()


def test_no_file_at_all_is_the_defaults_without_an_error(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "none.toml", UID)
    assert store.poll() is False
    assert store.current == Config() and store.error is None


# --- RemapSink ----------------------------------------------------------------------------


class Sink:
    def __init__(self) -> None:
        self.events: list[InputEvent] = []

    def input(self, event: InputEvent) -> None:
        self.events.append(event)


def test_the_remap_swaps_inputs_and_keeps_the_timestamp() -> None:
    sink = Sink()
    remap = RemapSink(sink)
    remap.input(InputEvent("knob_press", 1.0))
    remap.acting = {"knob_press": "key3", "key3": "knob_press"}
    remap.input(InputEvent("knob_press", 2.0))
    remap.input(InputEvent("key1", 3.0))
    assert sink.events == [
        InputEvent("knob_press", 1.0),
        InputEvent("key3", 2.0),
        InputEvent("key1", 3.0),
    ]


# --- the daemon ---------------------------------------------------------------------------


class SelectingDriver:
    name = "fake"

    def __init__(self) -> None:
        self.sink: InputSink | None = None
        self.selected: list[Identity | None] = []
        self.started_with: list[Identity | None] = []

    def start(self, sink: InputSink) -> None:
        self.sink = sink
        self.started_with = list(self.selected)

    def stop(self) -> None:
        pass

    def select(self, identity: Identity | None) -> None:
        self.selected.append(identity)


def _daemon(base: Path, driver: SelectingDriver, config: Path) -> Daemon:
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        tracer=TracerProvider().get_tracer("test"),
        web_port=0,
        drivers=(driver,),
        config_path=config,
        config_poll=0.02,
    )


async def _until(check: object, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not check():  # type: ignore[operator]
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.01)


def test_the_daemon_selects_before_the_driver_starts_and_follows_edits(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        with short_dir() as base:
            config = base / "config.toml"
            _write(config, PAD)
            driver = SelectingDriver()
            daemon = _daemon(base, driver, config)
            await daemon.start()
            try:
                assert driver.started_with == [Identity(0x1189, 0x8890)]
                _write(config, OTHER)
                await _until(lambda: driver.selected[-1] == Identity(0x1189, 0x8891))
                assert daemon.config.devices["pad"].product_id == 0x8891
            finally:
                await daemon.stop()

    with caplog.at_level(logging.INFO, logger="agent_desk.daemon"):
        asyncio.run(run())
    assert "config reloaded" in caplog.text


def test_an_invalid_edit_keeps_the_running_selection_and_tells_the_user(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def run() -> SelectingDriver:
        with short_dir() as base:
            config = base / "config.toml"
            _write(config, PAD)
            driver = SelectingDriver()
            daemon = _daemon(base, driver, config)
            await daemon.start()
            try:
                _write(config, OTHER + "port = 1\n")
                await _until(lambda: "port" in capsys.readouterr().err)
                await asyncio.sleep(0.1)  # a few more polls
                assert driver.selected == [Identity(0x1189, 0x8890)]
                assert daemon.config.devices["pad"].product_id == 0x8890
            finally:
                await daemon.stop()
            return driver

    asyncio.run(run())


def test_an_invalid_file_at_start_runs_on_the_defaults_and_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def run() -> None:
        with short_dir() as base:
            config = base / "config.toml"
            _write(config, "[devices.pad\n")
            driver = SelectingDriver()
            daemon = _daemon(base, driver, config)
            await daemon.start()
            try:
                assert daemon.config == Config() and driver.selected == []
            finally:
                await daemon.stop()

    asyncio.run(run())
    err = capsys.readouterr().err
    assert "default settings" in err and "line 1" in err


def test_a_bindings_edit_changes_what_reaches_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        with short_dir() as base:
            config = base / "config.toml"
            _write(config, "")
            driver = SelectingDriver()
            daemon = _daemon(base, driver, config)
            seen: list[InputEvent] = []
            monkeypatch.setattr(daemon.host, "input", seen.append)
            await daemon.start()
            try:
                assert driver.sink is not None
                driver.sink.input(InputEvent("knob_press", 1.0))
                _write(config, '[bindings]\nknob_press = "key3"\nkey3 = "knob_press"\n')
                await _until(lambda: daemon.config.bindings != {})
                driver.sink.input(InputEvent("knob_press", 2.0))
                assert [e.input for e in seen] == ["knob_press", "key3"]
            finally:
                await daemon.stop()

    asyncio.run(run())


def test_without_a_config_path_no_file_is_read_and_no_task_runs() -> None:
    async def run() -> None:
        with short_dir() as base:
            driver = SelectingDriver()
            daemon = Daemon(
                base / "run",
                data_dir=base / "data",
                env={},
                tracer=TracerProvider().get_tracer("test"),
                web_port=0,
                drivers=(driver,),
            )
            await daemon.start()
            try:
                assert daemon._config_task is None and driver.selected == []
            finally:
                await daemon.stop()

    asyncio.run(run())


def test_an_unknown_view_is_only_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    async def run() -> None:
        with short_dir() as base:
            config = base / "config.toml"
            _write(config, '[views]\nenabled = ["approval", "removed-plugin"]\n')
            daemon = _daemon(base, SelectingDriver(), config)
            await daemon.start()
            try:
                assert daemon.config.views_enabled == ("approval", "removed-plugin")
            finally:
                await daemon.stop()

    with caplog.at_level(logging.WARNING, logger="agent_desk.daemon"):
        asyncio.run(run())
    assert "config enables a view that is not installed" in caplog.text
    assert "removed-plugin" not in caplog.text
