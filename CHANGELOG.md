# Changelog

All notable changes to agent-desk are recorded here. The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- A reserved corner is now a notch: frames keep their full size and draw around it, instead of giving up a whole band of rows or columns. Views see it as `ViewState.notch`; a view that draws in it is laid out beside it, as before.

## [1.0.0] - 2026-12-13

First release. macOS on Apple silicon, Python 3.14. The Turing screen driver is experimental on macOS.

### Approval console

- Claude Code permission requests reach agent-desk through hooks and wait for an answer from the pad or the virtual display. The terminal prompt keeps working, and any failure on agent-desk's side hands the request back to it. agent-desk never decides on its own.
- The neutral event schema (`schema/v1/`) and the Claude Code adapter that maps hook payloads to it.
- An approval queue and a decision log (`decisions-YYYY-MM.jsonl`, private files, no raw tool input).
- Always allow: a suggested permission rule can be accepted from the pad with a two-step confirmation.
- Decision sources: plugins that are shown the waiting requests and may answer them, enabled only by name in the config. A reference source is in `examples/file-drop-source/`.
- A key acts only on a request a display has accepted a frame for, and a held key or a repeat can no longer answer the request that follows.

### Pad

- Support for the CH57x pad (three keys and a knob, USB `1189:8890`) on macOS through IOKit, with no root.
- `agent-desk remap` writes a key map that macOS does not bind to media, volume or brightness, using `ch57x-keyboard-tool`, with a diff, a confirmation and a check of every control. `--factory` restores the factory map.
- While the daemon runs, the remapped keys are blocked from the focused app.

### Displays

- The virtual display: the console as a web page on `127.0.0.1`, guarded by a per-run token and strict header checks, with `agent-desk open`.
- The Turing Smart Screen 3.5" driver, over raw USB through libusb on macOS and the serial port elsewhere. Experimental on macOS.
- Rotation (0, 90, 180, 270) and a reserved corner for a damaged part of the glass, both applied on a config reload.
- Frames show the Claude Code session and week quota as percentages.
- `agent-desk preview <view> --out <dir>` renders frames to PNG with no device.

### Usage

- A usage view with today and the week per project, read from Claude Code's local transcripts, with an optional cost from your own price table.
- The quota indicator, fed by `agent-desk statusline`, a status line command that keeps two numbers and sends them to the daemon.
- Replaceable data providers for both.

### Setup and install

- `agent-desk devices` lists what each driver sees, and `agent-desk setup` walks through choosing the pad, the screen, its rotation, the bindings and the views, then writes the config once.
- A strict, trusted-file config at `~/.config/agent-desk/config.toml`, reloaded while the daemon runs.
- `agent-desk install-hooks` and `uninstall-hooks` edit Claude Code's settings with a diff, a backup and a confirmation, and only touch the hooks.
- `agent-desk service install` keeps the daemon running at login through a LaunchAgent, with `status`, `restart` and `uninstall`.
- English, Portuguese (pt-BR) and Spanish for every string.

### Safety

- The socket lives in a private directory and checks the peer's uid on both sides.
- The hook never prints anything unless a decision is `allow` or `deny`.
- No spans, logs or files carry commands, paths or transcript text, and nothing leaves the machine unless you set an OpenTelemetry endpoint.
- Private vulnerability reporting through [SECURITY.md](SECURITY.md).

[Unreleased]: https://github.com/afonsoamaro/agent-desk/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/afonsoamaro/agent-desk/releases/tag/v1.0.0
