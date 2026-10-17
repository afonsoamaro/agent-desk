# agent-desk

A physical desk companion for coding agents: approve prompts and watch usage from a macro pad and a small display.

Status: early scaffold. Only the quality baseline exists so far.

## Requirements

- [uv](https://docs.astral.sh/uv/) 0.12.10 (enforced by `required-version` in `pyproject.toml`)
- Python 3.14 (uv installs it from `.python-version`)

## Checks

```
make install   # uv sync --frozen
make check     # lint, typecheck, test, build; stops at the first failure
```

| Target | Command |
|---|---|
| `lint` | `ruff check .` and `ruff format --check .` |
| `typecheck` | `mypy --strict src tests` |
| `test` | `pytest` |
| `build` | `uv build` (wheel and sdist) |

## Version decisions

- **Python stays on 3.14.** 3.15.0 is out, but `hidapi`, needed by later non-macOS input drivers, has no cp315 wheel yet. Re-check before moving.
- **`.python-version` is 3.14.7, not 3.14.8.** 3.14.8 is released upstream, but uv 0.12.10 has no build for it yet, so it cannot resolve the pin. Bump when uv ships it.
- **Pillow is 13.0.0, not 12.3.0.** 13.0.0 is the current release on PyPI.
- All other pins match the versions verified on PyPI: ruff 0.17.1, mypy 2.4.0, pytest 9.1.1, numpy 2.5.4, pyserial 3.5, tomli-w 1.2.0, opentelemetry-sdk 1.45.1.
- **`uv_build` is pinned to `>=0.12.10,<0.13`**, matching the required uv, although 0.13.x exists on PyPI. Bump it together with `required-version`.
