# [FN-11] `install-hooks` / `uninstall-hooks` for Claude Code

## Type
Functional · **security**

## Description
Register `agent-desk hook <event>` in the user's Claude Code settings without the user editing JSON by hand, and remove it cleanly.

## Requirements
- Target: the user-level Claude Code settings file; `--project` writes the project's local settings instead.
- Adds hook entries for `PermissionRequest`, `PostToolUse`, `PermissionDenied`, `Notification`, `Stop`, `SessionStart`, `SessionEnd`, each calling the absolute path of the installed `agent-desk`.
- Shows a diff and asks for confirmation; writes a timestamped backup first.
- Idempotent: running twice adds nothing. Entries are tagged so `uninstall-hooks` removes only its own.
- Warns when another `PermissionRequest` hook is already present: two approvers waiting on the same prompt is the situation to avoid; the user must choose.
- Never touches permission rules or other settings.

## Acceptance Criteria
- [ ] Install, re-install and uninstall tested on fixture settings files, preserving unrelated content byte for byte where JSON allows
- [ ] Backup written before any change
- [ ] Existing foreign `PermissionRequest` hook produces the warning and requires an explicit choice
- [ ] No write without confirmation (`--yes` for scripted use)
- [ ] `make check` green

## Dependencies
- FN-04

---

# Implementation Plan

## Prerequisites
- FN-04 is `done`: `agent-desk hook <event>` exists and the daemon answers it. Work on a new branch `feat/FN-11-install-hooks` from `main`.
- This issue edits a file that controls what Claude Code runs, so **no test, spike or manual check touches the owner's real `~/.claude/settings.json`**. Everything runs against fixtures and temporary directories through `CLAUDE_CONFIG_DIR`. The owner decides separately whether to run the real install afterwards; that is not part of any acceptance criterion.
- This issue has a **checkpoint** (see the end): the owner reviews a dry run on a copy of the real file before the write path is built.

## Reusable Code Found
- `src/agent_desk/hook.py` and `src/agent_desk/cli.py::main`: `agent-desk hook <event>` takes exactly two arguments and is dispatched before argument parsing, so the installed command stays fast. The event names it accepts are the Claude Code names, for example `PermissionRequest`.
- `src/agent_desk/daemon/transport.py::permission_wait`: the daemon waits 590 s by default and the hook waits 5 s more, below the 600 s default timeout Claude Code gives a command hook. The installed `PermissionRequest` entry states `timeout: 600` explicitly so a later change of the default cannot cut a pending approval short.
- `src/agent_desk/cli.py`: `COMMANDS` already lists `install-hooks` and `uninstall-hooks`; `build_parser` adds per-command options (`preview` is the pattern) and the `handlers` table is where they plug in. Both are stubs that exit 2 today, and `tests/test_cli.py` has them in its stub parametrization, which must come out.
- `src/agent_desk/displays/virtual/session.py`: the pattern for an atomic private write (temp file, `os.replace`), ownership and permission checks.
- `src/agent_desk/paths.py`: environment handling that takes an `env` mapping so tests never read the real one.
- `src/agent_desk/i18n.py` and the catalogs for every message and prompt.
- `tests/fixtures/claude/` for the fixtures folder convention; the new fixtures go in `tests/fixtures/claude_settings/`.

## Knowledge Registry
- Registry (Claude Code notes): the Edit tool refuses a symlinked file and breaks a hard link, and a `PermissionRequest` hook that blocks runs in parallel with the terminal prompt (the first answer wins). Both shape this issue: the writer must treat a symlinked settings file correctly, and "two approvers" is real, not hypothetical.
- Registry (Python runtime notes): `re.match` with `$` accepts a trailing newline, so every validator here uses `fullmatch`.
- Documentation consulted while planning (`code.claude.com/docs/en/hooks`): hooks live in `~/.claude/settings.json`, `.claude/settings.json` and `.claude/settings.local.json` and **merge** across them; the same handler defined in several files runs once; matching hooks run in parallel; a `matcher` is optional for `PermissionRequest` and `Notification`; the handler fields are `type`, `command`, `timeout` (seconds, default 600 for a command) and a few others; the shell form of `command` runs through `sh -c`. The documentation does **not** say whether an unknown field in a handler is rejected, so no marker field is added.
- Measured on the owner's real settings file while planning (read only): a regular file, mode 600, one link; `json.dumps(json.loads(text), indent=2, ensure_ascii=False) + "\n"` reproduces it byte for byte; it already has a `PermissionRequest` hook (a status notifier) and hooks for `Notification`, `PostToolUse`, `SessionStart`, `SessionEnd` and `Stop` from other tools. This is why the foreign-hook warning and the format-preserving writer are the core of the issue. The pattern for the real file is a candidate registry entry once validated.

