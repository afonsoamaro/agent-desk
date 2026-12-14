# Contributing

agent-desk is a one-maintainer project, so support is best effort. Contributions that fit best: drivers for cheap hardware (a macro pad, a small USB screen), views, and adapters for agents other than Claude Code. For a larger change, open an issue first so we agree on the shape before you write it. Contributions are under the MIT licence of the repository.

## Setup

You need [uv](https://docs.astral.sh/uv/) 0.13.4 or newer in the 0.13 line (`required-version = ">=0.13.4,<0.14"` in `pyproject.toml` enforces it). uv installs Python 3.14 from `.python-version`; the project supports 3.14 only (`requires-python = ">=3.14,<3.15"`).

```
make install   # uv sync --frozen
make check     # lint, typecheck, test, build; stops at the first failure
```

CI runs the same `make check` on Linux, so also run the type check for that platform before you push. A `sys.platform` branch is checked differently on each system:

```
uv run mypy --strict --platform linux src tests scripts
```

| Target | Command |
|---|---|
| `lint` | `ruff check .` and `ruff format --check .` (ruff also formats the Python blocks inside Markdown) |
| `typecheck` | `mypy --strict` over `src`, `tests`, `scripts` and the example plugin |
| `test` | `pytest` |
| `build` | `uv build` (wheel and sdist), then a check of what the archives hold |

The Turing screen on macOS needs libusb (`brew install libusb`) to run, not to test.

## Layout

| Path | What lives there |
|---|---|
| `src/agent_desk/core/` | The contracts: events, inputs, displays, views, sources, providers, devices, and the plugin registry |
| `src/agent_desk/daemon/` | The daemon: socket, broker, approval queue, decision log, view host, virtual display wiring, sources |
| `src/agent_desk/agents/` | Agent adapters (Claude Code) |
| `src/agent_desk/inputs/` | Input drivers (the CH57x pad) |
| `src/agent_desk/displays/` | Display drivers (Turing, virtual) |
| `src/agent_desk/views/` | Views and the shared drawing code |
| `src/agent_desk/messages/` | The three string catalogs |
| `schema/v1/` | The neutral JSON Schema contract between agents and the daemon |
| `docs/` | [How it works](docs/how-it-works.md), the [plugin guide](docs/plugins.md) and `decisions/` |
| `issues/` | One planning file per issue, kept with the code |

## Plugin groups

| Group | Contract | Example entry point |
|---|---|---|
| `agent_desk.agents` | `schema/v1/*.json`, `agent_desk.core.events` | `agents/claude_code.py` |
| `agent_desk.inputs` | `agent_desk.core.inputs` | `ch57x = "agent_desk.inputs.ch57x:create_driver"` |
| `agent_desk.displays` | `agent_desk.core.displays` | `turing = "agent_desk.displays.turing:create_driver"` |
| `agent_desk.views` | `agent_desk.views.contract`, `agent_desk.core.views` | `usage = "agent_desk.views.usage:UsageView"` |
| `agent_desk.sources` | `agent_desk.core.sources` | `examples/file-drop-source/` |
| `agent_desk.providers` | `agent_desk.core.providers` | `docs/providers.md` |

Each contract is described in [docs/plugins.md](docs/plugins.md).

## Rules every change follows

- **Three catalogs for every string.** Anything a person reads, on a screen or in the CLI, comes from `src/agent_desk/messages/{en,pt-BR,es}.json` through `t("key", name=...)`. Add the key to all three files; a test fails if the key sets or placeholders differ. Logs and code comments stay in English.
- **Colors and sizes live in `theme.py`.** No color, font, radius or spacing literal in a view or a driver.
- **Logs are fixed texts.** A log call takes a constant message. It never carries tool input, a request key, a path, a device serial or a percentage, and it never logs an exception with its message (log the type name). `tests/test_log_hygiene.py` scans every logging call in the package.
- **Tests use fakes, never real hardware.** The pad, the screen, `launchctl`, the clock and the network are all replaced. A test that can only run on macOS skips elsewhere.
- **Security and parsing code comes with a mutation pass.** If you touch the hook, the socket, the page, the config reader or a parser, break the guard on purpose in a scratch copy and check that a test fails, then say so in the pull request.
- **A refactor does not change behavior.** If it did, it is a feature: separate commit.
- **Code and identifiers in English.** Pull request texts, commits, comments and docs too.

## Previewing

`agent-desk preview <view> --out <dir>` writes a view's mock frames to PNG files, with no device, daemon or agent. After pulling, run `uv sync --reinstall-package agent-desk` if `preview` does not find a view: an editable install records entry points when it is installed.

```
agent-desk preview approval --out frames
agent-desk preview usage --out frames
```

Look at the frames in both orientations and in the three languages (`AGENT_DESK_LOCALE=pt-BR` or `es`) before you ask for a review.

## Toolchain pins

- **Python stays on 3.14.** `hidapi`, needed by later non-macOS input drivers, has no cp315 wheel yet. Re-check before moving.
- **`.python-version` is 3.14.7.** Bump it when uv can resolve the newer patch release.
- **uv is 0.13.4 or newer in the 0.13 line**, and `uv_build` is pinned to the same range (`>=0.13.4,<0.14`). Bump both together.
- **Runtime dependencies are pinned exactly** in `pyproject.toml`: Pillow 13.0.0, numpy 2.5.4, pyserial 3.5, tomli-w 1.2.0, pyusb 1.3.1, opentelemetry-sdk and the OTLP HTTP exporter 1.45.2. The dev tools are pinned too: ruff 0.17.1, mypy 2.4.0, pytest 9.1.1. `uv.lock` is committed and CI installs with `--frozen`. Check PyPI for the current release before you change a pin.

## Pull requests

- Work on a branch (`feat/`, `fix/`, `chore/`, `docs/`), never on `main`.
- Run `make check` and the Linux type check above first. CI runs `make check` on pushes to `main`, so the local check is what gates a pull request.
- Open the pull request against `main`. It is merged with a merge commit, not squashed or rebased, so the branch keeps its commits.
- Describe what changed and why in a few plain sentences, and what you ran to check it. Do not paste commands from your own sessions, transcripts, decision logs or tokens anywhere in an issue or a pull request.
- A security problem goes to [SECURITY.md](SECURITY.md), not to a public issue.
