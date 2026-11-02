import json
import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_desk.cli import main
from agent_desk.displays.virtual.session import (
    MAX_SIZE,
    SESSION_NAME,
    read_session,
    remove_session,
    write_session,
)
from tests.daemon_helpers import short_dir

TOKEN = "T" * 43
UID = os.getuid()


def _dir(base: Path) -> Path:
    return base / "agent-desk"


def _write(base: Path, **overrides: object) -> Path:
    """A session file written by hand, so each test can break one thing."""
    runtime = _dir(base)
    runtime.mkdir(mode=0o700, exist_ok=True)
    os.chmod(runtime, 0o700)
    data: dict[str, object] = {"port": 4230, "token": TOKEN}
    data.update(overrides)
    path = runtime / SESSION_NAME
    path.write_text(json.dumps(data))
    os.chmod(path, 0o600)
    return path


# --- the file ---------------------------------------------------------------------------------


def test_a_session_is_written_private_and_read_back() -> None:
    with short_dir() as base:
        runtime = _dir(base)
        write_session(runtime, 4230, TOKEN, UID)
        path = runtime / SESSION_NAME
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(runtime.stat().st_mode) == 0o700
        session = read_session(runtime, UID)
        assert session is not None and (session.port, session.token) == (4230, TOKEN)
        assert [p.name for p in runtime.iterdir()] == [SESSION_NAME]  # no temp file left


def test_a_new_write_replaces_the_session_and_never_exposes_a_half_written_file() -> None:
    with short_dir() as base:
        runtime = _dir(base)
        write_session(runtime, 4230, TOKEN, UID)
        write_session(runtime, 4231, "U" * 43, UID)
        session = read_session(runtime, UID)
        assert session is not None and (session.port, session.token) == (4231, "U" * 43)


def test_a_failed_write_leaves_no_temp_file_and_the_old_session_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with short_dir() as base:
        runtime = _dir(base)
        write_session(runtime, 4230, TOKEN, UID)

        def broken(*_: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(os, "replace", broken)
        with pytest.raises(OSError):
            write_session(runtime, 4999, "V" * 43, UID)
        monkeypatch.undo()
        assert [p.name for p in runtime.iterdir()] == [SESSION_NAME]
        session = read_session(runtime, UID)
        assert session is not None and session.port == 4230


def test_removing_a_session_is_idempotent() -> None:
    with short_dir() as base:
        write_session(_dir(base), 4230, TOKEN, UID)
        remove_session(_dir(base))
        remove_session(_dir(base))
        assert read_session(_dir(base), UID) is None


# --- what is not trusted ------------------------------------------------------------------------


def test_a_missing_file_or_directory_is_nothing() -> None:
    with short_dir() as base:
        assert read_session(_dir(base), UID) is None  # no directory
        _dir(base).mkdir(mode=0o700)
        assert read_session(_dir(base), UID) is None  # no file


def test_a_session_of_another_owner_is_not_trusted() -> None:
    with short_dir() as base:
        _write(base)
        assert read_session(_dir(base), UID + 1) is None  # neither the directory nor the file


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o666, 0o660])
def test_a_file_that_others_can_read_is_not_trusted(mode: int) -> None:
    with short_dir() as base:
        path = _write(base)
        os.chmod(path, mode)
        assert read_session(_dir(base), UID) is None


@pytest.mark.parametrize("mode", [0o755, 0o750, 0o705, 0o770])
def test_a_directory_that_others_can_enter_is_not_trusted(mode: int) -> None:
    with short_dir() as base:
        _write(base)
        os.chmod(_dir(base), mode)
        try:
            assert read_session(_dir(base), UID) is None
        finally:
            os.chmod(_dir(base), 0o700)


def test_a_link_in_place_of_the_file_is_not_followed() -> None:
    with short_dir() as base:
        elsewhere = base / "elsewhere.json"
        elsewhere.write_text(json.dumps({"port": 4230, "token": TOKEN}))
        os.chmod(elsewhere, 0o600)
        _dir(base).mkdir(mode=0o700)
        os.symlink(elsewhere, _dir(base) / SESSION_NAME)
        assert read_session(_dir(base), UID) is None


