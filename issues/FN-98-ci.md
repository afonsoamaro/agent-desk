# [FN-98] CI running the same four checks

## Type
Functional · infra

## Description
CI runs `make check` on every pull request and push to the default branch: the same command as locally, nothing re-implemented.

## Requirements
- Triggers: `pull_request` and `push` to the default branch.
- Steps: `actions/checkout@v5`; `astral-sh/setup-uv` pinned by commit SHA with the version in a comment (resolve the latest release and its SHA at implementation time; annotated tags point to a tag object first), uv version from `required-version` in `pyproject.toml`; `actions/setup-python` with `python-version-file: .python-version`; `uv sync --locked`; `make check`.
- Runner: `ubuntu-latest` for the gate. macOS-only code paths are skipped there by marker; add a non-blocking `macos-latest` job only if it adds signal.
- No third-party network in the gate: transcripts, devices and the pad tool are all faked in tests.
- `dependabot.yml` for `uv` (pip ecosystem) and `github-actions`, weekly.

## Acceptance Criteria
- [x] Workflow triggers on PR and push to the default branch
- [x] The job runs `make check`, not its steps
- [x] Third-party actions pinned by SHA with the version in a comment; GitHub's by major
- [x] `dependabot.yml` covers both ecosystems
- [x] The workflow has run and is green

## Dependencies
- FN-00
- FN-00b

---

# Implementation Plan

## Prerequisites
- FN-00 and FN-00b are `done`: the repository is on GitHub and `make check` is green locally. Work on a new branch `feat/FN-98-ci` from `main`.
- No secrets, no other issue. The gate runs on `ubuntu-latest`.
- The local uv must satisfy `required-version` (`>=0.13.4,<0.14`). Any 0.13.x from 0.13.4 on works.

## Reusable Code Found
- `Makefile`: the target `check` (`lint typecheck test build`) is what CI runs. Nothing is re-implemented in the workflow.
- `pyproject.toml`: `[tool.uv] required-version = ">=0.13.4,<0.14"` is the single source of the uv version. The action reads it through `version-file`, so the workflow never needs an edit when the range moves.
- `.python-version` (`3.14.7`): read by `actions/setup-python` through `python-version-file`.
- `src/agent_desk/daemon/transport.py` is the only place with a platform branch (`darwin` and `linux`), and both are exercised by tests that run on Linux.

## Knowledge Registry
- Entries relied on (CI actions topic of the family registry): a third-party action is pinned by commit SHA with the version in a comment; the SHA comes from `gh api repos/<owner>/<repo>/commits/<tag> --jq .sha` (the `git/ref/tags` endpoint returns the tag object for annotated tags); `astral-sh/setup-uv` publishes no floating major tag; `version-file` makes it read the uv version from the repo; a green first run still needs its log and annotations read.
- Entry relied on (security scanning topic): Dependabot on a private repository set to "Labeled runner" without a runner of its own never runs. Its jobs wait 24 hours in the queue and end `cancelled`. The option has no API.
- Facts measured while planning (not in the registry yet): the issue text says `actions/checkout@v5`, but v7 is current and is what the other workflows use; `setup-uv` v10.3.3 (2026-10-28) is more than 24 hours old and its `action.yml` still has `version-file`, `enable-cache` and `python-version`.

## Architecture Decisions
- **One job, one command.** The job syncs the locked environment, then runs `make check`. No step re-implements lint, typecheck, test or build.
- **GitHub's own actions stay on a major** (`actions/checkout@v7`, `actions/setup-python@v7`). **The third-party action is pinned by SHA**: `astral-sh/setup-uv@68559e99cc807c1eb7e9238fd43a15bba460eec2 # v10.3.3`. This replaces the `@v5` in the requirements, which is stale.
- **`uv sync --locked`**, not `--frozen`: `--locked` fails if `uv.lock` does not match `pyproject.toml`, which is the drift the gate should catch. (`make install` keeps `--frozen` for local use.)
- **No macOS job in this issue.** The only platform branch is already covered on Linux, and the macOS-only input driver does not exist yet (FN-02). Add a non-blocking `macos-latest` job there, when macOS-only code arrives with its skip marker.
- **Permissions:** `contents: read` only, `persist-credentials: false` on checkout, no `pull_request_target`, no secrets. A newer push to the same ref cancels the older run (`concurrency`).
- **`dependabot.yml`** covers `uv` and `github-actions`, weekly. The `github-actions` entry matters because a SHA pin only moves when a pull request moves it.

## Files to Create
| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | The gate: runs `make check` on pull requests and pushes to `main` |
| `.github/dependabot.yml` | Weekly update pull requests for `uv` and `github-actions` |

### .github/workflows/ci.yml
Create it with exactly this content (comments included, they carry the reasons):

```yaml
name: CI

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      # GitHub's own actions stay on a major: GitHub owns the action and the runner.
      - uses: actions/checkout@v7
        with:
          persist-credentials: false

      # A third-party action is pinned by commit SHA with the version in the comment: a tag
      # can be moved by whoever publishes it, and this job runs with the repository token.
      # The uv version comes from `required-version` in pyproject.toml (highest match).
      - uses: astral-sh/setup-uv@68559e99cc807c1eb7e9238fd43a15bba460eec2 # v10.3.3
        with:
          enable-cache: true
          version-file: pyproject.toml

      - uses: actions/setup-python@v7
        with:
          python-version-file: .python-version

      # Fails when uv.lock and pyproject.toml disagree.
      - run: uv sync --locked

      # The same target that runs locally: lint, typecheck, test and build.
      - run: make check
```

