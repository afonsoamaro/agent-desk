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
