# [FN-01] Scaffold: package layout, CLI, theme, i18n, telemetry, plugin groups

## Type
Functional · infra

## Description
Lay down the skeleton every later issue plugs into, including the items that are cheap now and a sweep later: theme tokens, three locales, OpenTelemetry, and the plugin entry-point groups.

## Requirements
- Package modules: `core/` (queue, view host, registry), `agents/`, `inputs/`, `displays/`, `views/`, `cli.py`, `theme.py`, `i18n.py`, `telemetry.py`, `paths.py`.
- **Entry-point groups** declared and loaded by a registry: `agent_desk.agents`, `agent_desk.inputs`, `agent_desk.displays`, `agent_desk.views`, `agent_desk.sources`. A plugin that fails to import is reported and skipped, never crashes the process.
- **CLI** `agent-desk` (argparse) with subcommands stubbed: `run`, `hook`, `devices`, `setup`, `open`, `remap`, `install-hooks`, `uninstall-hooks`, `service`, `preview`. `--version` works.
- **Theme**: `theme.py` holds every color, font, size and spacing token, with a light and a dark palette written by hand. Bundle an open-licensed monospace font (with its license file) so rendering does not depend on system fonts.
- **i18n**: message files `messages/en.json`, `messages/pt-BR.json`, `messages/es.json`, one loader, locale from config or the system. Plural and interpolation support chosen here and documented (the library choice is part of this issue).
- **Telemetry**: OpenTelemetry tracer with a console exporter by default; `OTEL_EXPORTER_OTLP_ENDPOINT` switches to OTLP. No span is exported anywhere unless configured.
- **Paths**: config dir (`~/.config/agent-desk`), data dir (decision log), runtime dir for the socket with a path short enough for macOS (104-byte limit on unix socket paths).
- `agent-desk preview <view> --out <dir>` renders a view's mock frames to PNG (used by PP issues).

## Acceptance Criteria
- [ ] `agent-desk --version` and `agent-desk --help` work after `uv sync`
- [ ] The registry loads a dummy plugin from each group in tests, and a broken plugin is skipped with a logged error
- [ ] `theme.py` is the only module with color literals (a test greps the package)
- [ ] The three message files exist with identical keys (a test enforces it)
- [ ] Telemetry emits to the console by default and to OTLP only when the env var is set
- [ ] The runtime socket path stays under 104 bytes for a long home directory (test)
- [ ] `make check` green

## Dependencies
- FN-00b

---

# Implementation Plan

## Prerequisites
- FN-00 and FN-00b are `done`. Work happens on `feat/FN-01-scaffold` (already created). Uncommitted verification records from FN-00b may be in the tree; leave them alone.
- Re-verify on PyPI at implementation time, never from memory: `opentelemetry-exporter-otlp-proto-http` (new runtime dependency, pin it to the same version as `opentelemetry-sdk`, 1.45.1 if it exists) and the latest JetBrains Mono release (`gh api repos/JetBrains/JetBrainsMono/releases/latest`).
- `make check` from FN-00 is the gate. Run it once at the end.

## Reusable Code Found
- Nothing in `src/` besides `__version__` in `src/agent_desk/__init__.py`. The scaffold is the first real code.
- `Makefile`, `pyproject.toml` (ruff `E,F,I,UP,B,SIM`, mypy strict with `mypy_path = "src"`, `testpaths = ["tests"]`) and `tests/test_smoke.py` set the conventions: type hints everywhere, English comments and logs, tests as typed functions.
- `.env.example` already names `OTEL_*` and `AGENT_DESK_CONFIG`; this issue adds `AGENT_DESK_LOCALE` there.

## Knowledge Registry
- registro: `~/.claude/knowledge/macos.md` ("Socket Unix em caminho longo dá `ENAMETOOLONG`"): the 104-byte limit is real on macOS. `paths.py` must keep the socket path short and independent of `$HOME`.
- registro: portfolio `CLAUDE.md`, sections "Internacionalização" and "Tema e design tokens": three locales from day one, the ICU-style message shape (plural and interpolation), no literal colors outside the token module, light and dark written by hand.
- registro: `~/Code/afonsoamaro/.claude/knowledge/python-runtime.md`: nothing applies yet, but the exception-with-keyword-only-`__init__` entry applies if a custom exception is added (do not add one here).
- The Python i18n library question is not answered by the registry (its i18n entries are about JS). Decided below.
- Implementers read, before starting: `~/.claude/docs/git.md` (no commits without asking) and the macOS entry above for `paths.py`.

