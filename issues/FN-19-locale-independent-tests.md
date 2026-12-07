# [FN-19] Tests that pass under any system locale

## Type
Functional · test hygiene

## Description
Three tests fail when the suite runs in a terminal whose locale is not English. With `LANG=pt_BR.UTF-8` (also on a clean `main`):

- `tests/test_preview.py::test_a_view_that_writes_files_gets_them_written_with_their_folders` expects `frames` in the CLI output and gets `2 quadros gravados em ...`.
- `tests/test_virtual_page.py::test_the_preview_frames_are_the_pp01_frames` compares rendered frame bytes, and the text drawn in the frame is translated.
- `tests/test_web_server.py::test_each_new_frame_is_announced_and_the_state_is_the_controls_the_page_shows` expects `aria` labels like `Key 1: ALLOW` and gets `Tecla 1: ALLOW`.

The cause is the same in all three: when nothing is passed, `i18n.resolve_locale()` reads `AGENT_DESK_LOCALE`, then the process locale, then `LANG`. The tests assume English without saying so, so they pass on CI (English runner) and fail for a contributor whose machine speaks another language. Today the workaround is running `make check` with `LANG=en_US.UTF-8`.

## Requirements
- Every test that assumes a language says which one, so the suite gives the same result under `en`, `pt-BR` and `es` system locales.
- The default for the suite is fixed in one place (for example an autouse fixture in `tests/conftest.py` that sets `AGENT_DESK_LOCALE=en`), not repeated per test.
- Tests of locale resolution itself keep exercising the real lookup: they pass `env` explicitly or clear the fixture's variable, so pinning the suite does not hide a bug in `resolve_locale`.
- No production code changes, unless a test shows a path that ignores `AGENT_DESK_LOCALE`.

## Scenarios
- Happy path: `make check` is green with `LANG=pt_BR.UTF-8`, `LANG=es_ES.UTF-8` and `LANG=en_US.UTF-8`.
- Edge: `LC_ALL` set to a non-English locale while `LANG` is English: still green.
- Error: a test that wants a translated string sets its locale explicitly and still checks the translation.

## Acceptance Criteria
- [ ] The three tests above pass with `LANG=pt_BR.UTF-8` and `LC_ALL=pt_BR.UTF-8`
- [ ] The full suite passes under `pt_BR`, `es_ES` and `en_US` locales
- [ ] The locale-resolution tests still fail when `resolve_locale` is broken (checked by a mutation)
- [ ] `make check` green without a `LANG` override

## Dependencies
- FN-01

---

# Implementation Plan

## Prerequisites
- None. FN-01 is done.

## Priorities
1. The suite gives the same result under any system locale.
2. The real locale lookup stays tested (no test of `resolve_locale` is quietly pinned).
3. No production code change.

## Reusable Code Found
- `src/agent_desk/i18n.py`: `resolve_locale(env=None)` reads `AGENT_DESK_LOCALE` first, then `locale.getlocale()[0]` (only when `env is None`), then `LANG`. Setting `AGENT_DESK_LOCALE=en` in `os.environ` pins every caller that passes no `env`, and subprocesses inherit it.
- `tests/test_i18n.py::test_resolve_locale` already passes `env` explicitly, so a suite-wide pin does not touch it. It never covers the `env is None` branch (the process locale).
- pytest's `monkeypatch` is what every test already uses to set the variable (`tests/test_devices_cli.py:17` has an autouse fixture doing it for one file).

## Knowledge Registry
- No entry matches. A finding worth recording after delivery, if it holds: Python sets `LC_CTYPE` from the environment at startup, so `locale.getlocale()` reflects `LC_ALL`/`LC_CTYPE`/`LANG` without any `setlocale` call.

## Architecture Decisions
- One autouse fixture in a new `tests/conftest.py` sets `AGENT_DESK_LOCALE=en` for every test. Measured during planning: the full suite under `LANG=pt_BR.UTF-8 LC_ALL=pt_BR.UTF-8` with `AGENT_DESK_LOCALE=en` exported gives 3109 passed and 1 skipped. Without it, 4 tests fail (the three listed plus `tests/test_web_server.py::test_the_page_and_the_state_carry_the_quota_sentence`).
- Tests that want another language keep their own `monkeypatch.setenv("AGENT_DESK_LOCALE", loc)`. It runs after the autouse fixture and wins.
- Per-test pins to `en` on `os.environ` become redundant and are removed, so the default lives in one place. Explicit `env={...}` mappings passed to a daemon or a function stay: they are arguments, not the process environment.
- The `env is None` branch of `resolve_locale` gets its own tests, which remove the pinned variable and fake `locale.getlocale`. That keeps the real lookup covered even though the suite pins it.

## Files to Create
| File | Purpose |
|------|---------|
| `tests/conftest.py` | Autouse fixture pinning the suite to English |

### tests/conftest.py
- Module docstring: the suite pins `AGENT_DESK_LOCALE=en` so results don't depend on the machine's locale; a test that wants another language sets the variable itself, and tests of the lookup remove it.
- `@pytest.fixture(autouse=True) def _english(monkeypatch: pytest.MonkeyPatch) -> None: monkeypatch.setenv("AGENT_DESK_LOCALE", "en")`.
- Nothing else in this file.