## Architecture Decisions
- **Two layers.** `src/agent_desk/claude_settings.py` is pure: text in, text out, no file or terminal access, and it holds every rule that can go wrong. `src/agent_desk/install_hooks.py` is the thin flow: find the files, read, show the diff, ask, back up, write. The pure layer is what the tests and the mutation pass hammer.
- **The command is one string, shell form, with the path quoted by `shlex.quote`**: `'/abs/path/agent-desk' hook PermissionRequest`. Shell form works on every Claude Code version; exec form (`args`) would avoid quoting but needs a newer one. A path with spaces, quotes, `$` or backticks is covered by tests. The absolute path is the console script that launched this process (`sys.argv[0]` when it is an existing file named `agent-desk`), else `shutil.which("agent-desk")`; if neither exists (for example `python -m` from a checkout) the command refuses and says to install the tool first. A hook that points into a build directory is a hook that breaks silently.
- **The executable must not be writable by group or others, nor must its parent directory**, or the install refuses. The rule and the absolute-path lookup live in the shared `src/agent_desk/executable.py` (`installed_command(argv0, which)` and `check_not_replaceable(path, *, uid=None)` raising `UnsafeExecutable`), created by this issue; FN-09 and FN-15 import it, and FN-15 adds only the interpreter handling on top: a replaced binary under a `PermissionRequest` hook is a way to approve everything.
- **Our entries are recognized by their command, not by a marker.** An entry is ours when its command splits (with `shlex`) into an executable whose name is `agent-desk` and the arguments `hook <Event>` with a known event. This works for the shell form this tool writes and for an entry written by hand the same way. `uninstall-hooks` removes exactly those and nothing else.
- **Entries are added as a group of their own**, never mixed into a foreign group: `{"hooks": [{"type": "command", "command": "...", "timeout": 600}]}` appended to the event's list (the `timeout` only for `PermissionRequest`), with no `matcher`. If an entry of ours already exists for that event with the same command nothing changes (idempotent); with a different path (the tool was moved or reinstalled) its command is updated in place, and the diff shows it.
- **Uninstall prunes what it emptied**: a group left with no handlers, an event left with no groups, and the `hooks` object itself if nothing remains, so install followed by uninstall on a canonical file gives back the original bytes (a property test).
- **Format preservation by round trip, not by regex.** The pure layer parses with `json.loads` (rejecting duplicate keys through `object_pairs_hook`, since a duplicate silently drops data on write), detects the indent (2 or 4 spaces, or a tab), `ensure_ascii`, and the trailing newline, and checks that `dumps(loads(text))` with those settings equals `text`. When it does, writing the edited structure changes only what was edited. When it does not (comments, trailing commas, odd spacing, an unusual indent) the diff includes the formatting change, a note says so, and the confirmation covers it; an input that is not valid JSON at all is refused with the line and never written.
- **Four settings files are read, one is written.** `--user` (default) writes `$CLAUDE_CONFIG_DIR/settings.json` else `~/.claude/settings.json`; `--project` writes `.claude/settings.local.json` in the project root (the nearest parent of the current directory that has `.claude` or `.git`; none found is an error). The foreign `PermissionRequest` scan also reads the other user and project files, because hooks merge across them; plugin and managed hooks are not read and the message says so. `CLAUDE_CONFIG_DIR` is Claude Code's documented way to relocate its config directory; confirm it in the documentation at step 1.
- **A foreign `PermissionRequest` hook forces an explicit choice.** The tool cannot tell a status notifier from an approver, so any hook of that event that is not ours counts. Interactive: the diff is preceded by the list of those commands and a three-way question (`keep` both, `skip` the `PermissionRequest` entry and install the others, `abort`). Non-interactive: `--yes` alone refuses when one exists; `--permission-hook keep|skip` supplies the choice. Nothing is decided for the user.
- **Symlinks and hard links**: a symlinked settings file is written through to its target (the link survives, which a naive `os.replace` on the link would destroy); a file with more than one hard link is refused with a message, because replacing it would silently un-link it. The target keeps its mode and owner; a new file is created `0600` in a directory that is created if missing.
- **No write without confirmation.** Interactive confirmation shows the unified diff of the exact bytes to be written and asks `y/N`; anything but `y` writes nothing. `--yes` skips the question and still prints the diff. Without a terminal and without `--yes` the command refuses. `--dry-run` prints the diff and the notes and writes nothing, and takes precedence over `--yes`.
- **Backup first**, in the same directory as `settings.json.agent-desk-<UTC timestamp>.bak`, mode `0600`, written and flushed before the target is touched; if the backup cannot be written nothing is changed. Old backups are never deleted by this tool.
- **Never touches anything else**: permission rules, `model`, `statusLine`, plugins and every other key are carried through the round trip untouched; a test compares the parsed structure outside `hooks` before and after.
- **`disableAllHooks: true`** in any file read is reported as a note ("hooks are disabled in <file>; installing changes nothing until you enable them") and does not block the install.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/claude_settings.py` | The pure editing rules: parse, detect format, find ours and foreign hooks, plan install and uninstall, the diff |
| `src/agent_desk/install_hooks.py` | The flow behind `install-hooks` and `uninstall-hooks`: files, prompt, backup, atomic write |
| `tests/fixtures/claude_settings/*.json` | Fixture settings files (list below) |
| `tests/test_claude_settings.py` | The pure layer over the fixtures and property tests |
| `tests/test_install_hooks.py` | The flow in a temporary home with `CLAUDE_CONFIG_DIR`, a fake terminal and the permission cases |

Fixtures: `empty.json` (`{}`), `no_hooks.json` (other keys only, 2-space), `other_hooks.json` (hooks for other events from other tools), `foreign_permission_request.json` (a foreign `PermissionRequest` hook), `already_installed.json` (all seven of our entries), `moved.json` (our entries with an old path), `four_space.json`, `unicode.json` (non-ASCII text, `ensure_ascii=False`), `escaped_unicode.json` (the same with `\uXXXX` escapes), `no_trailing_newline.json`, `with_comments.jsonc` (a comment, to be refused or reformatted per rule), `duplicate_keys.json`, `malformed.json`, `disable_all_hooks.json`. Names are generic: no real command, project or person appears in any fixture.

### claude_settings.py
- Pattern to copy: `src/agent_desk/core/events.py` for frozen slotted dataclasses and small pure functions with a docstring that states the rule. Types: `Format(indent, ensure_ascii, trailing_newline, canonical)`, `Plan(new_text, changed, notes, foreign_permission_hooks)`. Functions: `parse(text) -> (data, Format)`, `is_ours(command) -> Event | None`, `foreign_permission_hooks(data) -> list[str]`, `plan_install(text, command_for, events, permission_hook)`, `plan_uninstall(text)`, `unified_diff(old, new, name)`. `command_for(event)` is passed in so the layer never touches the filesystem.
- The event list is one constant, in the order the issue gives: `PermissionRequest`, `PostToolUse`, `PermissionDenied`, `Notification`, `Stop`, `SessionStart`, `SessionEnd`.

### install_hooks.py
- Pattern to copy: `src/agent_desk/displays/virtual/session.py` for the atomic write and the file checks, and `src/agent_desk/cli.py::_open` for a command that prints localized messages to stderr and returns an exit code. The prompt reads from an injected input function so tests drive it; the real one is `input` and is used only when `sys.stdin.isatty()`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/cli.py` | Options: `--project`, `--yes`, `--dry-run`, `--permission-hook {keep,skip}` for `install-hooks`; `--project`, `--yes`, `--dry-run` for `uninstall-hooks`; handlers; `tests/test_cli.py`: remove both from the stub parametrization |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | Option help, the diff header, the prompts, every note and refusal |
| `README.md` | An "Installing the hooks" section: the command, what it writes, the foreign-hook choice, the backup, `--dry-run`, `uninstall-hooks`, and a sentence that the hooks of plugins and managed settings are not read |
| `issues/_index.md` | FN-11 `todo` to `planned` (done by the planner), then `done` |

Do not touch the hook itself (`hook.py`), the daemon, the views or any other settings key.

## Data Requirements
- The Claude Code settings file and its backups only. Nothing under the agent-desk data or config directories.

## Testing Strategy
- `tests/test_claude_settings.py`, over the fixtures:
  - Install on `empty.json`, `no_hooks.json` and `other_hooks.json` adds the seven entries and leaves every other key and every foreign hook byte for byte (the file is canonical, so the diff contains only added lines).
  - Install twice: the second plan changes nothing. Install over `moved.json` updates the paths and nothing else. Install over `already_installed.json` is a no-op.
  - Uninstall removes only our entries and prunes the groups, events and `hooks` object it emptied; **install then uninstall returns the original bytes** for every canonical fixture (property test over the fixtures and over generated settings objects).
  - A foreign `PermissionRequest` hook is reported with its command; `skip` installs the other six and leaves `PermissionRequest` alone; `keep` installs seven.
  - A foreign hook for another event is never touched even if it mentions `agent-desk` in an argument; a hook whose command is `agent-desk hook Stop --extra` or whose executable merely ends in `agent-desk-old` is not ours (the `is_ours` table).
  - Quoting: paths with a space, a single quote, a double quote, `$`, a backtick and a newline round trip through `shlex` to the same path.
  - Format: four-space indent, tabs, non-ASCII with and without escapes, no trailing newline, and a file with a comment are each either preserved exactly or reported as a formatting change; duplicate keys and malformed JSON are refused with a line and write nothing.
  - Everything outside `hooks` is equal before and after (parsed comparison) in every case.
  - `disableAllHooks: true` produces the note.
- `tests/test_install_hooks.py`, in a temporary home:
  - No write without confirmation: answer `n`, empty input and end of input all leave the file and the directory untouched (no backup either); `y` writes.
  - The backup exists, is `0600`, holds the original bytes and is written before the target changes (a test where the target write fails leaves the original intact and the backup present).
  - `--dry-run` prints the diff and writes nothing even with `--yes`; `--yes` without a terminal works; no terminal and no `--yes` refuses.
  - A foreign `PermissionRequest` hook with `--yes` and no `--permission-hook` refuses; with `keep` or `skip` it proceeds; interactively the three-way question is asked and `abort` writes nothing.
  - A symlinked settings file keeps being a symlink and the target changes; a file with two hard links is refused; a file with another owner or an unreadable one is refused with a message; a missing file and a missing directory are created `0600`.
  - `--project` finds the project root from a nested directory, writes `.claude/settings.local.json`, and scans the user file for a foreign hook; no project root is an error.
  - An executable or a parent directory writable by others is refused.
  - Hostile input: a settings file whose hook command contains control, bidi and 10,000 characters never breaks the diff, the prompt or the log (those strings are escaped for display and never logged).
  - The three locales render the prompts and notes; every placeholder is filled.
- Mutation pass (throwaway runner as in FN-07): remove the idempotence check, the pruning, the foreign-hook refusal, the `fullmatch` on the event, the duplicate-key rejection, the backup-before-write order, the confirmation gate, the symlink handling and the writable-executable check; each must break a test.

## Implementation Order
1. **Confirm the facts the plan relies on, against the documentation and the installed version** (`claude --version` was 2.1.317 while planning): the hook event names, the `matcher` being optional for `PermissionRequest`, the `timeout` field and its default, `CLAUDE_CONFIG_DIR`, and whether a settings file may contain comments. Write what was found into this issue under "Facts confirmed". If the settings schema has changed in a way that affects the entry shape, stop and report.
2. The fixtures and `claude_settings.py` with `tests/test_claude_settings.py` until green, riskiest first: the install-then-uninstall exactness and the format detection. Commit.
3. **Checkpoint (see below): a dry run on a copy of the owner's real settings file.** Stop and ask before building the write path.
4. Catalog keys; then `install_hooks.py`, the CLI options and the handlers, with `tests/test_install_hooks.py`. Commit.
5. README, then the mutation pass, then `make check` once at delivery and `uv run mypy --strict --platform linux src tests`.
6. Manual check in a **temporary** `CLAUDE_CONFIG_DIR` seeded with a copy of the real file: `install-hooks --dry-run`, `install-hooks` answering `n`, then `y`, again (idempotent), `uninstall-hooks`, and `diff` against the original; then `claude` started with that `CLAUDE_CONFIG_DIR` and a real `PermissionRequest` answered from `agent-desk open`. This last step is the only one that involves a running Claude Code, and it never reads the real settings file.

## Security Considerations
- The file this tool writes decides what runs before every tool call, so the safeguards are the point of the issue: no write without a visible diff and an explicit yes; a backup first; refusal on anything it cannot parse exactly; an executable that others can replace is refused; the user chooses what happens next to a hook they already have.
- A `PermissionRequest` hook can approve commands, so the installed command is an absolute path the user can read in the diff, never a bare name resolved through `PATH` at run time.
- Hook commands in the settings file are untrusted text when displayed: they are escaped with the shared `safe_text.visible` (control, invisible and bidi characters made visible, length capped; `src/agent_desk/safe_text.py`, created by this issue if no other has yet) in the diff header, the notes and the prompt, and never written to a log. Log lines are fixed texts.
- Symlink and hard-link handling stops the tool from silently replacing a dotfile link or detaching a shared file.
- No network access, no secret, and no write outside the settings directory of the chosen scope.

## Pattern to Copy
- `src/agent_desk/displays/virtual/session.py` (atomic private write, file checks), `src/agent_desk/core/events.py` (pure data and functions), `tests/test_web_open.py` (temporary home, permission and ownership cases) and the mutation runners used in FN-07 and FN-02.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 70 new tests.
- Command: `CLAUDE_CONFIG_DIR=$(mktemp -d) uv run agent-desk install-hooks --dry-run` prints a diff adding seven entries and writes nothing (`ls` of the directory is empty).
- Command: in a temporary directory seeded with `tests/fixtures/claude_settings/foreign_permission_request.json`, `install-hooks --yes` exits 1 naming the foreign hook; with `--permission-hook skip` it exits 0 and writes six entries; `uninstall-hooks --yes` afterwards restores the seeded bytes (`cmp`).
- Command: `uv run pytest tests/test_claude_settings.py tests/test_install_hooks.py -q` passes.
- Manual check: the temporary-directory sequence in step 6, ending with a real approval from the virtual display.

## Out of Scope
- Writing to the owner's real settings file from any test, spike or script, and running the real install; reading or changing plugin, managed or `.claude/settings.json` (shared) hooks.
- Permission rules, `allow` lists and any key other than `hooks`; exec-form (`args`) entries; Windows and Linux paths; other agents.
- A TUI, colors, or a way to edit entries one at a time; deleting old backups.

## Checkpoint
- `Checkpoint: sim`, after step 2 (the pure layer): run `install-hooks --dry-run` on a **copy** of the owner's real settings file in a temporary `CLAUDE_CONFIG_DIR` and show the diff, the notes and the foreign-hook list to the owner. The format-preserving rewrite and the foreign `PermissionRequest` handling are what decide whether this is safe to point at the real file; stop, run `check`, and ask before building the write path.

---

# Execution Notes

## Facts confirmed (against the hooks and settings documentation, Claude Code 2.1.322)
- The seven event names exist: `PermissionRequest`, `PostToolUse`, `PermissionDenied`, `Notification`, `Stop`, `SessionStart`, `SessionEnd`. An unknown event name in a file is a "Settings Warning" that skips only that entry.
- `matcher` is optional (omitted, empty or `*` matches all). The handler needs `type` and `command`; `timeout` is in seconds with a default of 600 for a command hook. Shell form runs through `sh -c` on macOS and Linux.
- Hooks from user, project and local settings merge, and the same handler defined in several files runs once.
- `CLAUDE_CONFIG_DIR` is documented as the place where settings, history and plugins are stored instead of `~/.claude`.
- **Settings files are strict JSON**: a `//` comment or a trailing comma is a syntax error that Claude Code reports at start. So a file with a comment is refused by this tool (it never rewrites it), which settles the open question of the plan.
- The project-local file is read and written at the git repository root when the session starts inside a repository (since 2.1.211), otherwise next to the starting directory. The plan's "nearest parent with `.claude` or `.git`" matches.

## Checkpoint result (after step 2)
A dry run of the pure layer on a copy of a real settings file (read only, the original untouched) showed: a canonical format (2 spaces, no escapes, trailing newline), one foreign `PermissionRequest` hook, `keep` adding seven separate groups after the existing ones, `skip` adding six, install then uninstall giving back the original bytes, and everything outside `hooks` equal. The owner approved building the write path.

## Mutation pass
30 changes applied one at a time to the pure layer, the flow, the executable check and the escaping; 29 broke a test. Two survivors were tests passing for the wrong reason (the executable owner check fires before the file's, with the same wording) and were tightened. The last survivor is equivalent: the temporary file is created with a looser mode and corrected by `fchmod` before any data is written.

## Not done
The final step of the manual check (starting a real Claude Code with the temporary `CLAUDE_CONFIG_DIR` and answering a real `PermissionRequest` from the virtual display) was not run; it needs the owner in an interactive session. The dry run, the foreign-hook refusal, `--permission-hook skip`, and the byte-for-byte restore after uninstall were run against the real command in temporary directories.

## Choices worth knowing
- A backup is written next to the path the owner named (the link, when the settings file is a symlink), not next to the link's target.
- Settings files are strict JSON for Claude Code, so a comment is refused instead of reformatted.
- Three older tests assume an English locale and fail under `LANG=pt_BR.UTF-8` on a clean `main` too; the `check` was run with `LANG=en_US.UTF-8`.
