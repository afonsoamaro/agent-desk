# [FN-00] Quality baseline: the four checks, green on an empty repo

## Type
Functional · infra · **first issue, nothing starts before it**

## Description
Get agent-desk to a state where `make check` runs lint, typecheck, tests and the package build in one command, and all four pass on an empty project.

## Requirements

### The four checks

| Check | Command | Passing means |
|---|---|---|
| Lint | `uv run ruff check . && uv run ruff format --check .` | 0 errors, formatting clean |
| Typecheck | `uv run mypy --strict src tests` | 0 errors |
| Test | `uv run pytest` | at least one real smoke test passes |
| Build | `uv build` | wheel and sdist are produced |

### Pinned versions (verify against PyPI at implementation time, never from memory)

```
python             3.14.8   (.python-version and requires-python ">=3.14,<3.15")
uv                 0.12.10  (required-version in pyproject)
ruff               0.17.1
mypy               2.4.0
pytest             9.1.1
pillow             12.3.0
numpy              2.5.4
pyserial           3.5
tomli-w            1.2.0
opentelemetry-sdk  1.45.1
```

Python stays on 3.14 although 3.15.0 is current: `hidapi`, needed by later non-macOS input drivers, has no cp315 wheel yet. Re-check before installing (`uv pip index versions` or the PyPI JSON) and move to 3.15 if every wheel is there; record the decision in the README.

## Implementation plan

### Files to create
```
pyproject.toml         project metadata, deps, [dependency-groups] dev (ruff, mypy, pytest), tool config
.python-version        3.14.8
Makefile               lint, typecheck, test, build, check (check runs all four, failing fast)
src/agent_desk/__init__.py   __version__
tests/test_smoke.py    imports agent_desk and asserts on __version__
uv.lock
```

### Implementation order
1. `pyproject.toml` with a `src/` layout and the build backend uv recommends; dev tools in `[dependency-groups]`, not in an optional extra.
2. `uv lock` and `uv sync`.
3. ruff and mypy config in `pyproject.toml` (`strict = true`).
4. A smoke test that imports real project code.
5. `Makefile` with `check` calling the four targets in order.
6. Run `make check` and see four greens.

### Files to modify
```
README.md    how to run the checks
```

## Acceptance Criteria
- [ ] `make check` runs lint, typecheck, test and build in one command, all green
- [ ] mypy runs in strict mode with 0 errors
- [ ] The smoke test asserts on real project code
- [ ] `uv build` produces a wheel and an sdist
- [ ] Every dependency above is pinned to the version verified at implementation time; any deviation is explained in the README
- [ ] `.python-version` and `requires-python` agree

## Dependencies
None.

## Notes
The day-one items land in FN-01 (i18n with three locales, theme tokens, OpenTelemetry) and FN-98 (CI). There is no database, so there is no owner column to add.