### .github/dependabot.yml
Create it with exactly this content:

```yaml
version: 2
updates:
  # The workflow pins the third-party action by SHA, and a SHA only moves when a pull
  # request moves it. That is the case this entry unblocks.
  - package-ecosystem: github-actions
    directory: /
    schedule: { interval: weekly }

  - package-ecosystem: uv
    directory: /
    schedule: { interval: weekly }
```

## Files to Modify
| File | Changes |
|------|---------|
| `issues/_index.md` | FN-98 status `todo` → `planned` (done by the planner), then `done` after the workflow has run green |

Nothing else changes: do not touch `Makefile`, `pyproject.toml`, `.python-version` or any test.

## Data Requirements
None.

## Testing Strategy
- The workflow is its own test: the acceptance criterion "has run and is green" is checked on the pull request that adds it.
- Before pushing, validate both YAML files parse: `uv run python -c "import yaml,sys; [yaml.safe_load(open(f)) for f in ('.github/workflows/ci.yml','.github/dependabot.yml')]"` (PyYAML is not a dependency, so if the import fails use `ruby -ryaml -e 'ARGV.each{|f| YAML.load_file(f)}' .github/workflows/ci.yml .github/dependabot.yml` instead; do not add a dependency).

## Implementation Order
1. **Riskiest first: the gate on Linux.** Measured while planning, so a wrong first step is cheap: `make check` was run inside an official `python:3.14` Linux container with uv 0.13.4. Lint (0 errors), format, typecheck (0 errors in 55 files) and build pass. As **root** two tests fail for reasons that do not apply to the runner: `test_a_read_only_parent_does_not_raise_and_warns_once` (root ignores directory permissions) and `test_daemon_down_exits_0_with_empty_stdout_in_under_200_ms` (cold start slower than 200 ms in that container). As an ordinary user, with a venv created by that user, both pass in 3 of 3 runs (37 passed). The GitHub runner is not root, so expect green. Reproduce with: `docker run --rm --user 1001:1001 -e HOME=/tmp -e PATH=/tmp/.local/bin:/usr/local/bin:/usr/bin:/bin -v "$PWD":/srcro:ro python:3.14-bookworm sh -c 'mkdir /tmp/w && cd /srcro && tar cf - --exclude=.venv . | tar xf - -C /tmp/w && cd /tmp/w && pip install -q --user uv==0.13.4 && uv sync --locked -q && make check'`.
2. Create the branch `feat/FN-98-ci`, then `.github/workflows/ci.yml` and `.github/dependabot.yml` with the content above.
3. Validate the YAML (Testing Strategy).
4. Commit, push the branch and open a pull request. **Ask the owner before the commit and the push** (global rule: no git write without confirmation).
5. Read the run, not only its conclusion: `gh run list --workflow CI --branch feat/FN-98-ci --limit 1`, then `gh run view <id> --log` and the annotations. Fix a red run and push again.
6. After the merge, mark FN-98 `done` in `_index.md`.

## Security Considerations
- Workflow token is read-only (`contents: read`), checkout does not persist credentials, no secrets are used and none are needed, and the trigger is `pull_request` (not `pull_request_target`), so code from a fork never runs with write access.
- The only third-party action is pinned by commit SHA. The SHA was taken from `commits/<tag>`, not from the tag object.
- Nothing in the gate reaches the network beyond installing the locked dependencies: transcripts, devices and the pad tool are faked in tests.

## Pattern to Copy
- The full file contents are given above. They follow the CI shape the owner uses in other Python projects (checkout, setup-uv by SHA, setup-python from `.python-version`, `make check`). Copy the content in this plan, not a file from another repository.

## Verification
- Command: `gh run list --workflow CI --branch feat/FN-98-ci --limit 1 --json conclusion --jq '.[0].conclusion'` prints `success`.
- Command: `gh run view <id> --log | grep -E "make check|passed|All checks"` shows the run executed `make check` and its test count (the same 398 passed and 1 skipped as locally, modulo platform).
- Command: `grep -c "uses: astral-sh/setup-uv@[0-9a-f]\{40\} # v" .github/workflows/ci.yml` prints `1` (third-party action pinned by SHA with the version in a comment).
- Command: `grep -E "package-ecosystem: (uv|github-actions)" .github/dependabot.yml | wc -l` prints `2`.
- Manual check: the Dependabot job actually runs. This repository is private, so open Settings → Advanced Security and confirm "Runner type" is Standard (there is no API for it). A week later `gh run list --workflow "Dependabot Updates"` must not show runs ending `cancelled` after about 24 hours in the queue.

## Out of Scope
- No `macos-latest` job, no matrix of Python versions or operating systems, no release or deploy workflow.
- No edit to `Makefile`, `pyproject.toml`, `.python-version`, any test or `uv.lock`. If a test is flaky on the runner, report it to the owner; do not raise its threshold or skip it inside this issue.
- No branch protection or required-check setting (not available for a private repository on the free plan).
- No CodeQL, no coverage upload, no badge, no caching beyond `enable-cache`.
- Do not pin `actions/checkout` or `actions/setup-python` by SHA: GitHub's own actions stay on a major.

## Checkpoint
- `Checkpoint: nao`.