## Architecture Decisions
- **i18n without a dependency.** JSON files, one loader. Interpolation is `str.format_map` with named fields (`"Hello {name}"`). Plural is an object keyed by CLDR category: `{"one": "{count} device", "other": "{count} devices"}`. Categories supported: `one` and `other`, which is all that `en`, `pt-BR` and `es` need in practice. Rules: `en` and `es` use `one` when `count == 1`; `pt-BR` uses `one` when `count` is 0 or 1 (CLDR for Portuguese). A missing key falls back to `en`, then to the key itself. Reason: three locales and two plural categories do not justify a dependency, and the message files stay ICU-compatible in spirit if a library replaces the loader later. Document this in the README under a new "Internationalization" heading.
- **Telemetry writes to stderr, never stdout.** `agent-desk hook` prints its answer to Claude Code on stdout (FN-04); a console exporter on stdout would corrupt it. The default console exporter is `ConsoleSpanExporter(out=sys.stderr)`.
- **Exporter selection, one function `select_exporter(env)`**: `OTEL_EXPORTER_OTLP_ENDPOINT` non-empty → OTLP over HTTP (`opentelemetry-exporter-otlp-proto-http`, new dependency); else `OTEL_TRACES_EXPORTER` = `console` (default when unset or empty) → console on stderr; `none` → no exporter. Anything else → console plus one logged warning. Console uses `SimpleSpanProcessor`, OTLP uses `BatchSpanProcessor`. The function takes a `Mapping[str, str]` so tests never touch the real environment.
- **No global OTel state in `setup_telemetry`.** It builds and returns a `TracerProvider`; callers get a tracer from it. Tests then do not trip OpenTelemetry's "provider already set" warning.
- **Registry takes injectable entry points.** `load_group(group, entry_points=None)`; when `None` it calls `importlib.metadata.entry_points(group=group)`. Tests pass `importlib.metadata.EntryPoint(name, value, group)` objects that point at small modules in `tests/plugins/`. A plugin that raises any `Exception` on `load()` is logged with `logging.getLogger("agent_desk.registry").error(...)`, including the plugin name and group, and skipped.
- **Theme has the portfolio's three axes in a small form.** `Mode` (`light`, `dark`), `Palette` (frozen dataclass of colors, one hand-written palette per mode), and `Material` (frozen dataclass: `radius`, `border_width`, `padding` scale). One color scheme (`default`) now; the dataclass shape lets another scheme arrive without touching views. Tokens use the shared names: `background`, `foreground`, `primary`, `muted`, `destructive`, `border`, plus `success` and `warning`. Fonts and sizes are tokens too (`font_path(weight)`, a `FontSizes` dataclass). Colors are `"#rrggbb"` strings so Pillow takes them directly.
- **Font:** JetBrains Mono (OFL 1.1), `Regular` and `Bold` TTFs plus `OFL.txt`, under `src/agent_desk/assets/fonts/`, found through `importlib.resources`. uv_build packages everything under the module directory, so no extra build config; the Verification step proves it by listing the wheel.
- **Paths.** Config dir: `$XDG_CONFIG_HOME/agent-desk` or `~/.config/agent-desk`; `AGENT_DESK_CONFIG` overrides the file path, not the dir. Data dir: `$XDG_DATA_HOME/agent-desk` or `~/.local/share/agent-desk`. Runtime dir for the socket: `$XDG_RUNTIME_DIR/agent-desk` when set and the resulting socket path is under 100 bytes, else `/tmp/agent-desk-<uid>`. Socket file name `d.sock`. The limit constant is 104 with a 4-byte margin. `paths.py` only computes paths and has no side effects: creating directories with mode 0700 and checking ownership belongs to FN-04.
- **Locale resolution:** `AGENT_DESK_LOCALE` first, then `locale.getlocale()[0]`, then `LANG`; `pt*` → `pt-BR`, `es*` → `es`, everything else `en`. Config-file locale arrives with FN-08 and slots in before the environment lookup.
- **CLI strings come from the message files**, including `--help` text and the "not implemented" message of the stubs. Stubs print the message to stderr and return exit code 2. Entry point: `[project.scripts] agent-desk = "agent_desk.cli:main"`.
- **`preview` contract:** a view exposes `mock_frames() -> dict[str, PIL.Image.Image]` (name → frame). `agent-desk preview <view> --out <dir>` loads the view by name from the `agent_desk.views` group, writes `<dir>/<frame-name>.png`, creates the dir if needed, and exits 1 with a localized message if the view is unknown. A `Protocol` named `View` lives in `core/views.py` with only this method for now; FN-06 extends it.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/paths.py` | Config, data and runtime paths, socket path guard |
| `src/agent_desk/i18n.py` | Locale resolution, message loader, `t()` with interpolation and plural |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | Message catalogs, identical keys |
| `src/agent_desk/theme.py` | All color, font, size, spacing and material tokens |
| `src/agent_desk/assets/fonts/JetBrainsMono-Regular.ttf`, `JetBrainsMono-Bold.ttf`, `OFL.txt` | Bundled font and its license |
| `src/agent_desk/telemetry.py` | `select_exporter`, `setup_telemetry` |
| `src/agent_desk/core/__init__.py`, `core/registry.py`, `core/views.py` | Plugin registry and the `View` protocol |
| `src/agent_desk/agents/__init__.py`, `inputs/__init__.py`, `displays/__init__.py`, `views/__init__.py` | Empty packages, one-line docstring each |
| `src/agent_desk/cli.py` | argparse CLI, stubs, `preview` |
| `tests/test_registry.py`, `test_cli.py`, `test_theme.py`, `test_i18n.py`, `test_telemetry.py`, `test_paths.py`, `test_preview.py` | One file per module |
| `tests/plugins/__init__.py`, `tests/plugins/dummy.py` | Dummy plugin objects and one module that raises on import |

### src/agent_desk/core/registry.py
- `GROUPS` tuple with the five group names. `load_group(group, entry_points=None) -> dict[str, object]` as in the decisions. Import `logging`, `importlib.metadata`. Return a dict by entry-point name; a duplicate name keeps the first and logs a warning.
- `load_all() -> dict[str, dict[str, object]]` loops `GROUPS`.

### src/agent_desk/theme.py
- Frozen dataclasses with `slots=True`. Provide `get_theme(mode: Mode) -> Theme`. Write both palettes by hand starting from the accent hue; in dark the accent is lighter than in light, not inverted. Contrast: body text on background at least 4.5:1, asserted in a test with a small luminance function in the test file.
- This is the only file with hex literals.

### src/agent_desk/i18n.py
- `t(key: str, locale: str | None = None, **params: object) -> str`. A plural value is a dict; `count` is a required param for it. Catalogs load once per locale with `functools.cache` through `importlib.resources`.
- Keys are flat dot-separated strings, e.g. `cli.description`, `cli.not_implemented`, `cli.cmd.run.help`, `preview.unknown_view`, `preview.written`. Include a `devices.count` plural entry so the plural path has a real key and a test.

### src/agent_desk/telemetry.py
- As decided. `setup_telemetry(env: Mapping[str, str] | None = None) -> TracerProvider` defaults to `os.environ`. Resource: `service.name` from `OTEL_SERVICE_NAME`, default `agent-desk`.

### src/agent_desk/paths.py
- `config_dir()`, `config_file()`, `data_dir()`, `runtime_dir()`, `socket_path()`; each takes an optional `env: Mapping[str, str]` and `uid: int` for tests. Raise nothing; fall back to `/tmp/agent-desk-<uid>` when the runtime dir is too long.

### src/agent_desk/cli.py
- `build_parser()` and `main(argv: Sequence[str] | None = None) -> int`. Subparsers in this order: `run`, `hook` (positional `event`), `devices`, `setup`, `open`, `remap` (`--factory`), `install-hooks`, `uninstall-hooks`, `service` (positional `action` choices `install`, `uninstall`), `preview` (positional `view`, required `--out`). `--version` prints `agent-desk <__version__>`.
- Stubs return 2 with the localized not-implemented message.

### tests
- `test_registry.py`: one dummy plugin per group loads (`dict` has the name); the broken plugin is skipped, and `caplog` holds an ERROR record naming it; other plugins in the same group still load.
- `test_theme.py`: scan every `.py` under `src/agent_desk` except `theme.py` for `#[0-9a-fA-F]{3,8}\b` and `rgb\(`/`rgba\(`/`hsl\(`; assert none. Also the contrast check, and that `ImageFont.truetype(font_path("regular"), 12)` loads and draws a glyph.
- `test_i18n.py`: the three files have identical key sets and identical plural categories and placeholder names per key; `pt-BR` plural for 0 and 1 is `one`; `en` plural for 0 is `other`; unknown locale falls back to `en`; locale resolution cases.
- `test_telemetry.py`: default → console exporter, a span appears on stderr (`capsys`); endpoint set → `OTLPSpanExporter` instance and no stderr output; `none` → no exporter.
- `test_paths.py`: with `HOME` set to a 200-character path and a long `XDG_RUNTIME_DIR`, `len(str(socket_path()).encode()) < 104`; `AGENT_DESK_CONFIG` overrides the file.
- `test_cli.py`: `main(["--version"])` via `SystemExit(0)` and output; `--help` lists all ten subcommands; each stub returns 2.
- `test_preview.py`: dummy view registered through injected entry points writes the PNGs; unknown view returns 1. For this, `cli.main` accepts an optional `entry_points` argument threaded to the registry (keyword-only, default `None`).

