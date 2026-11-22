# Claude Code hook fixtures

Each `<name>.payload.json` is a hook payload as Claude Code delivers it on stdin, and `<name>.event.json` is the neutral event the adapter must produce for it (with `ts` fixed to `2026-01-02T03:04:05Z`).

These are not recordings. They are adapted from the JSON examples in the Claude Code hooks reference, keeping its field names, and the scenarios are made up. A real capture can replace or join them later.

`permission_request_bash`, `post_tool_use_bash` and `permission_denied_bash` share the same `tool_input` on purpose: they must yield the same request key.

`statusline_*.json` are status line payloads, shaped after the "Available data" example in the Claude Code status line reference, with made-up values. `full` carries both usage windows as floats and `integers` as integers (what Claude Code 2.1.329 sent in the FN-18 spike); `no_rate_limits` is the payload before the first API response; `session_only` and `spend_limit_only` lack a window; each `bad_*` breaks one value of one window. A payload over the 1 MiB parse limit is built in the test instead of stored here.
