# [FN-00b] Git repository and GitHub

## Type
Functional · infra

## Description
Version agent-desk and publish it to GitHub with the issues tracked there. The repository starts private and is opened in FN-99, after the publication checklist.

## Requirements
- `.gitignore` for Python and uv (`.venv/`, `dist/`, `__pycache__/`, `.env`, `.DS_Store`, local config and decision logs).
- `.env.example` with every variable the code reads (OpenTelemetry exporter settings, config path override), placeholder values only.
- `LICENSE` with MIT from the first commit: the project is meant to be open, and the license decides whether anyone may reuse it.
- Clean initial commit with explicit paths (never `git add .` or `-A`).
- `gitleaks git . -v` and `gitleaks dir . -v` clean before the first push.
- Private repository created and pushed; `issues/*.md` mirrored as GitHub issues with `_index.md` as the tracking issue.
- A working branch for the next issue.

## Acceptance Criteria
- [ ] `.gitignore`, `.env.example` and `LICENSE` (MIT) committed
- [ ] Both gitleaks scans clean
- [ ] Private repository exists and holds the initial commit
- [ ] Issues mirrored, `_index.md` as tracking issue
- [ ] Working branch created for the next issue

## Dependencies
- FN-00

## Notes
`gitleaks` dropped `detect` in v8.19; `git` and `dir` are the current subcommands. Planning text in this repository is read by strangers: describe patterns, never private infrastructure or other projects by name.

---

# Implementation Plan

## Prerequisites
- FN-00 is `done`: `make check` is green, `uv.lock` exists. Run `make check` once more at the end, since `.gitignore` changes can hide files the build needs.
- `gh auth status` shows an authenticated account (verified) and `gitleaks` 8.30.1 is installed (verified).
- The directory is not a git repository yet (verified), so there is no branch to leave and nothing to clean.

## Reusable Code Found
- `.gitignore` (from FN-00): already ignores `.venv/`, `dist/`, caches and `.env`. Extend it, do not rewrite it.
- `issues/*.md` and `issues/_index.md`: the exact bodies to mirror. No reformatting.
- Planning text is already free of other projects' names and local paths (grep run while planning: no hits), so the mirror can go out as is.

## Knowledge Registry
- `~/.claude/docs/git.md`: explicit `git add` paths only, branch off with the right tracking, `--force-with-lease`. Read before running git.
- `~/.claude/knowledge/git.md`: "`git add` explícito esquece o lockfile". Here that means `uv.lock` must be in the explicit list.
- `~/.claude/knowledge/security-scanning.md`: gitleaks `git`/`dir` usage and the `.gitleaksignore` fingerprint flow, in case a false positive shows up.
- Portfolio `CLAUDE.md`, "Git no portfólio": branch before the first commit of each task, `--no-ff` merge later. Does not apply to the initial commit on `main`.

