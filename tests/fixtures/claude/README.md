# Claude Code hook fixtures

Each `<name>.payload.json` is a hook payload as Claude Code delivers it on stdin, and `<name>.event.json` is the neutral event the adapter must produce for it (with `ts` fixed to `2026-01-02T03:04:05Z`).

These are not recordings. They are adapted from the JSON examples in the Claude Code hooks reference, keeping its field names, and the scenarios are made up. A real capture can replace or join them later.

`permission_request_bash`, `post_tool_use_bash` and `permission_denied_bash` share the same `tool_input` on purpose: they must yield the same request key.
