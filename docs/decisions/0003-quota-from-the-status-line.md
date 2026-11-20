# 0003. Take the quota percentages from Claude Code's status line input

Status: accepted (checkpoint of FN-18).

## Context

The quota indicator (PP-05) shows two numbers: how much of the session window and of the weekly quota the agent has already used. The engine needs a source for them that is public and supported, that needs no credential the engine would have to read or store, and that says exactly what it reports.

## Decision

The source is the JSON that Claude Code hands its own status line command. A new command, `agent-desk statusline`, is that command. It reads the JSON on stdin, keeps the two windows and a one-way marker, sends one line to the daemon over the existing unix socket and exits 0, always. It has two forms:

- `agent-desk statusline` prints a status of its own: the labeled compact text (`session 25% · week 87%`, `-` for a missing window). This form is for a user who has no status line.
- `agent-desk statusline --pass | <their own command>` copies stdin to stdout byte for byte, closes stdout, and only then talks to the daemon. A user who already has a status line keeps it, and that command reads exactly what Claude Code sent. agent-desk never runs anybody else's command.

The built-in `statusline` quota provider is the default. A private plugin can replace it through the data-provider seam (`quota.provider`), and `none` turns the numbers off.

## Verified against the source

Read on 2026-11-05 in the Claude Code documentation:

- Status line page, "Available data": "`rate_limits.five_hour.used_percentage`, `rate_limits.seven_day.used_percentage` | Percentage of the 5-hour or 7-day rate limit consumed, from 0 to 100" and "`rate_limits.five_hour.resets_at`, `rate_limits.seven_day.resets_at` | Unix epoch seconds when the 5-hour or 7-day rate limit window resets".
- Same page, "Fields that may be absent": `rate_limits` "appears only for claude.ai Pro, Max, and Ultra subscribers, or behind a Claude apps gateway that sets a spend limit for you. Even then, it appears only after the first API response in the session. Each window (`five_hour`, `seven_day`, `spend_limit`) may be independently absent, and Claude Code drops a window once its `resets_at` time passes."
- Same page, "When the status line updates": once when a session starts or resumes, then on a new assistant message, after `/compact`, on a permission or vim mode change, on a `refreshInterval` tick, and when a window in the last payload reaches its `resets_at`. Updates are debounced at 300 ms, and a new update cancels a script that is still running.
- Same page: `cost.total_api_duration_ms` is the total time spent waiting for API responses, and `session_id` identifies the session.
- Settings reference: `statusLine` can be set in any settings file, so a project's own `statusLine` replaces the user's there. `disableAllHooks` also turns off a custom status line.
- Hooks: no event input carries a rate-limit number. The only related items are the `StopFailure` error type `rate_limit` and the `quota_auto_resume_*` notification matchers, which are events, not numbers.
- Monitoring (OpenTelemetry): metrics cover tokens, cost, lines and sessions. None covers rate limits or quotas.
- `claude --help` has no flag or subcommand that prints usage or limits. `--settings <file-or-json>` loads extra settings.

Measured on 2026-11-20 on the owner's Mac (Claude Code 2.1.329, Max subscription), with a throwaway probe as the status line. The probe recorded only booleans and the version. It was loaded with `claude --settings <file>`, and the user's settings file was not touched. The session got two short prompts and one permission-mode toggle.

- `--settings` replaced the user's status line for that session: the probe's word showed in its place.
- The probe ran 7 times. On the first run, at session start, `rate_limits` was absent, as documented. From the first response on, every run carried both `five_hour` and `seven_day`, each `used_percentage` was a number from 0 to 100, and each `resets_at` was an integer in the future. No other window appeared.
- `used_percentage` arrived as an integer in every run, while the documentation's example shows floats (`23.5`). The parser accepts both.
- `cost.total_api_duration_ms` was present in every run. Its value with the session id changed on 5 runs and stayed the same on the last 2. The responses and the background requests that follow them account for the changes. At least one of the two unchanged runs came after the mode toggle.
- A first attempt left no record, and its cause was not found. In the second attempt the probe also showed on the status line whether its write succeeded, and every run wrote its line.

## Not verified

- Whether a permission-mode toggle can ever coincide with a change in `total_api_duration_ms`. The probe could not tell which run was the toggle. If it can, a toggle refreshes the reading's age without a new number. The cost is that an old reading stays current up to one more staleness period, never a wrong number.
- Whether the percentages include usage from other clients of the same account (the web app, another machine). The documentation does not say. The README says "as reported by Claude Code".
- Whether subagent responses update the numbers, and the precision beyond the integers observed.

## Alternatives that lost

- **Hooks**: no hook input carries the numbers.
- **OpenTelemetry**: no metric or event carries them.
- **The transcripts' `quotaLimits` object**: undocumented, present on a few dozen of 118k assistant lines, only when a limit is hit, and without a percentage.
- **An HTTP endpoint called with the user's OAuth token**: undocumented, and it needs a credential the engine would have to read or store, which the issue rejects.
- **The gateway's `spend_limit`**: only behind a Claude apps gateway, and it measures spend, not the session and weekly windows. Ignored.

## Meaning of the numbers

- "Session" is Claude Code's rolling `five_hour` window and "week" is its `seven_day` window.
- Both are **percent already used**, as Claude Code reports them, so nothing is converted from "remaining".
- Shown as an integer rounded down: the screen never claims more than is used, and shows `100%` only when the window is full.

## Refresh rate and staleness

- Event-driven: a report reaches the daemon within the status line's 300 ms debounce plus the client's run time, and the host's one-second tick draws it, so the corner changes within about 1.5 s of an assistant message. A `refreshInterval` adds nothing, since a tick carries no new number.
- The client sends `marker = blake2b(session_id + NUL + total_api_duration_ms)`, 8 bytes as hex. The session id never leaves the client process. The daemon ignores a marker it saw among the last 256, so a re-run without a new response cannot refresh the reading's age or overwrite a newer reading from another session. A report without a marker is accepted with the time it arrived.
- A reading older than `quota.stale_seconds` (default 900, 60 to 86400) is "no data", and so is one dated more than 60 s in the future. A window whose `resets_at` has passed is "no data" until the next response.
- Several sessions on one account: the newest fresh report wins, whichever session sent it.

## What the user provides

- A claude.ai Pro, Max or Ultra login in Claude Code. An API-key user never gets `rate_limits`, and the corner shows `- / -`.
- A `statusLine` entry that runs `agent-desk statusline`, in one of the two forms.

Nothing else is needed: no credential, token or account id. The engine reads none and stores none.

## Consequences

- A project with its own `statusLine`, or with `disableAllHooks`, sends no numbers from its sessions.
- One account per machine is assumed. Two accounts would alternate.
- The status line JSON also holds the session id, the working directory, the transcript path, the model and the cost. The client keeps four numbers and a one-way digest, sends only those, and writes no file and no log.
- The socket is the trust boundary. The daemon re-validates every field and accepts only the user's own uid. A false report can change only what the corner says, never a decision.
- A private plugin can supply the numbers from elsewhere through the data-provider seam, with the same validator.