## Architecture Decisions
- **Repo name `afonsoamaro/agent-desk`**, private, same owner as the other portfolio repos. Created with `gh repo create afonsoamaro/agent-desk --private --source . --remote origin` (no `--push`, the push is a separate confirmed step).
- **Default branch `main`**: `git init -b main`.
- **Env var names**, following the standards instead of inventing prefixes where a standard exists: `OTEL_SERVICE_NAME`, `OTEL_TRACES_EXPORTER`, `OTEL_EXPORTER_OTLP_ENDPOINT` (OpenTelemetry's own names), and `AGENT_DESK_CONFIG` for the config path override. FN-01 is the issue that wires telemetry and config; if it ends up reading another variable, FN-01 adds it to `.env.example` in the same change.
- **`.env.example` is a template only**: no value that looks like a secret, every line commented with what it does.
- **AI-assistant files stay out of the commit and out of `.gitignore`**: `CLAUDE.md`, `CLAUDE.local.md` and `.claude/` go in `.git/info/exclude`, per the git doc. None exist in this directory today, so this is a one-line safeguard.
- **The mirror is a one-off shell loop**, not a committed script: it runs once, and a script in the repo would be one more thing to keep working.
- **Tracking issue = `_index.md` verbatim**, titled `Tracking: issue index`. After mirroring, each row's status is updated by editing the tracking issue, not by closing issues, until a later issue changes that.
- **Labels**: `prototype`, `functional`, `security`, `checkpoint`, derived from the filename prefix and from the words `security`/`checkpoint` in the `_index.md` row name. Created with `gh label create` first; missing labels make `gh issue create` fail.

## Files to Create
| File | Purpose |
|------|---------|
| `LICENSE` | MIT text, `Copyright (c) 2026 Afonso Amaro` |
| `.env.example` | Placeholders for the four variables above |

### LICENSE
- Copy the structure of the portfolio's open-source sibling `LICENSE` (standard MIT text, year 2026, same holder line). Do not edit the legal text.

### .env.example
- Pattern to copy: commented sections with a short rationale per variable, as in the sibling's `.env.example`.
- Content:
  ```
  # OpenTelemetry. The console exporter is the default; point the OTLP endpoint
  # at a collector only when you run one.
  OTEL_SERVICE_NAME=agent-desk
  OTEL_TRACES_EXPORTER=console
  OTEL_EXPORTER_OTLP_ENDPOINT=

  # Overrides the config file location (default: ~/.config/agent-desk/config.toml).
  # Used by tests and CI.
  AGENT_DESK_CONFIG=
  ```

## Files to Modify
| File | Changes |
|------|---------|
| `.gitignore` | Add `.DS_Store`, `*.log`, `.env.*` with `!.env.example`, local config and decision logs |

### .gitignore
- Keep the existing lines. Add:
  ```
  .env.*
  !.env.example
  .DS_Store
  *.log
  config.local.toml
  decisions*.jsonl
  ```
- `.env` is already there; do not duplicate it.
- Do not ignore `uv.lock`, `issues/` or `issues/metrics/`.

## Data Requirements
None.

## Testing Strategy
No code, so no unit test. The proof is the scans, the `git ls-files` listing and the remote state (see Verification).

## Implementation Order
Riskiest first: the scan and the exact file list, because everything after publishes them.
1. Create `LICENSE`, `.env.example`, edit `.gitignore`.
2. `git init -b main`; append `CLAUDE.md`, `CLAUDE.local.md` and `.claude/` to `.git/info/exclude`.
3. `gitleaks dir . -v` on the working tree (before any commit). Must be clean. A hit is a leaked secret: stop and tell the user, do not hide it with an ignore file.
4. `git status --short`, then stage with explicit paths. The list, nothing else:
   `.gitignore .env.example .python-version LICENSE Makefile README.md pyproject.toml uv.lock DISCOVERY.md SPECS.md issues src tests`
   Show `git diff --cached --stat` and **ask the user before committing** (global rule). Message: `chore: initial commit` with no attribution trailer.
5. `gitleaks git . -v` on the history. Clean.
6. **Ask the user before publishing**, then `gh repo create afonsoamaro/agent-desk --private --source . --remote origin --description "<one line from README>"` and `git push -u origin main`.
7. Create the four labels, then mirror: for each `issues/FN-*.md` and `issues/PP-*.md`, `gh issue create --title "[ID] name" --body-file <file> --label <labels>`. The title is the file's first heading. Then `gh issue create --title "Tracking: issue index" --body-file issues/_index.md`. Ask the user once before this step, since it posts 25 issues.
8. Working branch for the next issue: `git checkout -b feat/FN-01-scaffold --no-track` (or no `-b` remote tracking at all, per `git.md`).
9. Update `_index.md` row FN-00b to `done` only through `/verify-it`, not here.

## Security Considerations
- Both gitleaks scans run before the first push; the working-tree scan also runs before the first commit.
- The repository is created `--private`. Opening it is FN-99, which has its own checklist.
- `.env` is ignored from the first commit; only `.env.example` with empty or placeholder values is tracked.
- The mirrored issue bodies and the first commit message are public-grade text: no local paths, no other projects' names, no AI attribution.

## Pattern to Copy
- Sibling open-source project's `LICENSE` and `.env.example`: structure and commenting style only. Do not copy its variables.

## Verification
- Command: `gitleaks git . -v && gitleaks dir . -v` (both report "no leaks found").
- Command: `git ls-files | grep -E '(^|/)(\.env|\.venv|dist)(/|$)'` returns nothing, and `git ls-files | grep -c uv.lock` returns 1.
- Command: `gh repo view afonsoamaro/agent-desk --json isPrivate,defaultBranchRef` shows `isPrivate: true` and `main`.
- Command: `gh issue list -R afonsoamaro/agent-desk --state all --limit 100 --json title | jq length` returns 25 (24 issues plus the tracking issue).
- Command: `git branch --show-current` returns `feat/FN-01-scaffold`.
- Manual check: open the tracking issue and see the `_index.md` tables rendered.

## Out of Scope
- No CI (FN-98), no Dependabot file (FN-98), no branch protection (GitHub Free private repos do not support it).
- No README rewrite, no badge, no header image (FN-99).
- No code changes under `src/` or `tests/`.
- Do not make the repository public, and do not add a `.gitleaksignore` to silence a hit.
- Do not close or status-label the mirrored issues.

## Checkpoint
- `Checkpoint: nao`
