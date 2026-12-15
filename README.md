![agent-desk](docs/header.png)

# agent-desk

A physical desk companion for coding agents. When Claude Code asks permission to run a command or edit a file, agent-desk shows the request on a small screen and lets you answer with three keys and a knob on a macro pad. Without hardware, the same console runs in a browser tab. It also shows how much of your Claude Code allowance you have used.

![The pad next to the Turing screen showing the week usage view](docs/kit.jpg)

The terminal prompt keeps working the whole time: the first answer wins, and if agent-desk is down, slow or confused, Claude Code asks you in the terminal as usual. agent-desk never decides on its own.

## Status

Version 1.0 for macOS on Apple silicon, with Python 3.14.

- The Turing screen driver is experimental on macOS. The virtual display is the supported screen.
- Linux and Windows are interfaces, not tested targets. The input driver reads the pad on macOS only, and the Turing driver's serial path for the other systems has not been checked on hardware.
- Claude Code is the only agent adapter that ships. The schema and the plugin groups are there for others.

## Hardware

You need none of it to try agent-desk. The virtual display is a web page served on your own machine.

| Device | Identity | Role | macOS | Notes |
|---|---|---|---|---|
| Virtual display | any browser | screen and keys | supported | `agent-desk open`, no hardware, loopback only |
| CH57x macro pad, three keys and a knob | USB `1189:8890` | keys and knob | supported after a one-time remap | `agent-desk remap` writes keys macOS leaves alone into the pad's firmware. Needs the Input Monitoring permission. |
| Turing Smart Screen 3.5" | USB `1a86:5722` | screen | experimental | Frames garble over the serial port on macOS, so the driver talks raw USB through libusb (`brew install libusb`). Plug it into a USB-A port: over USB-C to USB-C it does not power up. |

On Linux the Turing driver uses the serial port, and on Windows too; neither has been verified on hardware by this project. Details for each device are in [How it works](docs/how-it-works.md#the-pad-ch57x-on-macos).

## Quick start

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install agent-desk. uv fetches Python 3.14 itself.

   ```
   uv tool install git+https://github.com/afonsoamaro/agent-desk@v1.0.0
   agent-desk --version
   ```

2. Skip this step if you only want the browser. For the pad, install [`ch57x-keyboard-tool`](https://github.com/kriomant/ch57x-keyboard-tool) version 1.7.0 for macOS from its releases page and put it on your `PATH`. Then remap the pad, once. Out of the box it sends media keys, so every press would also play music or change the volume.

   ```
   agent-desk remap
   ```

   It validates the map, shows what it will write, asks (the default is No), writes, and has you press each control to check it. `agent-desk remap --dry-run` writes nothing and needs no pad.

3. For the pad, grant Input Monitoring to your terminal in System Settings > Privacy & Security > Input Monitoring, then quit and reopen the terminal. Without the permission, `agent-desk run` says which app needs it and keeps serving the browser page.

4. Pick your devices. `setup` asks one question at a time, shows a test frame on a screen before it keeps it, and writes the config once at the end. Every step can be skipped.

   ```
   agent-desk setup
   ```

5. Register the hooks in Claude Code. Look at the diff first: it is the exact bytes that will be written, and nothing is written without a yes. A backup of your settings comes first, and only the hooks change.

   ```
   agent-desk install-hooks --dry-run
   agent-desk install-hooks
   ```

6. Start the daemon and open the console.

   ```
   agent-desk run
   agent-desk open     # in another terminal
   ```

7. Ask Claude Code to do something that needs permission, and answer with key 1 (allow), key 2 (deny) or key 3 (leave it to the terminal), or with `1`, `2` and `3` on the page. The knob pages through a long command; with nothing pending, turn it to reach the usage view.

8. To keep the daemon running without a terminal window, start it at login and after a crash:

   ```
   agent-desk service install
   ```

   The service needs Input Monitoring for its own Python, not for your terminal. `agent-desk service status` prints which one.

To show your session and week allowance on every frame, point Claude Code's status line at `agent-desk statusline` (see [Quota indicator](docs/how-it-works.md#quota-indicator)). To remove the hooks, run `agent-desk uninstall-hooks`.

## What it never does

- It never answers a request on its own. A timeout, a shutdown, a session ending or the terminal answering first all hand the request back to Claude Code's own prompt.
- It sends no data off the machine. OpenTelemetry spans go to stderr unless you set `OTEL_EXPORTER_OTLP_ENDPOINT`. There are no analytics and no account.
- It logs no commands. The decision log keeps a hash of each request, never its text, and the daemon's own logs are fixed messages.
- It does not read your credentials. The quota numbers come from the status line payload Claude Code hands to a command, and the usage view reads your local transcripts read-only.

The page and the socket are guarded because they can approve a command: loopback only, a fresh token per run, strict header checks, a socket only you can open. What is protected and what is not is in [How it works](docs/how-it-works.md#daemon-and-hook) and [SECURITY.md](SECURITY.md).

## Screens

The virtual display, with the three keys, the knob and the keyboard shortcuts:

![The virtual display page in a browser](docs/virtual-display.png)

Two of the frames the screens draw, here at the 480x320 landscape size:

![An approval request for a short shell command](docs/frames/approval-short.png)

![The usage view for the week with a cost cell](docs/frames/usage-week-cost.png)

`agent-desk preview <view> --out <dir>` renders every frame of a view to PNG files with no device and no daemon.

## Write a plugin

agent-desk loads plugins from Python entry points in six groups: `agent_desk.agents`, `agent_desk.inputs`, `agent_desk.displays`, `agent_desk.views`, `agent_desk.sources` and `agent_desk.providers`. A plugin that fails to import is logged and skipped. A decision source is a full approver and runs only when your config names it. The contracts, a minimal `pyproject.toml` for each group and the fakes to test with are in [docs/plugins.md](docs/plugins.md). `examples/file-drop-source/` is a complete source.

## Documentation

- [How it works](docs/how-it-works.md): event schema, daemon and hook, hook installation, decision log, the virtual display's protections, the pad, the Turing screen, the service, setup, configuration, the usage view and the quota indicator.
- [Plugins](docs/plugins.md) and [data providers](docs/providers.md).
- [Decision records](docs/decisions/): why the pad is read through IOKit and ctypes, why keys are dropped after a screen change, where the quota comes from, and why decision sources run in the daemon.
- [CHANGELOG.md](CHANGELOG.md).

The planning documents are in the repository too: [`DISCOVERY.md`](DISCOVERY.md), [`SPECS.md`](SPECS.md) and one file per issue in [`issues/`](issues/).

## Contributing

Drivers for cheap hardware, views and adapters for other agents are the contributions that fit best. [CONTRIBUTING.md](CONTRIBUTING.md) has the setup, the one command that must pass (`make check`) and the rules every change follows. Report a vulnerability through [SECURITY.md](SECURITY.md), not a public issue.

## Credits and licence

- The Turing screen's wire protocol is adapted from [usb-lcd-dashboard](https://github.com/viktorkav/usb-lcd-dashboard) (MIT License, Copyright (c) 2026 ViktorKav). The attribution, the upstream commit and the license notice are in `src/agent_desk/displays/turing/protocol.py`. The GPL-3.0 `turing-smart-screen-python` library was not used: no code, import or bytes from it.
- Rendering uses JetBrains Mono (SIL Open Font License), bundled so output does not depend on system fonts. The licence text is `src/agent_desk/assets/fonts/OFL.txt`.

agent-desk is released under the [MIT licence](LICENSE). The bundled font is under the OFL. The notices for what the distribution bundles or derives from are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
