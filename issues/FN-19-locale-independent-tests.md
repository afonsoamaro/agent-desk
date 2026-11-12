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
