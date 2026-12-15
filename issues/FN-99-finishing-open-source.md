# [FN-99] Finishing and opening the repository

## Type
Functional · closing · **security**

## Description
Bring agent-desk to a state a stranger can install, understand and contribute to, then make the repository public.

## Requirements
- README for a cold reader: what it is (with a photo or GIF of the console approving a prompt), status (v1 for macOS; Turing driver experimental on macOS), supported hardware table, install, `setup`, `install-hooks`, `service install`, how to write a driver or view, license.
- `CONTRIBUTING.md` with the plugin groups and the check command.
- Header art at 1200×630 in `docs/header.png`.
- Security pass: `gitleaks git . -v` and `gitleaks dir . -v` clean; socket and virtual-display protections re-verified; no raw commands in logs; no telemetry leaves the machine by default.
- Planning text (`DISCOVERY.md`, `SPECS.md`, `issues/`) reviewed for private names, paths and infrastructure before going public.
- `make check` green on a fresh clone. Then flip the repository to public.

## Acceptance Criteria
- [x] README and CONTRIBUTING written for someone with no context
- [x] Header art present
- [x] Both gitleaks scans clean
- [x] Planning documents contain no private project names or paths (grep list in the issue's verification)
- [x] Fresh-clone `make check` green
- [x] Repository public with the MIT license

## Dependencies
- Every other issue

---

# Implementation Plan

## Prerequisites
- Every other issue is `done` in `issues/_index.md`, and its acceptance boxes are all ticked. This issue verifies them (table in step 2); it does not redo their work. If one is not done, stop and report which.
- Steps 1 to 9 run on this issue's branch. Steps 10 to 12 (the gate, the visibility change and the public settings) run only after this issue's changes are on `main` and CI is green there, because the repository goes public with whatever `main` holds at that moment.
- `R` below is the repository slug, read once with `R=$(gh repo view --json nameWithOwner -q .nameWithOwner)`. `S` is a folder in the scratchpad named `FN-99`. Nothing written to `S` is committed.
- Tools on the machine: `gitleaks` 8.19 or later, `opengrep`, `gh`, `uv` (the version `required-version` in `pyproject.toml` accepts), Google Chrome (for one screenshot), and a shallow clone of the public `opengrep/opengrep-rules` repository in `$S/opengrep-rules` if there is no local one.
- **Every GitHub write in this issue is confirmed by the owner first** (issue body edits, repository settings, the release, the visibility change). The agent never makes the repository public on its own: step 10 is a human gate and step 11 runs only on an explicit yes.

## Reusable Code Found
- `LICENSE` already holds the MIT text with the copyright line, and GitHub already detects it (`gh repo view --json licenseInfo` returns `mit`). It stays as it is.
- `Makefile`: `check` is `lint typecheck test build`; CI (`.github/workflows/ci.yml`) runs `uv sync --locked` then `make check`, with `permissions: contents: read`, `pull_request` (never `pull_request_target`) and the third-party action pinned by SHA. `.github/dependabot.yml` covers `github-actions` and `uv`.
- `src/agent_desk/assets/fonts/OFL.txt`: the font licence, already shipped in the wheel.
- `agent-desk preview approval|usage|system|virtual-display --out <dir>` renders every frame and the static page without a device or a daemon; `ApprovalView().mock_frames()` returns frames keyed like `short-landscape` (480×320). The header script uses it in process.
- `src/agent_desk/theme.py`: `get_theme("dark")`, `font_path("bold")`, `Material` and `FontSizes`. The header art takes every color, size and font from here.
- `tests/fixtures/claude/permission_request_bash.payload.json` and `session_start.payload.json`: generic payloads (`/Users/dev/...`) that drive the smoke runs and the photo setup, so no real command ever appears on a screen.
- `tests/test_theme.py::test_theme_is_the_only_module_with_color_literals`: the pattern for a test that scans the package source. `tests/test_log_hygiene.py` copies it.
- The current `README.md` sections (event schema, daemon and hook, decision log, virtual display, the pad, views, displays and inputs, previews, i18n, telemetry, font) are accurate engineering text. They move to `docs/how-it-works.md` almost unchanged instead of being rewritten.
- `src/agent_desk/telemetry.py`: the console exporter is the default and OTLP only starts with `OTEL_EXPORTER_OTLP_ENDPOINT`. Measured while planning: the default resource carries only `service.instance.id`, `service.name` and `telemetry.sdk.*` (no host, user or process attributes).

## Knowledge Registry
- Registry entry on gitleaks: the old `detect` subcommand is gone, the scans are `gitleaks git` (history) and `gitleaks dir` (working tree); a finding in an ignored file is expected (confirm with `git check-ignore -v`), one in a tracked file is an incident; a false positive in published history is silenced by fingerprint in `.gitleaksignore` with the reason, never by rewriting history; a real secret is treated as leaked and rotated.
- Registry entry on opengrep: never `--config auto` (it logs into a vendor registry and sends the project URL); run a local rules folder and filter the JSON by `extra.metadata.category == "security"`.
- Registry entry on Dependabot in private repositories: with the runner type set to "Labeled runner" and no such runner, every job waits 24 h with the label `["dependabot"]` and is cancelled; the setting is per repository, only in the web UI. **Confirmed on this repository while planning**: every dependency graph job since the repository was created ended `cancelled` with that label, and Dependabot never opened a pull request.
- Registry entry on Dependabot alerts: an alert closes minutes after the fix is merged; confirm a fix through the dependency graph SBOM instead of polling the alert.
- Registry entry on GitHub Free: a private repository has no rulesets or branch protection (the API answers 403), so protecting `main` waits for the repository to be public.
- Registry entry on `lsof`: `-p <pid>` without `-a` lists every process; use `lsof -nP -a -p <pid> -i`.
- Registry entry on README header art: 1200×630, rendered at twice the size and scaled down for better antialiasing.
- Registry entry on zsh: `env $VARS` passes one variable; write each assignment literally in `env -i A=1 B=2 ...`.
- Registry entry on explicit `git add`: a change to `pyproject.toml` takes `uv.lock` with it (the version bump changes the lock).
- Measured while planning, not yet in the registry: `uv_build` 0.13 accepts PEP 639 metadata. With `license = "..."` and `license-files = [...]` in a scratch copy, the wheel had `Metadata-Version: 2.4`, `License-Expression`, one `License-File` per entry and the files under `dist-info/licenses/`, and the sdist gained `LICENSE`. The current sdist has no `LICENSE` at all.

## Architecture Decisions
- **A release audit comes first and decides the rest.** Step 1 runs every scan before anything is edited and writes the counts into this issue under "Release audit". A real secret, or a file that must never be read, changes the plan (rotation, maybe a history rewrite); finding that after the README is polished wastes the work. Checkpoint after step 1.
- **History is not rewritten by default.** The decision follows this table, applied to the audit:

| Audit result | Action |
|---|---|
| gitleaks finding that is a real credential | Rotate it now (the owner does), then record it. Rewrite only if it cannot be rotated. |
| gitleaks false positive | `.gitleaksignore` with the fingerprint and the reason. No rewrite. |
| A file that must never be public ever committed (real transcript, decision log, config with real device ids, a photo with location, someone else's data) | Rewrite with `git filter-repo`, decided at the gate. |
| Private references in old blobs or commit messages only (paths, internal file names, a project name) | Accepted residue, counted in the audit. The current tree is fixed. No rewrite. |
| Personal email as commit author | Owner's call at the gate. Default: accept `[assumed]`, because the name is already public in `LICENSE`. |

  While planning: no file was ever deleted from history (`git log --all --diff-filter=D` is empty), so nothing hidden is waiting in old commits; the residue is private references in old versions of issue files.
- **The public-text scan lives in the scratchpad, not in the repo.** Its pattern list would itself name internal files and other projects. The other projects' names are generated at run time from the sibling directories of the repository's parent and never written anywhere. The fixed patterns are below; each is written so it does not match its own text in this file.

```bash
#!/usr/bin/env bash
# $S/public_text_scan.sh <target>: target is "tree", "messages" or a text file (GitHub bodies)
set -u
cd "$(git rev-parse --show-toplevel)"
names="$S/names.txt"
ls -1d ../*/ | sed 's#^\.\./##; s#/$##' | grep -v -x "$(basename "$PWD")" > "$names"
# Top-level notes of the parent folder too, minus the assistant files (their name is a common word here).
ls -1 ../*.md 2>/dev/null | sed 's#^\.\./##; s#\.md$##' | grep -v -i -x -E 'claude(\.local)?' >> "$names"
P1='(~|\$HOME)/(Code|\.claude|\.config/claude|Library)|/Users/(?!dev/|example/|Shared/)[A-Za-z]|/home/[a-z]'
P2='CLAUDE(\.local)?\.md|AGENTS\.md|\.claude/(knowledge|docs|skills|rules)|regist[r]o:|knowledge/[a-z-]+\.md|(Global|Family|global|family) `[a-z-]+\.md`|portf[oó]lio'
P3='@(gmail|icloud|outlook|hotmail|yahoo|proton)\.|[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com|example\.(com|org))[A-Za-z0-9-]+\.[A-Za-z.]{2,}'
P4='\.(lan|internal|home\.arpa|ts\.net)\b|tailsc[a]le|ngr[o]k|homel[a]b|\bv[p]s\b|hosting[e]r'
P5='[ãõç]|ção|ões'
P6='Co-Authored-[B]y|Generated [w]ith|claude\.ai/c[o]de'
# macOS ships bash 3.2 and a grep without -P, so files are searched with `git grep --no-index`
# from their own directory (it refuses a path outside the current one).
scan_file() {
  for p in P1 P2 P3 P4 P6; do
    echo "== $p"; (cd "$(dirname "$1")" && git grep --no-index -n -I -P "${!p}" -- "$(basename "$1")")
  done
  echo "== P7"; grep -n -i -w -F -f "$names" "$1"
}
case "$1" in
  tree)
    for p in P1 P2 P3 P4 P5 P6; do
      echo "== $p"; git grep -n -I -P "${!p}" -- . ':!uv.lock' ':!src/agent_desk/messages'
    done
    echo "== P7"; git grep -n -I -i -w -F -f "$names" -- . ':!uv.lock' ;;
  messages) git log --all --format='%H%n%B' > "$S/messages.txt"; scan_file "$S/messages.txt" ;;
  *) scan_file "$1" ;;
esac
```

  P5 (Portuguese outside the catalogs) is reviewed by eye: catalog keys quoted in planning text are expected (`sessão`, `versão`), a Portuguese sentence or title is a hit. When this was planned every P7 hit was a false positive: common words that are also directory names (an issue "Type" label, a mock project name, a `SessionStart` source value, two words in `DISCOVERY.md`), 12 lines in 10 files. False positives are recorded in the audit by file and line, never by quoting a name. Run under `/bin/bash` (3.2 on macOS) the script works as written; it was tested that way, and it prints nothing for this file. IPv4 literals are inventoried with `git grep -h -o -I -P '\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b' -- . ':!uv.lock' | sort -u`; only loopback addresses and the test values `0.0.0.0`, `8.8.8.8`, `10.0.0.1`, `192.168.1.10` are allowed. Device serials: each value from `ioreg -p IOUSB -l -w0 | grep '"USB Serial Number"'` is grepped in the tree and in `git log --all -p -S<value>` without ever being printed; zero hits expected (zero while planning).
- **How a hit is fixed.** In the tree: rewrite to describe the pattern, not the origin. A registry citation becomes "Registry entry on <topic>: <the fact in English>"; a citation of an internal convention becomes the rule itself in English ("Project convention: ..."); a line that only tells implementers to read a private document is deleted. In a GitHub issue or pull request body: the same rewrite through `gh issue edit <n> --body-file` (confirmed by the owner); GitHub keeps the edit history visible, which is accepted residue `[assumed]` unless the hit is a secret, in which case the owner deletes the revision by hand. In a commit message: residue, counted.
- **README for a stranger, depth in `docs/`.** `README.md` shrinks to what someone needs in the first 15 minutes; the engineering detail moves to `docs/how-it-works.md`, and the plugin guide is `docs/plugins.md`. Nothing accurate is deleted.
- **Licence metadata.** `license = "MIT AND OFL-1.1"` `[assumed]`: the code is MIT and the wheel ships the JetBrains Mono files under the OFL, so the expression covers the distribution (PEP 639 forbids `License ::` classifiers next to it). `license-files = ["LICENSE", "THIRD_PARTY_NOTICES.md", "src/agent_desk/assets/fonts/OFL.txt"]`. `LICENSE` is unchanged.
- **Third-party notices cover what is bundled or derived, not what is installed.** `THIRD_PARTY_NOTICES.md` lists JetBrains Mono (OFL-1.1, pointing at the shipped `OFL.txt`) and the MIT-licensed Turing protocol implementation that FN-14 builds on, with that project's URL, the upstream commit, the copyright line and the MIT permission notice copied verbatim from the comment block FN-14's plan puts at the top of `src/agent_desk/displays/turing/protocol.py` (the README "Credits" FN-14 adds then links to this file). `tests/test_turing_license.py` from FN-14 keeps checking `protocol.py` and the README; this issue does not change it. Runtime dependencies installed from PyPI are not vendored and are not listed. `ch57x-keyboard-tool` is an external tool the user installs, named in the README only.
- **Version 1.0.0** `[assumed]`: the issue calls this release "v1 for macOS". It goes in `pyproject.toml` and `src/agent_desk/__init__.py`, a test keeps the two equal, and the boot mock frame reads `__version__` instead of its own `"0.1.0"`. Classifier `Development Status :: 4 - Beta` `[assumed]` (one maintainer, one platform tested, one experimental driver). No PyPI upload `[assumed]`: users install from the tag with `uv tool install git+https://github.com/<owner>/agent-desk@v1.0.0`, and the wheel and sdist are attached to the GitHub release.
- **`CHANGELOG.md`** in the Keep a Changelog 1.1.0 shape: `## [Unreleased]`, then `## [1.0.0] - <date of the release>` grouped by area (approval console, pad, displays, usage, setup and install, safety), written from the done issues, user-visible changes only.
- **The packaging check becomes permanent.** `scripts/check_dist.py` runs after `uv build` in the `build` target, so CI checks every build: the wheel for the current version holds the fonts, `OFL.txt`, `page.js`, the three catalogs, `py.typed` and `dist-info/licenses/{LICENSE,THIRD_PARTY_NOTICES.md}`; `METADATA` has the version and the licence expression; `entry_points.txt` equals the `[project.scripts]` and `[project.entry-points.*]` tables of `pyproject.toml` exactly; the sdist has `LICENSE` and `THIRD_PARTY_NOTICES.md` and none of `.env`, `.claude/`, `CLAUDE*.md`, `*.jsonl`, `config.local.toml`. It reads only `dist/` and `pyproject.toml`, with the standard library.
- **No `_log.exception` in the package.** A traceback prints the exception message, and a message can carry payload text or a path (the FN-04 verification left this open). The four sites (`core/registry.py`, `daemon/queue.py`, `daemon/server.py`, `daemon/broker.py`, plus any added by later issues) log a fixed text and `type(err).__name__`. `tests/test_log_hygiene.py` keeps it that way for contributors: every logging call has a string literal as its message, no f-string in any argument, no `.exception(`.
- **Header art from the theme, by script.** `scripts/render_header.py` draws `docs/header.png` with Pillow at 2400×1260 and scales it to 1200×630 (LANCZOS): the dark palette background, the product name in the bundled bold font in `foreground`, a second line in `primary`, the README one-liner in `muted_foreground`, the real approval `short-landscape` frame on the right inside a `border`-colored rounded rectangle (`Material.radius`), and a muted footer `MIT · macOS · Python 3.14`. No color, size or font literal: everything comes from `theme.py`. English text, like the README. Rerunning it gives identical bytes.
- **README media.** `docs/header.png` on line 1; `docs/kit.jpg`, a photo of the pad next to a screen showing the console with a generic request (the owner takes it at step 7; GIF not required `[assumed]`), stripped of all metadata and at most 1600 px wide; `docs/virtual-display.png`, a Chrome headless screenshot of the static `preview virtual-display` page; two frames in `docs/frames/`.
- **Issue templates**: one bug report form plus `config.yml` `[assumed]`. It earns its place because it asks for `agent-desk --version`, the macOS version and `agent-desk devices`, and warns not to paste commands, transcripts, decision logs or tokens (the console shows exactly the text people must not post). `config.yml` keeps blank issues and adds a "Report a vulnerability" link to the advisory form. No pull request template `[assumed]`: `CONTRIBUTING.md` covers it.
- **`SECURITY.md`** names GitHub private vulnerability reporting as the only channel (`https://github.com/<owner>/agent-desk/security/advisories/new`), asks for no public issue, and states best-effort timing `[assumed]`: acknowledgement within 7 days, a fix or a decision within 30. Scope: any path to `allow` or `deny` without a key press on a displayed request or without the page token; the socket reachable by another user; another origin acting on the page; `install-hooks` writing anything it did not show; a decision source deciding a request it was not shown; a log, span or file that carries a command, path or transcript text. Accepted risks (same-user processes, the read-only page, the token in browser history, no TLS on loopback) link to `docs/how-it-works.md`.
- **Repository settings** `[assumed]` unless the owner changes them at the gate. Before the flip: description = the README one-liner; topics `claude-code`, `coding-agents`, `macropad`, `hid`, `usb-display`, `macos`, `python`, `developer-tools`; projects off; squash and rebase merges off (the repository merges with merge commits); wiki and discussions stay off; default branch `main`; Dependabot runner type "Standard GitHub runner" (owner, by hand). After the flip: secret scanning and push protection on, private vulnerability reporting on, workflow token read-only and unable to approve pull requests, approval required for workflows from every outside contributor, and a ruleset on the default branch (no deletion, no force push, pull request required with 0 approvals and merge commits only, status check `check` required, no bypass).
- **The rehearsal is a new macOS user account** `[assumed]`: the only way to see what a stranger sees (no uv, no tool, no Input Monitoring grant, no Claude Code hooks). Claude Code is installed and signed in there before the clock starts, because a stranger already has it. Before the flip the one install line uses the wheel copied to `/Users/Shared/` instead of the tag; after the flip the real README line is run in a clean environment (step 12).

## Files to Create
| File | Purpose |
|------|---------|
| `CONTRIBUTING.md` | Setup, the check, the rules every change follows, plugin groups, pull requests |
| `SECURITY.md` | Private reporting channel, scope, accepted risks, supported versions |
| `CHANGELOG.md` | Keep a Changelog, `[Unreleased]` and `[1.0.0]` |
| `THIRD_PARTY_NOTICES.md` | Bundled font and the derived Turing protocol code, with their notices |
| `docs/how-it-works.md` | The engineering sections moved out of the README |
| `docs/header.png` | 1200×630 header art, output of `scripts/render_header.py` |
| `docs/kit.jpg` | The owner's photo of the kit, metadata stripped |
| `docs/virtual-display.png` | Screenshot of the static virtual display page |
| `docs/frames/approval-short.png`, `docs/frames/usage-week-cost.png` | Two landscape frames from `agent-desk preview` |
| `scripts/render_header.py` | Draws the header from the theme and a real frame |
| `scripts/check_dist.py` | Checks the built wheel and sdist (run by `make build`) |
| `tests/test_check_dist.py` | `check_dist` against synthetic archives |
| `tests/test_log_hygiene.py` | AST scan of every logging call in the package |
| `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/ISSUE_TEMPLATE/config.yml` | Bug form with the "do not paste" warning; vulnerability link |
| `.gitleaksignore` | Only if step 1 finds a false positive; one fingerprint per line with the reason in a comment |

### CONTRIBUTING.md
- Tone and density of `docs/decisions/0001-macos-hid-via-ctypes.md`. Sections: what contributions fit (drivers for cheap hardware, views, adapters for other agents; support is best effort); setup (`uv`, the version range from `required-version`, `make install`, `make check`, and `uv run mypy --strict --platform linux src tests scripts` because CI runs on Linux); layout (`src/agent_desk/{core,daemon,agents,inputs,displays,views}`, `schema/v1/`, `issues/`); the plugin groups table (group, contract module, example entry point); the rules (three catalogs for every string, colors and sizes only in `theme.py`, logs are fixed texts and never carry tool input, request keys, paths, serials or percentages, tests use fakes and never real hardware, a macOS-only test skips elsewhere, security or parsing code comes with a mutation pass); previews (`agent-desk preview <view> --out <dir>` to look at frames); toolchain pins (the "Version decisions" list moved from the README, refreshed from the current `pyproject.toml` and `.python-version`, since the README still says uv 0.12.10 while the project requires 0.13.4); pull requests (branch, PR against `main`, CI green, merged with a merge commit); contributions are under the MIT licence.

### SECURITY.md, CHANGELOG.md, THIRD_PARTY_NOTICES.md, docs/how-it-works.md
- Copy the heading and tone of `docs/decisions/0001-macos-hid-via-ctypes.md`. Content as in Architecture Decisions. `docs/how-it-works.md` starts from the current README sections in their current order, with "Do not install the hook yet" removed (obsolete since FN-11) and the cross-links fixed.

### scripts/render_header.py, scripts/check_dist.py
- Pattern to copy: `src/agent_desk/displays/virtual/preview.py` (renders frames and writes files) for the header; `tests/test_theme.py` style of small typed functions for `check_dist`. Both: `#!/usr/bin/env python3`, typed for `mypy --strict`, `main(argv: list[str] | None = None) -> int`, a `if __name__ == "__main__": raise SystemExit(main())`. `check_dist.check(dist_dir, pyproject) -> list[str]` returns problems; `main` prints them and exits 1 if any.

### tests/test_check_dist.py, tests/test_log_hygiene.py
- Pattern to copy: `tests/test_theme.py`. `test_check_dist.py` loads the script with `importlib.util.spec_from_file_location` and builds small zip and tar archives in `tmp_path`. `test_log_hygiene.py` walks `Path(agent_desk.__file__).parent.rglob("*.py")` with `ast`.

### .github/ISSUE_TEMPLATE/*.yml
- Pattern to copy: `.github/dependabot.yml` (short YAML with a comment saying why).

## Files to Modify
| File | Changes |
|------|---------|
| `README.md` | Rewritten for a stranger (outline below) |
| `pyproject.toml` | `version = "1.0.0"`, `license`, `license-files`, `keywords`, `classifiers` (`Development Status :: 4 - Beta`, `Environment :: Console`, `Intended Audience :: Developers`, `Operating System :: MacOS`, `Programming Language :: Python :: 3.14`, `Topic :: Software Development`, `Topic :: System :: Hardware`, `Typing :: Typed`), `[project.urls]` (`Homepage`, `Issues`, `Changelog`, `Security`) |
| `uv.lock` | `uv lock` after the version bump (the project's own entry changes) |
| `src/agent_desk/__init__.py` | `__version__ = "1.0.0"` |
| `src/agent_desk/views/system/mock.py` | `VERSION` comes from `agent_desk.__version__` |
| `src/agent_desk/core/registry.py`, `src/agent_desk/daemon/queue.py`, `src/agent_desk/daemon/server.py`, `src/agent_desk/daemon/broker.py` | `_log.exception(...)` becomes `_log.error(<same fixed text> + " (%s)", type(err).__name__)` with the exception bound by `except Exception as err` |
| `tests/test_smoke.py` | `__version__` equals `pyproject.toml`'s `project.version` (read with `tomllib`) |
| `tests/test_registry.py`, `tests/test_queue.py`, `tests/test_broker.py`, and the daemon server test that already drives a failing handler | A raised exception carrying a marker string: the log record has the type name and not the marker |
| `Makefile` | `typecheck` also covers `scripts`; `build` runs `uv run python scripts/check_dist.py dist` after `uv build`; a `header` target runs `uv run python scripts/render_header.py --out docs/header.png` (not part of `check`) |
| `docs/plugins.md` | Created by FN-16 for decision sources (its plan; `tests/test_plugins_doc.py` keeps the sources tables honest and must stay green). This issue adds sections, after FN-16's, for views, input drivers, displays and agent adapters: the contract module, the entry point group, a minimal `pyproject.toml` snippet like `examples/file-drop-source/pyproject.toml`, and the fakes to test with |
| `issues/*.md` with scan hits | Rewritten per the fix rule. Known while planning: registry citations to private files and Portuguese registry titles in FN-00b, FN-01, FN-03, FN-04, FN-05, PP-01; registry file names in FN-02, FN-08, FN-09, FN-11, FN-14; a line on the repository's relation to other repositories in FN-00b. The step 1 scan gives the full list, including plans written after this one |
| `issues/_index.md` | FN-99 `done` |

README outline (in this order, each short): header image; one paragraph on what it is; the photo; status (v1.0 for macOS on Apple Silicon; the Turing driver is experimental on macOS; Linux and Windows are interfaces, not tested targets); hardware table (device, identity, role, macOS status, notes: the CH57x 3-key plus knob pad `1189:8890` supported after a one-time remap; the Turing 3.5" `1a86:5722` experimental, frames garble on macOS, needs a USB-A port; the virtual display in any browser, no hardware); quick start with exact commands (install uv, `uv tool install git+https://github.com/<owner>/agent-desk@v1.0.0`, `agent-desk --version`, install `ch57x-keyboard-tool` and `agent-desk remap` for the pad, Input Monitoring, `agent-desk setup`, `agent-desk install-hooks` and what it changes, `agent-desk run` and `agent-desk open`, approve a prompt, `agent-desk service install`); what it never does (decides on its own, sends data off the machine by default, logs commands) with a link to `SECURITY.md` and `docs/how-it-works.md`; the virtual display screenshot and frames; writing a plugin (the five groups, link to `docs/plugins.md`); planning documents (`DISCOVERY.md`, `SPECS.md`, `issues/`); contributing; credits (FN-14's section, kept) and licence (MIT, font under OFL, `THIRD_PARTY_NOTICES.md`). The hardware table merges the status table FN-14 adds; there is one table. The commands for remap, setup, install-hooks and service come from those issues' own README text, not from memory.

## Data Requirements
- None. No schema, config or catalog change. The decision log, config and transcripts are only touched in temporary directories during smoke runs.

## Testing Strategy
- `tests/test_check_dist.py`: a synthetic wheel and sdist that pass; then one case per rule, each failing with a message naming the rule: a missing font, a missing `page.js`, a missing catalog, missing `licenses/LICENSE`, a wrong `License-Expression`, a version that differs from `pyproject.toml`, an entry point missing from the wheel, an extra entry point in the wheel, a `.env` in the sdist, an assistant instruction file (`CLAUDE*.md`) in the sdist, no `LICENSE` in the sdist; and "no wheel for the current version" when `dist/` holds only an older build.
- `tests/test_log_hygiene.py`: the package has no `.exception(` logging call, every logging call's message argument is a `str` constant, and no argument is an f-string. Small parametrized cases feed it snippets so the scanner itself is tested (a `_log.exception("x")`, an `_log.info(f"{x}")`, a `logger.warning(msg)` with a variable message fail; `_log.info("x %s", name)` passes).
- The four logging sites: each test raises an exception whose message is a marker (`"MARKER-7f3a"`), then asserts `caplog.text` contains the type name and not the marker.
- `tests/test_smoke.py`: version parity.
- Mutation pass (throwaway runner in `$S`, like the ones used in FN-07 and FN-02): restore one `_log.exception`; put an f-string in a log call; drop `page.js`, `OFL.txt` and `licenses/LICENSE` from `check_dist`'s required list one at a time; skip the entry point comparison; skip the sdist exclusion check. Each must fail a test.
- No test touches the network, the real GitHub repository, the real Claude Code settings or real hardware.

## Implementation Order
1. **Release audit (riskiest first, read only).** Write the results into this issue under "Release audit": counts, file and line for each tree hit, a category for each, never a secret value, a private name or a path. Commands:
   - `gitleaks git . -v --redact --log-opts="--all --full-history"`: expect "no leaks found" and a commit count equal to `git rev-list --all --no-merges --count` (52 when this was planned, clean).
   - `gitleaks dir . -v --redact`: expect "no leaks found" (clean when planned). A finding in an ignored file: confirm with `git check-ignore -v <file>` and record; in a tracked file: incident.
   - `opengrep scan --config "$S/opengrep-rules/python" --json -o "$S/og.json" src`, then `jq '.results[] | select(.extra.metadata.category=="security") | {rule: .check_id, path, line: .start.line}' "$S/og.json"`. When planned: three security results, all false positives, recorded with the reason: two `insecure-file-permissions` on `os.chmod(..., 0o700)` that tighten permissions (`daemon/decision_log.py`, `daemon/transport.py`), and `non-literal-import` in `cli.py` (a module name from the fixed `_ENGINE_PREVIEWS` table). Opengrep could only partly parse three files (`daemon/server.py`, `displays/virtual/server.py`, `daemon/decision_log.py`): read those three by hand for sinks (`subprocess`, `eval`, `exec`, `pickle`, `open` on a path from a payload, `shell=True`) and record the result.
   - `uv audit --frozen --preview-features audit-command`: expect "Found no known vulnerabilities" (39 packages when planned). A hit is fixed by bumping the pin with `uv lock` before going public; with no fix published, record it with the advisory id and `--ignore-until-fixed`.
   - `bash "$S/public_text_scan.sh" tree`, `bash "$S/public_text_scan.sh" messages`, and the GitHub texts: `gh issue list -R "$R" --state all --limit 500 --json number,title,body,comments > "$S/issues.json"`, `gh pr list -R "$R" --state all --limit 500 --json number,title,body,comments > "$S/prs.json"`, `gh api --paginate "repos/$R/pulls/comments" > "$S/review-comments.json"`, `gh api --paginate "repos/$R/issues/comments" > "$S/issue-comments.json"`, each passed to the scan as a file. When planned: commit messages clean; three GitHub issue bodies with private references (#2, #3, #10); the tree hits listed under Files to Modify.
   - History inventory: `git log --all --diff-filter=A --name-only --format= | sort -u` compared with `git ls-files` (every file ever added; anything not in the tree is read before the gate); `git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' | sort -k2 -n | tail -20` (largest blobs are the fonts and the lock); the device-serial check; `git log --all --format='%ae' | sort | uniq -c` reduced to two counts, personal address versus `users.noreply.github.com` (63 and 15 when planned; write only the counts); `git for-each-ref refs/remotes/origin | wc -l` (16 branches, all of which become public).
   - `git ls-files | grep -E '(^|/)(CLAUDE(\.local)?\.md|\.claude/|\.env$|.*\.jsonl$|config\.local\.toml$)'`: empty.
   - Apply the rewrite table and write the verdict.
2. **Checkpoint: show the audit and the verdict to the owner and wait** (see Checkpoint). Then verify every other issue, one row each, and record "verified" or the failure in "Release audit":

| Issue | What this issue checks |
|---|---|
| all | `grep -c -- '- \[ \]' issues/*.md` is 0 for every file except this one; `issues/_index.md` shows every row `done` except FN-99 |
| FN-00, FN-98 | `gh run list -R "$R" --branch main --workflow CI --limit 1 --json conclusion -q '.[0].conclusion'` is `success` |
| FN-00b | `gh repo view "$R" --json defaultBranchRef -q .defaultBranchRef.name` is `main` |
| FN-01, PP-01 to PP-05 | `preview approval`, `usage`, `system` and `virtual-display` write the frame counts the README tables state (step 8) |
| FN-02, FN-08 | `agent-desk devices` lists the pad when it is plugged in |
| FN-03 | `schema/v1/event.json` and `decision.json` are in the repo; their `$id` points at this repository |
| FN-04, FN-05, FN-07 | The protection probes in step 4 |
| FN-09 | `agent-desk remap --dry-run` with `ch57x-keyboard-tool` absent from `PATH` prints the install instructions and writes nothing |
| FN-10, FN-11, FN-15 | Exercised by the rehearsal in step 9; `install-hooks --dry-run` with `CLAUDE_CONFIG_DIR` set to an empty temporary directory prints a diff and writes nothing |
| FN-12, FN-17 | Their tests pass in `make check` |
| FN-13 | The usage reader opens transcripts read only (no write mode on that directory in `git grep -n "open(" src/agent_desk` for the usage source) |
| FN-14 | The attribution header is in the driver source; `git grep -n -i -E "GNU General Public|GPL-3|turing_smart_screen|turing-smart-screen" -- src` is empty; the experimental warning test passes |
| FN-16 | `docs/plugins.md` and the example in `examples/` exist and the example's integration test passes |
| FN-18 | Its decision record is in `docs/decisions/`; `git grep -n -i -E "token|password|cookie|session_key" src/agent_desk` shows no stored credential for the quota source |

3. Fix the text hits in the tree (issue files and anything else the scan found); rerun `public_text_scan.sh tree` until only the recorded false positives remain. Then ask the owner (one `AskUserQuestion`, Yes or No) to edit the GitHub issue bodies with hits, showing the issue numbers; on yes, `gh issue view <n> -R "$R" --json body -q .body > "$S/issue-<n>.md"`, rewrite, `gh issue edit <n> -R "$R" --body-file "$S/issue-<n>.md"`, and rescan the GitHub texts.
4. **Security re-verification.** The `_log.exception` change with its tests and `tests/test_log_hygiene.py`; then review every remaining logging call's arguments by hand (`git grep -n -E "_log\.[a-z]+\(" src`) and record that none is tool input, a request key, a path, a serial or a percentage. Then a live probe with a temporary home (short paths because of the 104-byte socket limit):
   ```bash
   A="$PWD/.venv/bin/agent-desk"   # the project's own environment: a temporary HOME would make `uv run` fetch Python again
   T=$(mktemp -d /tmp/ad.XXXX); mkdir -m 700 "$T/run"; P=4239
   E=(HOME="$T" PATH="/usr/bin:/bin" XDG_RUNTIME_DIR="$T/run" XDG_DATA_HOME="$T/data" AGENT_DESK_CONFIG="$T/config.toml" AGENT_DESK_WEB_PORT=$P AGENT_DESK_PERMISSION_WAIT=2)
   env -i "${E[@]}" "$A" run 2> "$T/stderr" & PID=$!
   env -i "${E[@]}" "$A" hook SessionStart < tests/fixtures/claude/session_start.payload.json; echo "exit=$?"
   env -i "${E[@]}" "$A" hook PermissionRequest < tests/fixtures/claude/permission_request_bash.payload.json; echo "exit=$?"
   ```
   (`E` is a bash array, so each assignment reaches `env` as its own word.) Expected: `ls -ld "$T/run/agent-desk"` is `drwx------`; the socket in it is `srw-------`; `lsof -nP -a -p $PID -i` shows only `TCP 127.0.0.1:4239 (LISTEN)` and no other connection (no telemetry or anything else leaving the machine); `curl -s -o /dev/null -w '%{http_code}' -H "Host: 127.0.0.1:$P" http://127.0.0.1:$P/` is 200; with `-H "Host: example.test:$P"` it is 403; `curl -s -o /dev/null -w '%{http_code}' -X POST -H "Host: 127.0.0.1:$P" http://127.0.0.1:$P/action` (no token) is 403; with `-H "Origin: http://example.test"` added it is 403; both hooks print nothing on stdout and exit 0, the permission one after about 2 s (the daemon released it without deciding); `$T/data/agent-desk` is mode `700` and its `decisions-*.jsonl` is `600` (`stat -f %Lp`) with one line whose `decision` is `pass`, `by` is `system` and `reason` is `timeout`; `grep -c "rm -rf" "$T"/data/agent-desk/decisions-*.jsonl` is 0 (the command is never written, only its hash); after `kill -TERM $PID` the process exits 0 and the socket is gone; `grep -c -E "rm -rf|billing-api|transcript_path" "$T/stderr"` is 0 (no payload text in logs or spans). Remove `$T`.
5. Licence and packaging: `THIRD_PARTY_NOTICES.md`; `pyproject.toml` fields; `__init__.py` and the boot mock; `uv lock`; the version test; `scripts/check_dist.py` with its tests and the `Makefile` changes.
6. Documentation: `docs/how-it-works.md` (move first, then rewrite the README so nothing is lost), `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/plugins.md` additions, the issue templates.
7. **Media, then a human gate on the look.** Render `make header`; copy `short-landscape` from `agent-desk preview approval --out "$S/frames"` to `docs/frames/approval-short.png` and `week-cost-landscape` from `preview usage` to `docs/frames/usage-week-cost.png`; `agent-desk preview virtual-display --out "$S/page"` then `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=2 --window-size=1200,800 --screenshot="$S/vd-2x.png" "file://$S/page/index.html"` and scale it to 1200 px wide with Pillow (LANCZOS) into `docs/virtual-display.png`. For the photo, start the daemon as in step 4 but without `AGENT_DESK_PERMISSION_WAIT` (the request must stay up), run `agent-desk open` with the same environment, and send `tests/fixtures/claude/permission_request_bash.payload.json` through `agent-desk hook PermissionRequest` so the screen shows a generic request. **Stop and ask the owner** (`AskUserQuestion`) to take the photo and give its path, and to approve the header (show the file path). Then strip and resize: `uv run python -c "from PIL import Image; im = Image.open('<path>'); im = im.convert('RGB'); im.thumbnail((1600, 1600)); im.save('docs/kit.jpg', quality=85, optimize=True)"` (a fresh save without `exif=` carries no metadata), and confirm `uv run python -c "from PIL import Image; im = Image.open('docs/kit.jpg'); print(dict(im.getexif()), im.info.keys())"` prints `{}` and no `exif`, `xmp` or `icc_profile` key. Look at the photo for anything private (a real command, a notification, a name, a device serial label); retake if so.
8. `make check` once, plus `uv run mypy --strict --platform linux src tests scripts`, then the packaging check in a clean environment:
   ```bash
   T=$(mktemp -d /tmp/ad.XXXX); uv venv "$T/venv" --python 3.14
   uv pip install --python "$T/venv/bin/python" dist/agent_desk-1.0.0-py3-none-any.whl
   "$T/venv/bin/agent-desk" --version
   for v in approval usage system; do "$T/venv/bin/agent-desk" preview $v --out "$T/$v"; ls "$T/$v" | wc -l; done
   "$T/venv/bin/agent-desk" preview virtual-display --out "$T/page"
   ```
   Expected: `agent-desk 1.0.0`; 12, 10 and 12 files (or the counts the README tables state once PP-05 and later issues landed); `$T/page/index.html` exists; then the run smoke of step 4 repeated with `A="$T/venv/bin/agent-desk"`, proving the fonts and `page.js` load from the installed wheel.
9. **Fresh clone and rehearsal.**
   - Agent: `git clone "https://github.com/$R.git" "$T/clone"` (with the owner's normal credentials), then `cd "$T/clone" && env -i HOME="$T/home" PATH="$(dirname "$(command -v uv)"):/usr/bin:/bin" UV_CACHE_DIR="$T/uv-cache" make install check`. Expected: green, with the page-behavior tests skipped because `node` is not on that `PATH` (report the skip count); `git -C "$T/clone" status --porcelain` empty afterwards.
   - Owner (manual, timed): in a new macOS user account with Claude Code installed and signed in, open the README on GitHub and follow only it, from installing uv to approving one real prompt from the pad or the virtual display, with the install line replaced by `uv tool install /Users/Shared/agent_desk-1.0.0-py3-none-any.whl`. Record in this issue the time (target 15 minutes) and every point where the README was not enough; fix each in the README and rerun the affected part. Delete the account afterwards.
   - Owner, by hand, while waiting for CI: Settings, Advanced Security, Dependabot, Runner type "Standard GitHub runner". Then trigger a run (Insights, Dependency graph, Dependabot, "Check for updates") and confirm `gh api "repos/$R/actions/runs?per_page=20" --jq '.workflow_runs[] | select(.name|test("Dependabot|Graph")) | .id'` gives a run whose jobs (`gh api repos/$R/actions/runs/<id>/jobs --jq '.jobs[].labels'`) are `["ubuntu-latest"]` and finish `success`; then `gh api "repos/$R/dependency-graph/sbom" --jq '[.sbom.packages[].name] | length'` is above 30 and `gh api "repos/$R/dependabot/alerts?state=open" --jq length` is 0.
   - Settings that work while private, after one owner confirmation: `gh repo edit "$R" --description "<README one-liner>" --add-topic claude-code,coding-agents,macropad,hid,usb-display,macos,python,developer-tools --enable-projects=false --enable-squash-merge=false --enable-rebase-merge=false`.
10. **HUMAN GATE before the visibility change.** This issue's changes are on `main` and CI is green there. Show the owner, with file paths and numbers: the release audit (both gitleaks scans clean or every finding recorded; opengrep security results triaged; `uv audit` clean; zero unrecorded text hits in the tree and in GitHub texts); the residue that stays readable (old blobs, commit messages, issue edit history, the 16 remote branches); the history verdict; the commit email counts; the licence expression and the notices; the README with its media; the fresh-clone result and the rehearsal time; the settings list for after the flip. Ask with `AskUserQuestion`, one decision per question, up to four in one call: (1) make the repository public now, Yes or No; (2) accept the personal email on past commits being public, Yes or No (No stops here for a history rewrite that is planned separately); (3) apply the after-flip settings listed in Architecture Decisions, Yes or No; (4) create release `v1.0.0` from the current `main` with the wheel and sdist attached, Yes or No. Do not continue without a yes to (1) and (2).
11. **Visibility change, only after the yes.** `gh repo edit "$R" --visibility public --accept-visibility-change-consequences`. Then, on a yes to (3):
    - `gh repo edit "$R" --enable-secret-scanning --enable-secret-scanning-push-protection`
    - `gh api -X PUT "repos/$R/private-vulnerability-reporting"`
    - `gh api -X PUT "repos/$R/actions/permissions/workflow" -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false`
    - `gh api -X PUT "repos/$R/actions/permissions/fork-pr-contributor-approval" -f approval_policy=all_external_contributors`; if the endpoint answers 404, the owner sets it in Settings, Actions, General ("Require approval for all external contributors").
    - `gh api -X POST "repos/$R/rulesets" --input "$S/ruleset.json"` with:
      ```json
      {"name": "main", "target": "branch", "enforcement": "active",
       "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
       "rules": [
         {"type": "deletion"}, {"type": "non_fast_forward"},
         {"type": "pull_request", "parameters": {"required_approving_review_count": 0, "dismiss_stale_reviews_on_push": false, "require_code_owner_review": false, "require_last_push_approval": false, "required_review_thread_resolution": false, "allowed_merge_methods": ["merge"]}},
         {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": false, "required_status_checks": [{"context": "check"}]}}]}
      ```
    On a yes to (4): in the fresh clone at `origin/main`, `make build`, write the `[1.0.0]` section of `CHANGELOG.md` to `$S/release-notes.md`, then `gh release create v1.0.0 -R "$R" --target "$(git -C "$T/clone" rev-parse origin/main)" --title "agent-desk 1.0.0" --notes-file "$S/release-notes.md" "$T/clone/dist/agent_desk-1.0.0-py3-none-any.whl" "$T/clone/dist/agent_desk-1.0.0.tar.gz"`.
12. Public checks (Verification), then mark FN-99 `done` in `issues/_index.md` and tick the boxes.

## Security Considerations
- Going public cannot be undone in practice: clones, forks and caches keep what was published. That is why the audit runs first, the verdict is written down, and the flip is behind a gate the agent cannot pass alone.
- A suspected secret is a leaked secret: the owner rotates it at the provider, then it is recorded. Deleting the commit or editing the file is never the fix.
- The scans themselves must not leak: gitleaks runs with `--redact`; the audit in this issue records categories and counts, never a value, a private name, a path or a serial; the scan script and its name list stay in the scratchpad; opengrep never runs with `--config auto`.
- The photo and screenshots are checked for metadata (stripped by re-saving) and for content (only the generic fixture request on screen).
- `SECURITY.md` and private vulnerability reporting give a researcher a channel that is not a public issue; the bug template warns users not to post commands, transcripts, decision logs or tokens.
- Public-repository Actions: the workflow keeps `contents: read`, runs on `pull_request` only, the default token is read-only and cannot approve pull requests, and outside contributors' workflows wait for approval. Push protection blocks a secret before it lands.
- The log change removes the one path by which payload text could reach a log (a traceback's message), and the hygiene test stops it from coming back.

## Pattern to Copy
- `tests/test_theme.py` (source scan test), `src/agent_desk/displays/virtual/preview.py` (render and write), `docs/decisions/0001-macos-hid-via-ctypes.md` (tone of a document for strangers), `.github/dependabot.yml` (short YAML with the reason), the mutation runners used in FN-07 and FN-02, and the human gates of PP-02 and PP-05 (stop, show file paths, ask with `AskUserQuestion`, write the answer into the issue).

## Verification
- Command: `check` is green (lint, `mypy --strict src tests scripts`, pytest, `uv build` followed by `scripts/check_dist.py`), plus `uv run mypy --strict --platform linux src tests scripts`; at least 25 new tests.
- Command: `gitleaks git . -v --redact --log-opts="--all --full-history"` and `gitleaks dir . -v --redact` both end with "no leaks found" (or every finding is in `.gitleaksignore` with a reason).
- Command: `bash "$S/public_text_scan.sh" tree` prints only the false positives recorded in "Release audit"; the GitHub texts scan prints nothing new.
- Command: `uv run python -c "from PIL import Image; print(Image.open('docs/header.png').size)"` prints `(1200, 630)`; `make header` followed by `git status --porcelain docs/header.png` prints nothing (reproducible).
- Command: `unzip -p dist/agent_desk-1.0.0-py3-none-any.whl 'agent_desk-1.0.0.dist-info/METADATA' | grep -E '^(Version|License-Expression|License-File)'` shows `1.0.0`, `MIT AND OFL-1.1` and three licence files; `uv sync --locked` succeeds.
- Command: the clean-environment install in step 8 prints `agent-desk 1.0.0` and the run smoke passes.
- Command: the fresh-clone `make install check` in step 9 is green.
- Command (after the flip): `gh repo view "$R" --json isPrivate,licenseInfo -q '[.isPrivate, .licenseInfo.key]'` is `[false,"mit"]`; `curl -s -o /dev/null -w '%{http_code}' "https://github.com/$R"` without credentials is 200; `gh api "repos/$R" --jq '.security_and_analysis | [.secret_scanning.status, .secret_scanning_push_protection.status]'` is `["enabled","enabled"]`; `gh api "repos/$R/private-vulnerability-reporting" --jq .enabled` is `true`; `gh api "repos/$R/rules/branches/main" --jq '[.[].type] | sort'` lists `deletion`, `non_fast_forward`, `pull_request`, `required_status_checks`; `gh api "repos/$R/actions/permissions/workflow" --jq .default_workflow_permissions` is `read`; `gh api "repos/$R/community/profile" --jq '[.files.readme, .files.license, .files.contributing, .files.issue_template] | map(. != null)'` is all `true`.
- Command (after the release): in a clean environment, `env -i HOME="$T/home" PATH="$(dirname "$(command -v uv)"):/usr/bin:/bin" GIT_TERMINAL_PROMPT=0 UV_CACHE_DIR="$T/c" UV_TOOL_DIR="$T/tools" UV_TOOL_BIN_DIR="$T/bin" uv tool install "git+https://github.com/$R@v1.0.0"` succeeds without credentials and `"$T/bin/agent-desk" --version` prints `agent-desk 1.0.0`.
- Manual check: the rehearsal in step 9 within 15 minutes, recorded in this issue; the owner's answers at the gate recorded under "Release decision".

## Out of Scope
- Rewriting history, unless the owner decides it at the gate (then it is its own planned step, with `git filter-repo` and a force push the owner runs).
- Publishing to PyPI, a Homebrew formula, signed binaries, a documentation site, a GIF or video.
- A code of conduct, a pull request template, discussions, a wiki, sponsorship files.
- New features or fixes beyond the log change and what the audit forces; another issue's unfinished work (stop and report instead).
- Linux or Windows rehearsals; the Turing screen on macOS.
- Changing the owner's account settings (for example hiding the email on future commits); the gate mentions it, the owner decides.

## Checkpoint
- `Checkpoint: sim`, after step 1. Show the owner the release audit and the history verdict before any file is changed: a real secret, a file that must not be public, or a rewrite verdict changes every later step. Run `check` on the untouched branch, then stop and ask whether to continue.

---

# Release audit

Run on 2026-12-13 on `chore/FN-99-open-repo`, before any file was changed. The owner asked to carry on through the work before the visibility change without stopping at the checkpoint; the gate before the flip stays.

- `gitleaks git` over all refs: 185 commits scanned, no leaks. `gitleaks dir`: about 27 MB scanned, no leaks.
- `uv audit`: no known vulnerabilities in 41 packages.
- opengrep (Python rules, security category): four results, all false positives. `insecure-file-permissions` at `daemon/decision_log.py:50` and `daemon/transport.py:105` is a `chmod` to `0o700` that tightens permissions. `non-literal-import` at `cli.py:108` imports a module named in the fixed `_ENGINE_PREVIEWS` table. `dangerous-subprocess-use-audit` at `inputs/ch57x/tool.py:72` runs a fixed argv with no shell. Files opengrep could not fully parse were read by hand: the only process calls are that one and `service/launchd.py` (absolute `launchctl`, list argv, minimal environment); no `eval`, `exec`, `pickle` or `shell=True`.
- Tracked files matching the forbidden list: only the seven `.jsonl` fixtures under `tests/fixtures/transcripts/`, which are synthetic (`/work/...` and `/home/dev` paths, "generic reply" text). Accepted.
- History inventory: no file was ever deleted; the two files added and no longer in the tree were renamed (`views/usage/numbers.py` and its test). Largest blobs are the bundled fonts and the lock file.
- IPv4 literals: loopback addresses and the allowed test values; `1.2.3.4` is part of a USB port path in a test, not an address.
- Device serials: the one serial on the bus is the Turing screen's `USB35INCHIPSV2`, the same string on every unit of the model and already documented. No other serial in the tree or the history.
- Commit authors: 187 commits with the personal address, 50 with the GitHub noreply address. Owner's call at the gate (default: accepted).
- Remote branches that become public: 49.
- Public-text scan of the tree: the private citations found in 12 issue files (registry paths, internal convention files, Portuguese registry titles and option labels) were rewritten. What remains is false positives: public Claude Code and macOS paths, fixture homes, quoted pt-BR catalog strings, the "Type" label, mock project names, a competitor in `DISCOVERY.md` and two ordinary words.
- Commit messages: clean (the only email hits are Dependabot's sign-off lines).
- GitHub texts: issue #2's body carries the same private citations the FN-00b file had; pull request #51's body cites a file in a private repository. Both are fixed by an owner-confirmed body edit; the edit history stays visible as accepted residue.

Verdict: no secret, no file that must stay private, nothing that calls for a history rewrite. Old versions of issue files keep private references in history: accepted residue, counted above.

Fresh clone of the branch from GitHub: `make install check` green (lint, mypy on 229 files, 3306 tests, build and the dist check). The wheel installed in a clean virtual environment prints `agent-desk 1.0.0` and its previews write 22, 14 and 12 frames plus the virtual display page, matching the README.

FN-24 (a reserved area shaped as a notch) was opened on 2026-12-14, after this audit, from the owner's look at the Turing screen. The owner scheduled it after the release; it does not block FN-99.

# After the gate

The owner said yes on 2026-12-15 and the repository went public. Then: secret scanning and push protection, private vulnerability reporting, a read-only default workflow token, approval for workflows from outside contributors, a `pull_request` trigger on CI (minutes are free on a public repository and the ruleset needs the check), a ruleset on `main` (no deletion, no force push, merge-commit pull requests, `check` required), and release v1.0.0 with the wheel and sdist. With no login, the repository, the README images and the release wheel return 200, and the README install line installs `agent-desk 1.0.0`.
