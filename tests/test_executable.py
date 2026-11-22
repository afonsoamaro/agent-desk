"""The interpreter of the installed script, the process image and the privacy folders.

`installed_command` and `check_not_replaceable` are covered with the hooks installer, which they
were written for (`tests/test_install_hooks.py`).
"""

import os
import sys
from pathlib import Path

import pytest

from agent_desk.executable import (
    UnsafeExecutable,
    check_not_replaceable,
    interpreter_of,
    privacy_folder,
    process_image,
)


def script(path: Path, first_line: bytes) -> Path:
    path.write_bytes(first_line + b"\nprint('hi')\n")
    path.chmod(0o755)
    return path


# --- interpreter_of --------------------------------------------------------------------------


def test_a_plain_shebang_names_the_interpreter(tmp_path: Path) -> None:
    python = tmp_path / "python"
    python.write_bytes(b"")
    s = script(tmp_path / "agent-desk", b"#!" + os.fsencode(python))
    assert interpreter_of(s, "/elsewhere/agent-desk") == python


def test_a_shebang_with_spaces_around_is_still_plain(tmp_path: Path) -> None:
    python = tmp_path / "python"
    python.write_bytes(b"")
    s = script(tmp_path / "agent-desk", b"#! " + os.fsencode(python) + b"  ")
    assert interpreter_of(s, "") == python


@pytest.mark.parametrize(
    "line",
    [
        b"#!/usr/bin/env python3",
        b"#!python3",
        b"#!/no/such/interpreter",
        b"# not a shebang",
        b"#!/bin/sh\t-e",
        b"#!/bin/sh",
        b"#!\xff\xfe",
    ],
)
def test_anything_but_a_plain_existing_path_is_not_trusted(tmp_path: Path, line: bytes) -> None:
    s = script(tmp_path / "agent-desk", line)
    assert interpreter_of(s, "/elsewhere/agent-desk") is None


def test_a_launcher_that_is_running_now_uses_this_interpreter(tmp_path: Path) -> None:
    """The `/bin/sh` polyglot form: the shebang is not Python, but the script is argv0."""
    s = script(tmp_path / "agent-desk", b"#!/bin/sh")
    assert interpreter_of(s, str(s)) == Path(sys.executable)


def test_a_launcher_that_is_not_running_is_refused(tmp_path: Path) -> None:
    s = script(tmp_path / "agent-desk", b"#!/bin/sh")
    other = script(tmp_path / "other", b"#!/bin/sh")
    assert interpreter_of(s, str(other)) is None


def test_a_missing_script_has_no_interpreter(tmp_path: Path) -> None:
    assert interpreter_of(tmp_path / "gone", "") is None


def test_the_interpreter_of_a_group_writable_folder_is_refused(tmp_path: Path) -> None:
    """The service checks the interpreter with the same rule as the script (paired)."""
    shared = tmp_path / "shared"
    shared.mkdir()
    python = shared / "python"
    python.write_bytes(b"")
    python.chmod(0o755)
    shared.chmod(0o755)
    tmp_path.chmod(0o755)
    check_not_replaceable(python)  # accepted while closed
    shared.chmod(0o775)
    with pytest.raises(UnsafeExecutable) as caught:
        check_not_replaceable(python)
    assert caught.value.reason == "parent_writable"


def test_a_group_writable_interpreter_is_refused(tmp_path: Path) -> None:
    tmp_path.chmod(0o755)
    python = tmp_path / "python"
    python.write_bytes(b"")
    python.chmod(0o775)
    with pytest.raises(UnsafeExecutable) as caught:
        check_not_replaceable(python)
    assert caught.value.reason == "writable"


# --- process_image ---------------------------------------------------------------------------


def test_the_process_image_is_a_real_file() -> None:
    image = process_image()
    assert image.is_absolute() and image.is_file()


def test_off_macos_the_process_image_is_the_real_interpreter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert process_image() == Path(os.path.realpath(sys.executable))


# --- privacy_folder --------------------------------------------------------------------------

HOME = Path("/Users/example")


@pytest.mark.parametrize(
    ("path", "folder"),
    [
        (HOME / "Documents/tools/bin/agent-desk", "Documents"),
        (HOME / "Desktop/agent-desk", "Desktop"),
        (HOME / "Downloads/x/agent-desk", "Downloads"),
        (HOME / "Library/Mobile Documents/com~apple~CloudDocs/agent-desk", "iCloud Drive"),
        (HOME / ".local/bin/agent-desk", None),
        (HOME / "Code/Documents/agent-desk", None),
        (HOME / "Documents", None),
        (Path("/opt/example/bin/agent-desk"), None),
    ],
)
def test_privacy_folders_are_named(path: Path, folder: str | None) -> None:
    assert privacy_folder(path, HOME) == folder
