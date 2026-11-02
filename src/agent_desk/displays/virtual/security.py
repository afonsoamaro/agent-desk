"""The checks every request passes, and the token that guards every action.

The order is fixed and every failure is a 403 with a fixed reason code. `check_common` runs on
every request before anything is routed: the `Host` must be exactly this server's, so a page on
another name that resolves to the loopback (DNS rebinding) gets nothing, not even a 404. An
`Origin` that is present must be exactly this server's, and so must be a present `Sec-Fetch-Site`
(a same-origin request or a user's own navigation). `check_action` adds what an action needs: the
`Origin` is required (a browser always sends it on a POST) and the per-run token must be present
and equal, compared in constant time.
"""

import hmac
import secrets
from enum import StrEnum

from agent_desk.displays.virtual.http import Request

TOKEN_HEADER = "x-agent-desk-token"
_FETCH_SITES = ("same-origin", "none")


class Rejection(StrEnum):
    BAD_HOST = "bad_host"
    BAD_ORIGIN = "bad_origin"
    CROSS_SITE = "cross_site"
    NO_ORIGIN = "no_origin"
    NO_TOKEN = "no_token"
    BAD_TOKEN = "bad_token"


def new_token() -> str:
    """256 bits, URL-safe (43 characters)."""
    return secrets.token_urlsafe(32)


def host_of(port: int) -> str:
    return f"127.0.0.1:{port}"


def origin_of(port: int) -> str:
    return f"http://{host_of(port)}"


def check_common(request: Request, port: int) -> Rejection | None:
    if request.headers.get("host") != host_of(port):  # a missing Host is a different value too
        return Rejection.BAD_HOST
    origin = request.headers.get("origin")
    if origin is not None and origin != origin_of(port):
        return Rejection.BAD_ORIGIN
    site = request.headers.get("sec-fetch-site")
    if site is not None and site not in _FETCH_SITES:
        return Rejection.CROSS_SITE
    return None


def check_action(request: Request, port: int, token: str) -> Rejection | None:
    common = check_common(request, port)
    if common is not None:
        return common
    if request.headers.get("origin") is None:
        return Rejection.NO_ORIGIN
    sent = request.headers.get(TOKEN_HEADER)
    if not sent:
        return Rejection.NO_TOKEN
    # both are visible ASCII (the parser guarantees it for the header, `token_urlsafe` for ours)
    if not hmac.compare_digest(sent.encode("ascii"), token.encode("ascii")):
        return Rejection.BAD_TOKEN
    return None
