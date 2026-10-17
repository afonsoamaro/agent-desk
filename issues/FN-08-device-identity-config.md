# [FN-08] Device identity, `agent-desk devices` and the config file

## Type
Functional

## Description
Find devices wherever they are plugged in (hub, direct port, adapter) and keep the user's selection in a config file, so moving a cable never requires setup again.

## Requirements
- Match devices by USB identity: VID:PID, serial number when present, physical location only to disambiguate identical devices. Never by port path. (The CH57x pad reports no serial; the Turing LCD reports `USB35INCHIPSV2`.)
- `agent-desk devices` lists candidates per driver with identity, driver name and status (selected / available / unsupported).
- Config at `~/.config/agent-desk/config.toml`: devices (identity per role), display rotation, bindings overrides, enabled views, locale, plugin settings. Read with `tomllib`, written with `tomli-w`. `AGENT_DESK_CONFIG` overrides the path.
- Validation with clear messages; an invalid config keeps the last valid one running.
- Reload on file change without restarting.
- Hot-plug: a selected device that disappears and reappears is re-matched by identity; the virtual display keeps working meanwhile.

## Acceptance Criteria
- [ ] Identity matching tested with fixtures: same device on another port matches; two identical pads are told apart by location
- [ ] `devices` output covered by a snapshot test with fake drivers
- [ ] Invalid config does not replace a running valid one (test)
- [ ] Reload on change tested
- [ ] `make check` green

## Dependencies
- FN-02
