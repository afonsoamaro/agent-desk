"""`agent-desk hook <event>`: Claude Code's hook command.

Forwards a validated event to the daemon and, for permission requests, waits for a decision.
It always exits 0 and prints nothing unless a decision is `allow` or `deny`: any failure hands
the decision back to Claude Code's own prompt.

Startup speed matters (the daemon may be down and the hook must still return quickly), so this
module imports no asyncio, no OpenTelemetry and no CLI machinery. For the same reason the hook
emits no spans: the daemon measures the same round trip (`daemon.hook_round_trip`).
"""

from collections.abc import Mapping
from datetime import datetime
from typing import BinaryIO, TextIO

from agent_desk import paths
from agent_desk.agents.claude_code import MAX_RAW, parse_hook, render_decision
from agent_desk.core.events import Decision, Ignored, is_acceptable
from agent_desk.daemon.transport import WIRE_VERSION, Transport, UnixTransport, permission_wait

# The daemon's own limit fires first; the hook waits a little longer before giving up.
HOOK_WAIT_MARGIN = 5.0


def _decision_from_reply(
    reply: dict[str, object] | None,
    request_key: str,
    suggestions: list[dict[str, object]] | None,
) -> Decision | None:
    """A usable allow/deny for exactly this request, or None (= pass).

    A permission update is let through only on `allow`, as exactly one of the entries Claude Code
    put in `permission_suggestions` for this very hook call, and only of an offerable kind: the
    copy this process received is the most trustworthy one there is, so a daemon bug can never
    write a rule it was not offered, nor a mode such as `bypassPermissions` it was.
    """
    if reply is None or reply.get("v") != WIRE_VERSION:
        return None
    raw = reply.get("decision")
    if not isinstance(raw, dict) or raw.get("request_key") != request_key:
        return None
    behavior, by = raw.get("behavior"), raw.get("by")
    message, updated = raw.get("message"), raw.get("updated_permissions")
    if behavior not in ("allow", "deny") or by not in ("console", "source"):
        return None
    if message is not None and not isinstance(message, str):
        return None
    if updated is not None and not (behavior == "allow" and is_acceptable(updated, suggestions)):
        return None
    return Decision(request_key, behavior, by, message, updated)


def run_hook(
    event_name: str,
    *,
    stdin: BinaryIO,
    stdout: TextIO,
    env: Mapping[str, str],
    now: datetime,
    transport: Transport | None = None,
) -> int:
    try:
        result = parse_hook(event_name, stdin.read(MAX_RAW + 1), now=now)
        if isinstance(result, Ignored):
            return 0
        link = transport or UnixTransport(paths.socket_path(env))
        message = {"v": WIRE_VERSION, "event": result.to_dict()}
        if result.kind != "permission_requested" or not result.request_key:
            link.send(message)
            return 0
        reply = link.ask(message, timeout=permission_wait(env) + HOOK_WAIT_MARGIN)
        decision = _decision_from_reply(reply, result.request_key, result.suggestions)
        if decision is not None:
            stdout.write(render_decision(decision))
            stdout.flush()
        return 0
    except Exception:
        return 0