## Files to Modify
| File | Changes |
|------|---------|
| `pyproject.toml` | Add `opentelemetry-exporter-otlp-proto-http` pin; `[project.scripts] agent-desk = "agent_desk.cli:main"` |
| `uv.lock` | Regenerated by `uv lock` (commit it; the registry says an explicit `git add` forgets the lockfile) |
| `.env.example` | Add `AGENT_DESK_LOCALE=` with a one-line comment |
| `README.md` | "Internationalization" section (loader, plural rule, how to add a key), "Plugins" section listing the five groups, the font license note, and the OTLP exporter dependency |
| `tests/test_smoke.py` | Leave as is |

## Data Requirements
None (no database). Message catalogs are the only data files.

## Implementation Order
Riskiest first: the pieces other issues depend on and the ones a wrong guess breaks quietly.
1. `paths.py` and `test_paths.py` (the 104-byte guard is the fragile one; run only this test file).
2. `core/registry.py`, `core/views.py`, `tests/plugins/`, `test_registry.py`.
3. `telemetry.py` and its dependency in `pyproject.toml`; `uv lock && uv sync --frozen`; `test_telemetry.py`.
4. Font download and `theme.py`, `test_theme.py`.
5. `i18n.py`, the three catalogs (write `en` first, then `pt-BR` and `es` with correct accents), `test_i18n.py`.
6. `cli.py`, `[project.scripts]`, `test_cli.py`, `test_preview.py`, empty packages.
7. `.env.example`, README.
8. `make check` once. Between steps, run only the test file of that step.

