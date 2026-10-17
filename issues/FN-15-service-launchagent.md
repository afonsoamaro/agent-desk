# [FN-15] `agent-desk service`: run at login on macOS

## Type
Functional · infra

## Description
Keep the daemon running without a terminal window, starting at login and restarting if it crashes.

## Requirements
- `agent-desk service install` writes a LaunchAgent plist for the current user (`RunAtLoad`, `KeepAlive` on crash, logs to the data dir) and loads it; `uninstall` unloads and removes it; `status` reports it.
- Uses the absolute path of the installed `agent-desk`.
- Explains the Input Monitoring permission for the process the LaunchAgent runs (FN-02's decision determines which binary needs it).
- Behind an interface so systemd (Linux) and a Windows service can be added later.

## Acceptance Criteria
- [ ] Plist generation tested against a snapshot
- [ ] Install / uninstall / status tested with a fake `launchctl`
- [ ] Manual check: after login the virtual display is reachable and a hook round trip works
- [ ] `make check` green

## Dependencies
- FN-04
- FN-02