def test_a_link_in_place_of_the_directory_is_not_trusted() -> None:
    with short_dir() as base:
        real = base / "real"
        real.mkdir(mode=0o700)
        (real / SESSION_NAME).write_text(json.dumps({"port": 4230, "token": TOKEN}))
        os.chmod(real / SESSION_NAME, 0o600)
        os.symlink(real, _dir(base))
        assert read_session(_dir(base), UID) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"port": 80},
        {"port": 1023},
        {"port": 65536},
        {"port": 70000},
        {"port": "4230"},
        {"port": True},
        {"port": 4230.5},
        {"port": None},
        {"token": "T" * 42},
        {"token": ""},
        {"token": "T" * 42 + "/"},
        {"token": "T" * 42 + " "},
        {"token": "T" * 42 + "\n"},
        {"token": "é" * 43},
        {"token": 12345},
        {"token": None},
    ],
)
def test_a_session_with_a_bad_port_or_token_is_not_trusted(overrides: dict[str, object]) -> None:
    with short_dir() as base:
        _write(base, **overrides)
        assert read_session(_dir(base), UID) is None


@pytest.mark.parametrize(
    "content",
    [b"not json", b"[]", b'"x"', b"{}", b'{"port": 4230}', b'{"token": "x"}', b"\xff\xfe", b""],
)
def test_a_session_that_is_not_exactly_a_port_and_a_token_is_not_trusted(content: bytes) -> None:
    with short_dir() as base:
        path = _write(base)
        path.write_bytes(content)
        assert read_session(_dir(base), UID) is None


def test_a_session_with_an_extra_field_is_not_trusted() -> None:
    with short_dir() as base:
        _write(base, extra="x")
        assert read_session(_dir(base), UID) is None


def test_a_session_file_that_is_too_big_is_not_read() -> None:
    with short_dir() as base:
        _write(base, padding="x" * MAX_SIZE)
        assert read_session(_dir(base), UID) is None


def test_a_directory_in_place_of_the_file_is_nothing() -> None:
    with short_dir() as base:
        _dir(base).mkdir(mode=0o700)
        (_dir(base) / SESSION_NAME).mkdir()
        assert read_session(_dir(base), UID) is None


# --- `agent-desk open` -----------------------------------------------------------------------


class _Browser:
    def __init__(self, works: bool = True) -> None:
        self.urls: list[str] = []
        self.works = works

    def __call__(self, url: str) -> bool:
        self.urls.append(url)
        return self.works


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with short_dir() as base:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(base))
        monkeypatch.setenv("AGENT_DESK_LOCALE", "en")
        yield base


def test_open_opens_the_page_with_the_token_in_the_fragment_and_never_prints_it(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_session(home / "agent-desk", 4237, TOKEN, UID)
    browser = _Browser()
    monkeypatch.setattr("webbrowser.open", browser)
    assert main(["open"]) == 0
    assert browser.urls == [f"http://127.0.0.1:4237/#token={TOKEN}"]
    printed = capsys.readouterr()
    assert "http://127.0.0.1:4237/" in printed.out
    assert TOKEN not in printed.out + printed.err  # the token is never shown


def test_open_without_a_running_daemon_says_so_and_opens_nothing(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    browser = _Browser()
    monkeypatch.setattr("webbrowser.open", browser)
    assert main(["open"]) == 1
    assert browser.urls == [] and "agent-desk run" in capsys.readouterr().err


def test_open_refuses_a_session_it_cannot_trust(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(home)
    os.chmod(path, 0o644)
    browser = _Browser()
    monkeypatch.setattr("webbrowser.open", browser)
    assert main(["open"]) == 1
    assert browser.urls == [] and TOKEN not in capsys.readouterr().err


def test_open_when_no_browser_starts_says_so_without_leaking_the_token(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_session(home / "agent-desk", 4237, TOKEN, UID)
    monkeypatch.setattr("webbrowser.open", _Browser(works=False))
    assert main(["open"]) == 1
    err = capsys.readouterr().err
    assert "http://127.0.0.1:4237/" in err and TOKEN not in err and "read-only" in err


@pytest.mark.parametrize("loc", ["pt-BR", "es"])
def test_open_speaks_the_language_of_the_user(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], loc: str
) -> None:
    monkeypatch.setenv("AGENT_DESK_LOCALE", loc)
    assert main(["open"]) == 1
    assert "agent-desk run" in capsys.readouterr().err
