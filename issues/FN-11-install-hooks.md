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
