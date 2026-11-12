import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_desk import install_hooks as ih
from agent_desk.cli import main
from agent_desk.executable import check_not_replaceable
from agent_desk.i18n import LOCALES

FIXTURES = Path(__file__).parent / "fixtures" / "claude_settings"
NOW = datetime(2026, 11, 7, 12, 30, 45, tzinfo=UTC)
FOREIGN = "/usr/local/bin/status-notifier ask"


class Rig:
    """A temporary home, a fake terminal and a fake installed `agent-desk`."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.home = base / "home"
        self.config = self.home / ".claude"
        self.work = base / "work"
        self.home.mkdir()
        self.work.mkdir()
        bin_dir = base / "bin"
        bin_dir.mkdir(mode=0o755)
        bin_dir.chmod(0o755)
        self.exe = bin_dir / "agent-desk"
        self.exe.write_text("#!/bin/sh\n")
        self.exe.chmod(0o755)
        self.settings = self.config / "settings.json"

    def seed(self, name: str, *, to: Path | None = None) -> Path:
        target = to or self.settings
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIXTURES / name, target)
        target.chmod(0o600)
        return target

    def run(
        self,
        *args: str,
        answers: list[str] | None = None,
        interactive: bool = True,
        cwd: Path | None = None,
        uninstall: bool = False,
        loc: str = "en",
        argv0: str | None = None,
        uid: int | None = None,
        ask: Callable[[str], str] | None = None,
    ) -> tuple[int, str, str, list[str]]:
        options = _options(args)
        out, err = io.StringIO(), io.StringIO()
        prompts: list[str] = []
        queue = list(answers or [])

        def default_ask(prompt: str) -> str:
            prompts.append(prompt)
            if not queue:
                raise EOFError
            return queue.pop(0)

        terminal = ih.Io(out, err, ask or default_ask, interactive)
        ctx = ih.Env(
            {"HOME": str(self.home)},
            cwd or self.work,
            os.getuid() if uid is None else uid,
            str(self.exe) if argv0 is None else argv0,
            lambda name: None,
            lambda: NOW,
            loc,
        )
        run = ih.run_uninstall if uninstall else ih.run_install
        code = run(options, terminal, ctx)
        return code, out.getvalue(), err.getvalue(), prompts

    def listing(self, directory: Path | None = None) -> list[str]:
        return sorted(p.name for p in (directory or self.config).iterdir())


def _options(args: tuple[str, ...]) -> ih.Options:
    choice = None
    for arg in args:
        if arg.startswith("--permission-hook="):
            value = arg.split("=", 1)[1]
            assert value in ("keep", "skip")
            choice = value
    return ih.Options(
        project="--project" in args,
        yes="--yes" in args,
        dry_run="--dry-run" in args,
        permission_hook=choice,  # type: ignore[arg-type]
    )


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def entries(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        h["command"]
        for groups in data.get("hooks", {}).values()
        for g in groups
        for h in g["hooks"]
        if "agent-desk" in h.get("command", "")
    ]


# --- no write without confirmation ----------------------------------------------------------


@pytest.mark.parametrize("answers", [["n"], [""], [], ["yes please"], ["N"], ["nope"]])
def test_anything_but_y_writes_nothing_not_even_a_backup(rig: Rig, answers: list[str]) -> None:
    rig.seed("no_hooks.json")
    before = rig.settings.read_bytes()
    code, out, _, _ = rig.run(answers=answers)
    assert code == 1 and "Nothing was written" in out
    assert rig.settings.read_bytes() == before
    assert rig.listing() == ["settings.json"]


@pytest.mark.parametrize("answer", ["y", "Y", " y "])
def test_y_writes_the_file(rig: Rig, answer: str) -> None:
    rig.seed("no_hooks.json")
    code, out, _, prompts = rig.run(answers=[answer])
    assert code == 0 and "Wrote" in out
    assert len(entries(rig.settings)) == 7
    assert len(prompts) == 1 and str(rig.settings) in prompts[0]


def test_the_diff_is_shown_before_the_question(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    _, out, _, _ = rig.run(answers=["n"])
    assert "+++ b/settings.json" in out and "agent-desk" in out


def test_no_terminal_and_no_yes_refuses_before_anything(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    before = rig.settings.read_bytes()
    code, out, err, prompts = rig.run(interactive=False)
    assert code == 1 and "--yes" in err and out == "" and prompts == []
    assert rig.settings.read_bytes() == before and rig.listing() == ["settings.json"]


def test_yes_writes_without_a_terminal_and_still_prints_the_diff(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    code, out, _, prompts = rig.run("--yes", interactive=False)
    assert code == 0 and prompts == [] and "+++ b/settings.json" in out
    assert len(entries(rig.settings)) == 7


@pytest.mark.parametrize("flags", [("--dry-run",), ("--dry-run", "--yes")])
def test_dry_run_prints_the_diff_and_writes_nothing_even_with_yes(
    rig: Rig, flags: tuple[str, ...]
) -> None:
    rig.seed("no_hooks.json")
    before = rig.settings.read_bytes()
    code, out, _, prompts = rig.run(*flags)
    assert code == 0 and prompts == [] and "+++ b/settings.json" in out
    assert rig.settings.read_bytes() == before and rig.listing() == ["settings.json"]


def test_dry_run_works_without_a_terminal(rig: Rig) -> None:
    code, out, _, _ = rig.run("--dry-run", interactive=False)
    assert code == 0 and "agent-desk" in out and not rig.config.exists()


# --- the backup -----------------------------------------------------------------------------


def test_the_backup_holds_the_original_bytes_privately(rig: Rig) -> None:
    rig.seed("unicode.json")
    original = rig.settings.read_bytes()
    code, out, _, _ = rig.run("--yes")
    backup = rig.config / "settings.json.agent-desk-20261107T123045Z.bak"
    assert code == 0 and backup.read_bytes() == original
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert str(backup) in out


def test_a_second_backup_in_the_same_second_gets_its_own_name(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    rig.run("--yes")
    rig.run("--yes", "--permission-hook=keep", uninstall=False)  # nothing to change: no backup
    rig.run("--yes", uninstall=True)
    assert rig.listing().count("settings.json") == 1
    assert len([n for n in rig.listing() if n.endswith(".bak")]) == 2


def test_the_backup_is_written_before_the_target_changes(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.seed("no_hooks.json")
    original = rig.settings.read_bytes()
    seen: list[bool] = []
    real_replace = ih._replace

    def spy(real: Path, data: bytes, mode: int) -> None:
        seen.append(
            any(n.endswith(".bak") for n in rig.listing()) and rig.settings.read_bytes() == original
        )
        real_replace(real, data, mode)

    monkeypatch.setattr(ih, "_replace", spy)
    rig.run("--yes")
    assert seen == [True]


def test_a_failed_write_leaves_the_original_and_keeps_the_backup(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.seed("no_hooks.json")
    original = rig.settings.read_bytes()

    def boom(src: object, dst: object) -> None:
        raise OSError("disk")

    monkeypatch.setattr(os, "replace", boom)
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "original is intact" in err
    assert rig.settings.read_bytes() == original
    names = rig.listing()
    assert any(n.endswith(".bak") for n in names)
    assert not any(n.endswith(".tmp") for n in names)


def test_a_backup_that_cannot_be_written_changes_nothing(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.seed("no_hooks.json")
    original = rig.settings.read_bytes()

    def boom(path: Path, data: bytes, now: datetime) -> Path:
        raise OSError("disk")

    monkeypatch.setattr(ih, "_backup", boom)
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "nothing was changed" in err
    assert rig.settings.read_bytes() == original


def test_a_file_changed_while_asking_is_not_overwritten(rig: Rig) -> None:
    rig.seed("no_hooks.json")

    def sneaky(prompt: str) -> str:
        rig.settings.write_text('{"changed": true}\n')
        return "y"

    code, _, err, _ = rig.run(ask=sneaky)
    assert code == 1 and "changed while this ran" in err
    assert json.loads(rig.settings.read_text()) == {"changed": True}


# --- another PermissionRequest hook ---------------------------------------------------------


def test_yes_alone_refuses_next_to_a_foreign_permission_hook(rig: Rig) -> None:
    rig.seed("foreign_permission_request.json")
    before = rig.settings.read_bytes()
    code, out, err, _ = rig.run("--yes", interactive=False)
    assert code == 1 and "--permission-hook" in err and FOREIGN in out
    assert rig.settings.read_bytes() == before and rig.listing() == ["settings.json"]


@pytest.mark.parametrize(("choice", "count"), [("keep", 7), ("skip", 6)])
def test_an_explicit_choice_proceeds(rig: Rig, choice: str, count: int) -> None:
    rig.seed("foreign_permission_request.json")
    code, _, _, _ = rig.run("--yes", f"--permission-hook={choice}", interactive=False)
    assert code == 0 and len(entries(rig.settings)) == count


@pytest.mark.parametrize(("answer", "count"), [("keep", 7), ("skip", 6), ("KEEP", 7)])
def test_interactively_the_three_way_question_is_asked(rig: Rig, answer: str, count: int) -> None:
    rig.seed("foreign_permission_request.json")
    code, out, _, prompts = rig.run(answers=[answer, "y"])
    assert code == 0 and FOREIGN in out and "keep/skip/abort" in prompts[0]
    assert len(entries(rig.settings)) == count


@pytest.mark.parametrize("answers", [["abort"], [""], [], ["whatever"]])
def test_aborting_the_three_way_question_writes_nothing(rig: Rig, answers: list[str]) -> None:
    rig.seed("foreign_permission_request.json")
    before = rig.settings.read_bytes()
    code, out, _, _ = rig.run(answers=answers)
    assert code == 1 and "Nothing was written" in out
    assert rig.settings.read_bytes() == before and rig.listing() == ["settings.json"]


def test_dry_run_shows_the_foreign_hook_and_assumes_keep(rig: Rig) -> None:
    rig.seed("foreign_permission_request.json")
    code, out, _, _ = rig.run("--dry-run")
    assert code == 0 and FOREIGN in out and "assumes you keep both" in out
    assert "plugins and managed settings are not checked" in out


def test_a_foreign_hook_in_the_projects_file_is_found_from_the_user_scope(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    project = rig.base / "proj"
    (project / ".git").mkdir(parents=True)
    rig.seed("foreign_permission_request.json", to=project / ".claude" / "settings.json")
    code, out, err, _ = rig.run("--yes", cwd=project, interactive=False)
    assert code == 1 and "--permission-hook" in err and FOREIGN in out


def test_an_unreadable_other_file_is_reported_and_does_not_block(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    project = rig.base / "proj"
    (project / ".git").mkdir(parents=True)
    rig.seed("malformed.json", to=project / ".claude" / "settings.json")
    code, out, _, _ = rig.run("--yes", cwd=project, interactive=False)
    assert code == 0 and "was not checked" in out


# --- files that cannot be trusted -----------------------------------------------------------


def test_a_symlinked_settings_file_stays_a_link_and_the_target_changes(rig: Rig) -> None:
    real = rig.base / "dotfiles" / "settings.json"
    rig.seed("no_hooks.json", to=real)
    rig.config.mkdir()
    rig.settings.symlink_to(real)
    code, _, _, _ = rig.run("--yes")
    assert code == 0 and rig.settings.is_symlink()
    assert len(entries(real)) == 7
    assert any(n.endswith(".bak") for n in rig.listing())  # next to the link the owner named


def test_a_file_with_two_hard_links_is_refused(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    os.link(rig.settings, rig.base / "other-name")
    before = rig.settings.read_bytes()
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "hard link" in err and rig.settings.read_bytes() == before


def test_a_file_of_another_user_is_refused() -> None:
    # the flow checks the executable first, so the file check is exercised directly
    assert ih._read(FIXTURES / "no_hooks.json", os.getuid())[2] is None
    assert ih._read(FIXTURES / "no_hooks.json", os.getuid() + 1)[2] == "owner"


def test_an_unreadable_file_is_refused(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    rig.settings.chmod(0)
    try:
        code, _, err, _ = rig.run("--yes")
    finally:
        rig.settings.chmod(0o600)
    assert code == 1 and "cannot be read" in err


def test_a_directory_instead_of_a_file_is_refused(rig: Rig) -> None:
    rig.settings.mkdir(parents=True)
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "not a regular file" in err


def test_a_dangling_link_is_refused(rig: Rig) -> None:
    rig.config.mkdir()
    rig.settings.symlink_to(rig.base / "missing.json")
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "not a regular file" in err


def test_a_huge_file_is_refused(rig: Rig) -> None:
    rig.config.mkdir()
    rig.settings.write_text('{"x": "' + "a" * (ih.MAX_SIZE + 10) + '"}\n')
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "larger than expected" in err


def test_a_file_that_is_not_utf8_is_refused(rig: Rig) -> None:
    rig.config.mkdir()
    rig.settings.write_bytes(b'{"x": "\xff"}\n')
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "UTF-8" in err


def test_a_missing_file_and_directory_are_created_privately(rig: Rig) -> None:
    code, _, _, _ = rig.run("--yes")
    assert code == 0 and len(entries(rig.settings)) == 7
    assert stat.S_IMODE(rig.settings.stat().st_mode) == 0o600
    assert stat.S_IMODE(rig.config.stat().st_mode) == 0o700
    assert rig.listing() == ["settings.json"]  # nothing existed, so nothing to back up


def test_an_existing_mode_is_kept(rig: Rig) -> None:
    rig.seed("no_hooks.json")
    rig.settings.chmod(0o640)
    rig.run("--yes")
    assert stat.S_IMODE(rig.settings.stat().st_mode) == 0o640


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("malformed.json", "line 2 is not valid JSON"),
        ("with_comments.jsonc", "line 2 is not valid JSON"),
        ("duplicate_keys.json", "appears twice"),
    ],
)
def test_input_that_cannot_be_parsed_exactly_writes_nothing(
    rig: Rig, name: str, message: str
) -> None:
    rig.seed(name)
    before = rig.settings.read_bytes()
    for uninstall in (False, True):
        code, _, err, _ = rig.run("--yes", uninstall=uninstall)
        assert code == 1 and message in err
        assert rig.settings.read_bytes() == before and rig.listing() == ["settings.json"]


# --- the installed command ------------------------------------------------------------------


def test_the_command_is_the_absolute_path_quoted(rig: Rig) -> None:
    spaced = rig.base / "my bin"
    spaced.mkdir(mode=0o755)
    spaced.chmod(0o755)
    exe = spaced / "agent-desk"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    rig.run("--yes", argv0=str(exe))
    assert entries(rig.settings)[0] == f"'{exe}' hook PermissionRequest"


def test_no_installed_executable_refuses(rig: Rig) -> None:
    code, _, err, _ = rig.run("--yes", argv0="/somewhere/__main__.py")
    assert code == 1 and "Could not find an installed agent-desk" in err
    assert not rig.config.exists()


def test_an_executable_writable_by_group_is_refused(rig: Rig) -> None:
    rig.exe.chmod(0o775)
    code, _, err, _ = rig.run("--yes")
    assert code == 1 and "group or others" in err and not rig.config.exists()


def test_an_executable_in_a_writable_directory_is_refused(rig: Rig) -> None:
    rig.exe.parent.chmod(0o777)
    code, _, err, _ = rig.run("--dry-run")
    assert code == 1 and "the folder" in err
    rig.exe.parent.chmod(0o755)


def test_an_executable_below_a_writable_ancestor_is_refused(rig: Rig) -> None:
    # a folder higher up that others can write lets them rename the one below and swap the binary
    open_dir = rig.base / "open"
    inner = open_dir / "inner"
    inner.mkdir(parents=True)
    open_dir.chmod(0o777)
    inner.chmod(0o755)
    exe = inner / "agent-desk"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    try:
        code, _, err, _ = rig.run("--dry-run", argv0=str(exe))
    finally:
        open_dir.chmod(0o755)
    assert code == 1 and "the folder" in err and str(open_dir) in err


def test_a_sticky_folder_owned_by_root_is_not_a_reason_to_refuse() -> None:
    tmp = Path("/tmp")
    info = tmp.stat()
    if not (info.st_mode & stat.S_ISVTX and info.st_uid == 0):
        pytest.skip("this system's /tmp is not a sticky folder owned by root")
    work = Path(tempfile.mkdtemp(dir=tmp))
    try:
        work.chmod(0o755)
        exe = work / "agent-desk"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        check_not_replaceable(exe)  # does not raise
    finally:
        shutil.rmtree(work)


def test_an_executable_of_another_user_is_refused(rig: Rig) -> None:
    code, _, err, _ = rig.run("--yes", uid=os.getuid() + 1)
    assert code == 1 and err.startswith(f"Refusing: {rig.exe} belongs to another user")
    assert not rig.config.exists()


# --- --project ------------------------------------------------------------------------------


def test_project_scope_finds_the_root_from_a_nested_directory(rig: Rig) -> None:
    project = rig.base / "proj"
    (project / ".git").mkdir(parents=True)
    nested = project / "a" / "b"
    nested.mkdir(parents=True)
    code, _, _, _ = rig.run("--yes", "--project", cwd=nested)
    target = project / ".claude" / "settings.local.json"
    assert code == 0 and len(entries(target)) == 7 and not rig.config.exists()


def test_project_scope_scans_the_user_file_for_a_foreign_hook(rig: Rig) -> None:
    rig.seed("foreign_permission_request.json")
    project = rig.base / "proj"
    (project / ".claude").mkdir(parents=True)
    code, out, err, _ = rig.run("--yes", "--project", cwd=project, interactive=False)
    assert code == 1 and FOREIGN in out and "--permission-hook" in err


def test_project_scope_without_a_project_is_an_error(rig: Rig) -> None:
    code, _, err, _ = rig.run("--yes", "--project")
    assert code == 1 and "No project found" in err


def test_the_home_directory_is_never_a_project(rig: Rig) -> None:
    rig.config.mkdir()
    sub = rig.home / "sub"
    sub.mkdir()
    code, _, err, _ = rig.run("--yes", "--project", cwd=sub)
    assert code == 1 and "No project found" in err


def test_the_config_dir_variable_moves_the_user_file(rig: Rig) -> None:
    custom = rig.base / "custom"
    assert ih.user_settings({"CLAUDE_CONFIG_DIR": str(custom), "HOME": "/x"}) == (
        custom / "settings.json"
    )
    assert ih.user_settings({"HOME": "/x"}) == Path("/x/.claude/settings.json")


# --- uninstall ------------------------------------------------------------------------------


def test_install_then_uninstall_restores_the_file_on_disk(rig: Rig) -> None:
    rig.seed("other_hooks.json")
    original = rig.settings.read_bytes()
    rig.run("--yes")
    code, _, _, _ = rig.run("--yes", uninstall=True)
    assert code == 0 and rig.settings.read_bytes() == original


def test_uninstall_asks_for_confirmation(rig: Rig) -> None:
    rig.seed("already_installed.json")
    before = rig.settings.read_bytes()
    code, out, _, prompts = rig.run(uninstall=True, answers=["n"])
    assert code == 1 and rig.settings.read_bytes() == before and len(prompts) == 1
    assert "-" in out
    code, _, _, _ = rig.run(uninstall=True, answers=["y"])
    assert code == 0 and entries(rig.settings) == []
    assert any(n.endswith(".bak") for n in rig.listing())


def test_uninstall_dry_run_and_no_terminal(rig: Rig) -> None:
    rig.seed("already_installed.json")
    before = rig.settings.read_bytes()
    code, out, _, _ = rig.run("--dry-run", uninstall=True)
    assert code == 0 and "---" in out and rig.settings.read_bytes() == before
    code, _, err, _ = rig.run(uninstall=True, interactive=False)
    assert code == 1 and "--yes" in err


def test_uninstall_with_nothing_to_remove_says_so(rig: Rig) -> None:
    rig.seed("other_hooks.json")
    code, out, _, _ = rig.run("--yes", uninstall=True)
    assert code == 0 and "Nothing to change" in out and rig.listing() == ["settings.json"]


def test_uninstall_without_a_file_says_so_and_creates_nothing(rig: Rig) -> None:
    code, out, _, _ = rig.run("--yes", uninstall=True)
    assert code == 0 and "Nothing to change" in out and not rig.config.exists()


def test_uninstall_project_scope(rig: Rig) -> None:
    project = rig.base / "proj"
    (project / ".git").mkdir(parents=True)
    rig.run("--yes", "--project", cwd=project)
    code, _, _, _ = rig.run("--yes", "--project", cwd=project, uninstall=True)
    assert code == 0
    assert json.loads((project / ".claude" / "settings.local.json").read_text()) == {}


def test_uninstall_needs_no_installed_executable(rig: Rig) -> None:
    rig.seed("already_installed.json")
    code, _, _, _ = rig.run("--yes", uninstall=True, argv0="/somewhere/__main__.py")
    assert code == 0


# --- hostile text and the other languages ---------------------------------------------------

HOSTILE = "evil\x1b[31m\x07‮​" + "A" * 10_000


def test_a_hostile_command_is_escaped_and_capped_everywhere_it_is_shown(rig: Rig) -> None:
    rig.config.mkdir()
    text = {"hooks": {"PermissionRequest": [{"hooks": [{"type": "command", "command": HOSTILE}]}]}}
    rig.settings.write_text(json.dumps(text, indent=2) + "\n")
    rig.settings.chmod(0o600)
    code, out, err, prompts = rig.run(answers=["keep", "n"])
    shown = out + err + "".join(prompts)
    assert code == 1
    for bad in ("\x1b", "\x07", "‮", "​"):
        assert bad not in shown
    assert "\\x1b" in shown and "\\u202e" in shown
    assert "A" * 3000 not in shown and "more)" in shown


def test_nothing_is_logged(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    rig.config.mkdir()
    rig.settings.write_text(
        json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": HOSTILE}]}]}})
        + "\n"
    )
    with caplog.at_level(0):
        rig.run("--yes")
    assert caplog.records == []


@pytest.mark.parametrize("loc", LOCALES)
def test_every_locale_renders_prompts_notes_and_refusals_with_no_placeholder_left(
    rig: Rig, loc: str
) -> None:
    rig.seed("foreign_permission_request.json")
    texts: list[str] = []
    for args, uninstall, argv0, interactive in [
        (("--dry-run",), False, None, True),
        ((), False, None, True),
        (("--yes",), False, None, False),
        (("--yes",), False, "/x/__main__.py", True),
        ((), False, None, False),
        (("--yes", "--project"), False, None, True),
        (("--yes",), True, None, True),
    ]:
        code, out, err, prompts = rig.run(
            *args,
            loc=loc,
            uninstall=uninstall,
            argv0=argv0,
            interactive=interactive,
            answers=["keep", "n"],
        )
        texts += [out, err, *prompts]
    rig.seed("disable_all_hooks.json")
    texts += rig.run("--dry-run", loc=loc, argv0=str(rig.exe))[1:3]
    rig.seed("malformed.json")
    texts += rig.run("--yes", loc=loc)[1:3]
    joined = "\n".join(texts)
    assert joined.strip()
    assert not re.search(r"\{[a-z_]+\}", joined)


def test_the_catalogs_have_the_same_keys() -> None:
    from agent_desk.i18n import _catalog

    keys = {loc: set(_catalog(loc)) for loc in LOCALES}
    assert keys["en"] == keys["pt-BR"] == keys["es"]


# --- the command line -----------------------------------------------------------------------


def test_the_cli_runs_install_hooks_end_to_end(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(rig.config))
    monkeypatch.setattr(sys, "argv", [str(rig.exe)])
    assert main(["install-hooks", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "agent-desk" in out and not rig.config.exists()
    assert main(["install-hooks", "--yes"]) == 0
    assert len(entries(rig.config / "settings.json")) == 7
    assert main(["uninstall-hooks", "--yes"]) == 0
    assert entries(rig.config / "settings.json") == []


def test_the_cli_refuses_without_a_terminal_or_yes(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(rig.config))
    monkeypatch.setattr(sys, "argv", [str(rig.exe)])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["install-hooks"]) == 1
    assert "--yes" in capsys.readouterr().err
    assert not rig.config.exists()


def test_the_cli_rejects_a_bad_permission_hook_choice() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["install-hooks", "--permission-hook", "maybe"])
    assert exit_info.value.code == 2


def test_uninstall_has_no_permission_hook_option() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["uninstall-hooks", "--permission-hook", "keep"])
    assert exit_info.value.code == 2