## Security Considerations
- `paths.py` computes only; the runtime dir is under a world-writable `/tmp` in the fallback, so FN-04 must create it 0700 and verify ownership before binding. Leave a one-line comment saying so.
- Telemetry: nothing leaves the machine unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Never log the endpoint value.
- A plugin is arbitrary code run at `load()`. The registry loads only installed entry points and does not accept paths; do not add a "load from directory" feature.
- Do not put any exception text from a plugin into user-facing output beyond the log.

## Pattern to Copy
- `tests/test_smoke.py` for test style (typed functions, no classes). For `pyproject.toml` additions follow the existing `[project]` and `[dependency-groups]` layout from FN-00. No sibling code exists in the repo for the rest.

## Verification
- Command: `make check` (lint, `mypy --strict src tests`, pytest, `uv build` all green; pytest reports at least 25 tests).
- Command: `uv run agent-desk --version` prints `agent-desk 0.1.0`; `uv run agent-desk --help` lists the ten subcommands; `uv run agent-desk run; echo $?` prints the message on stderr and `2`.
- Command: `AGENT_DESK_LOCALE=pt-BR uv run agent-desk --help` shows Portuguese text with accents.
- Command: `uv build && unzip -l dist/*.whl | grep -E "messages/.*json|JetBrainsMono|OFL"` lists the three catalogs and the font files (proves package data ships).
- Command: `uv run agent-desk hook x 2>/dev/null | wc -c` prints `0` (stdout stays clean).

## Out of Scope
- No real behavior in any subcommand beyond `--version`, `--help` and `preview`. No daemon, socket creation, config file parsing (FN-08), approval queue (FN-05), view host (FN-06), HID or display code.
- No ICU or gettext dependency, no babel.
- No real views; `views/` stays empty (PP issues and FN-06 fill it).
- No CI file, no Dependabot (FN-98).
- Do not create directories on disk from `paths.py`.
- Do not touch `LICENSE`, `.gitignore`, or the issue files other than this one.

## Checkpoint
- `Checkpoint: nao`