## Files to Modify
| File | Changes |
|------|---------|
| `tests/test_i18n.py` | Three tests: the process-locale branch, LANG as fallback, the suite pin |
| `tests/test_remap.py` | Drop the redundant pin at line 520 |
| `tests/test_devices_cli.py` | Drop the pin at line 20; rename the fixture `_english_and_no_config` to `_no_config` |
| `tests/test_web_open.py` | Drop the pin at line 220 |
| `tests/test_cli.py` | Drop the pin at line 103 |
| `tests/test_service_launchd.py` | Drop the pin at line 380 |

### tests/test_i18n.py
- `test_with_nothing_set_the_process_locale_decides`: `monkeypatch.delenv("AGENT_DESK_LOCALE", raising=False)`, `monkeypatch.setattr(locale, "getlocale", lambda *a: ("pt_BR", "UTF-8"))`, then `assert resolve_locale() == "pt-BR"` and `assert t("devices.count", count=2)` equals the pt-BR text (read the expected string from `messages/pt-BR.json` through `t(..., "pt-BR")`).
- `test_with_no_process_locale_lang_decides`: delete the variable, fake `getlocale` returning `(None, None)`, `monkeypatch.setenv("LANG", "es_ES.UTF-8")`, `assert resolve_locale() == "es"`.
- `test_the_suite_is_pinned_to_english`: with the conftest pin in place and `getlocale` faked to `("pt_BR", "UTF-8")`, `resolve_locale() == "en"`. This documents the pin and fails if the conftest goes away.
- Do not change `test_resolve_locale`.

### Other files
- Delete only the `monkeypatch.setenv("AGENT_DESK_LOCALE", "en")` line. Leave every non-`en` pin (`test_virtual_page.py:342`, `test_devices_cli.py:122`, `test_web_open.py:271`, `test_cli.py:78`) and every explicit `env={...}` mapping (`test_sources_daemon.py:49`, `test_turing_daemon.py:52,184`, `test_statusline.py:373`, `test_service_spec.py`) as they are.
- In `test_devices_cli.py`, after removing the line the fixture only sets the config path: rename it to `_no_config` (nothing requests it by name).

## Data Requirements
- None.

## Testing Strategy
- The fix is itself a test change. Proof is running the suite under three locales (see Verification).
- Mutation pass (temporary, restored after each run, with `PYTHONDONTWRITEBYTECODE=1` and `__pycache__` removed, per the registry note on mutation runs):
  1. In `resolve_locale`, drop the `pt` mapping: `test_resolve_locale` and `test_with_nothing_set_the_process_locale_decides` fail.
  2. Ignore `locale.getlocale()` (always `None`): `test_with_nothing_set_the_process_locale_decides` fails.
  3. Read `LANG` before `AGENT_DESK_LOCALE`: `test_resolve_locale` fails.
  4. Delete the conftest fixture: `test_the_suite_is_pinned_to_english` fails, and under `LANG=pt_BR.UTF-8` the four tests above fail.

## Implementation Order
1. `tests/conftest.py` (the riskiest step: run the four failing tests under `LANG=pt_BR.UTF-8 LC_ALL=pt_BR.UTF-8` right after it, they must pass).
2. New tests in `tests/test_i18n.py`.
3. Remove the redundant pins.
4. Mutation pass.
5. Full suite under the three locales, then `check` with no override.

## Security Considerations
- None: test-only change.

## Pattern to Copy
- `tests/test_devices_cli.py:16-21`: the autouse `monkeypatch.setenv` fixture, moved up to the suite.

## Verification
- Command: `for l in pt_BR.UTF-8 es_ES.UTF-8 en_US.UTF-8; do LANG=$l LC_ALL=$l uv run --offline pytest -q -p no:cacheprovider | tail -1; done` (expected: the same pass count three times, 0 failed).
- Edge: `LANG=en_US.UTF-8 LC_ALL=pt_BR.UTF-8 uv run --offline pytest -q -p no:cacheprovider | tail -1` (0 failed).
- `check` with no `LANG` override from a terminal in `pt_BR.UTF-8` (the owner's default).
- Done when: the four runs and `check` are green and the four mutants are killed; the delivery carries the pass counts per locale and the mutation results.

## Out of Scope
- No change to `src/` (the lookup order is right; the tests were wrong).
- No new locale, no catalog change, no README change (nothing documents the `LANG` workaround).
- Do not rewrite tests that pin a non-English locale, and do not touch explicit `env` mappings.
- Do not add pytest-xdist or other plugins.

## Checkpoint
- `Checkpoint: nao`

## Delivery notes
- Done as planned: `tests/conftest.py` pins `AGENT_DESK_LOCALE=en`, three new tests in `tests/test_i18n.py` cover the process-locale branch, the `LANG` fallback and the pin, and the five redundant `en` pins are gone. No change to `src/`.
- The mutation pass found a flaw in the first version of `test_with_nothing_set_the_process_locale_decides`: it removed `AGENT_DESK_LOCALE` but left the machine's `LANG`, so under `LANG=pt_BR.UTF-8` the result was `pt-BR` even with `getlocale` ignored. The test now sets `LANG=en_US.UTF-8`, and all four mutants are killed.
- Full suite: `pt_BR.UTF-8` 3112 passed and 1 skipped (the load-guarded timing test in `tests/test_hook.py`, the machine was busy on that run), `es_ES.UTF-8` 3113 passed, `en_US.UTF-8` 3113 passed, `LANG=en_US.UTF-8 LC_ALL=pt_BR.UTF-8` 3113 passed. `check` with no override from a `pt_BR.UTF-8` terminal is green.
