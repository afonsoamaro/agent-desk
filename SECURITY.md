# Security policy

agent-desk answers permission requests for a coding agent, so a flaw can approve a command you never saw. Please report one privately.

## Reporting

Use GitHub private vulnerability reporting: <https://github.com/afonsoamaro/agent-desk/security/advisories/new>. That is the only channel. Please do not open a public issue, and do not post the problem anywhere else first.

Give the version (`agent-desk --version`), your macOS version, what you did, what you expected and what happened. A minimal way to reproduce it helps most. Do not include real commands, transcripts, decision logs or tokens from your own sessions; a made-up example is enough.

This is a one-maintainer project, so timing is best effort: an acknowledgement within 7 days, and a fix or a decision within 30. You will get credit in the advisory unless you prefer not to.

## Supported versions

Only the latest release gets fixes.

## In scope

- Any path to `allow` or `deny` without a key press on a displayed request, or without the page token.
- The socket reachable by another user.
- Another origin acting on the virtual display page.
- `agent-desk install-hooks` writing anything it did not show in its diff.
- A decision source deciding a request it was not shown.
- A log, span or file that carries a command, a path or transcript text.

## Accepted risks

These are known and documented, so they are not vulnerabilities:

- Any process running as your user can connect to the socket and read the virtual display page's frames. The socket protects against other users, not against your own malware. See [Daemon and hook](docs/how-it-works.md#daemon-and-hook).
- The page is read-only without its token, but it still shows the frames, so another process on the machine that reaches the loopback can read the commands that are waiting.
- The token sits in the browser's history entry until the daemon restarts, when a new token makes it useless.
- There is no TLS on the loopback.
- An enabled decision source is a full approver that runs as you, in the daemon's process. See [Isolation and the threat model](docs/plugins.md#isolation-and-the-threat-model).

The reasoning is in [How it works](docs/how-it-works.md#virtual-display).
