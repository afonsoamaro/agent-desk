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
- [ ] Workflow triggers on PR and push to the default branch
- [ ] The job runs `make check`, not its steps
- [ ] Third-party actions pinned by SHA with the version in a comment; GitHub's by major
- [ ] `dependabot.yml` covers both ecosystems
- [ ] The workflow has run and is green

## Dependencies
- FN-00
- FN-00b
