import asyncio
import re
from collections.abc import Awaitable, Callable
from io import BytesIO

import pytest
from PIL import Image

from agent_desk.displays.virtual.display import SIZE
from agent_desk.displays.virtual.http import SECURITY_HEADERS
from agent_desk.displays.virtual.page import controls_state
from agent_desk.displays.virtual.server import MAX_CONNECTIONS, MAX_STREAMS, VirtualDisplayServer
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.contract import Bindings
from agent_desk.views.quota_text import Quota
from tests.web_helpers import FakeConsole, FakeHost, Stream, fetch, make_server

RED = Image.new("RGB", SIZE, "red")
BLUE = Image.new("RGB", SIZE, "blue")


def _serving(
    scenario: Callable[[VirtualDisplayServer, FakeConsole, FakeHost], Awaitable[None]],
    *,
    host: FakeHost | None = None,
    console: FakeConsole | None = None,
    ping_interval: float = 15.0,
) -> None:
    async def run() -> None:
        server, fake_console, fake_host, _ = make_server(console, host, ping_interval=ping_interval)
        await server.start()
        try:
            await scenario(server, fake_console, fake_host)
        finally:
            await server.stop()

    asyncio.run(run())


# --- the routes -----------------------------------------------------------------------------


def test_the_page_is_served_read_only_with_its_assets_named() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, headers, body = await fetch(server.port, "/")
        page = body.decode()
        assert status == 200 and headers["content-type"] == "text/html; charset=utf-8"
        assert 'href="page.css"' in page and "frame.png?seq=0" in page
        assert page.count(" disabled") >= 6  # until a script finds a token, every button is off
        assert "ALLOW" in page and 'role="status"' in page

    _serving(scenario)


def test_the_favicon_request_is_answered_with_no_content_and_not_an_error() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, headers, body = await fetch(server.port, "/favicon.ico")
        assert (status, body) == (204, b"") and "content-length" not in headers
        for name, value in SECURITY_HEADERS.items():
            assert headers[name.lower()] == value

    _serving(scenario)


def test_the_stylesheet_the_script_and_the_fonts_are_served() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, headers, body = await fetch(server.port, "/page.css")
        assert status == 200 and headers["content-type"] == "text/css; charset=utf-8"
        assert b"--bg" in body
        status, headers, _ = await fetch(server.port, "/page.js")
        assert status == 200 and headers["content-type"] == "text/javascript; charset=utf-8"
        for name in ("JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf"):
            status, headers, body = await fetch(server.port, f"/fonts/{name}")
            assert status == 200 and headers["content-type"] == "font/ttf" and len(body) > 10_000
            assert "no-store" not in headers.get("cache-control", "")  # a font may be cached

    _serving(scenario)


@pytest.mark.parametrize(
    "path",
    [
        "/fonts/other.ttf",
        "/fonts/",
        "/fonts",
        "/fonts/JetBrainsMono-Regular.ttf.bak",
        "/nope",
        "/page.css/x",
    ],
)
def test_anything_else_is_a_404(path: str) -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, _, _ = await fetch(server.port, path)
        assert status == 404

    _serving(scenario)


@pytest.mark.parametrize(
    "path", ["/fonts/../page.css", "/fonts/%2e%2e/page.css", "/fonts/..%2fpage.css"]
)
def test_a_path_that_climbs_is_refused_before_it_reaches_the_routes(path: str) -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, _, body = await fetch(server.port, path)
        assert status == 400 and b"ttf" not in body and b"--bg" not in body

    _serving(scenario)


@pytest.mark.parametrize(
    "path", ["/?a=1", "/page.css?x=1", "/events?x=1", "/frame.png?x=1", "/frame.png?seq=abc"]
)
def test_a_query_is_only_for_the_frame_and_only_a_number(path: str) -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, _, _ = await fetch(server.port, path)
        assert status == 404

    _serving(scenario)


def test_every_route_carries_the_security_headers_and_never_a_cookie_or_cors_header() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        for path in (
            "/",
            "/page.css",
            "/page.js",
            "/frame.png",
            "/fonts/JetBrainsMono-Bold.ttf",
            "/nope",
        ):
            status, headers, _ = await fetch(server.port, path)
            for name, value in SECURITY_HEADERS.items():
                assert headers[name.lower()] == value, (path, name)
            assert "set-cookie" not in headers and not [
                h for h in headers if h.startswith("access-control")
            ]
            if not path.startswith("/fonts/"):
                assert headers["cache-control"] == "no-store", path
            assert status in (200, 404)
        stream = await Stream.open(server.port)
        head = await stream.head()
        assert head["content-type"].startswith("text/event-stream") and "content-length" not in head
        assert "set-cookie" not in head and not [h for h in head if h.startswith("access-control")]
        for name, value in SECURITY_HEADERS.items():
            assert head[name.lower()] == value
        await stream.close()

    _serving(scenario)


# --- the frame --------------------------------------------------------------------------------


def _png(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data)).convert("RGB")


def test_before_any_frame_the_image_is_a_blank_one_of_the_display_size() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        status, headers, body = await fetch(server.port, "/frame.png")
        assert status == 200 and headers["content-type"] == "image/png"
        image = _png(body)
        assert image.size == SIZE and image.getcolors(1) is not None  # one flat color

    _serving(scenario)


def test_after_a_push_the_image_is_that_frame_and_the_query_is_ignored() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        server._display.push(RED, None)
        for path in ("/frame.png", "/frame.png?seq=1", "/frame.png?seq=999999999"):
            _, _, body = await fetch(server.port, path)
            assert _png(body).tobytes() == RED.tobytes()
        server._display.push(BLUE, None)
        _, _, body = await fetch(server.port, "/frame.png?seq=2")
        assert _png(body).tobytes() == BLUE.tobytes()

    _serving(scenario)


# --- the event stream ---------------------------------------------------------------------------


def test_the_stream_says_how_to_retry_and_sends_the_state_on_connect() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        stream = await Stream.open(server.port)
        await stream.head()
        assert await stream.block() == "retry: 1000"
        state = await stream.state()
        assert (state["width"], state["height"]) == SIZE and state["seq"] == 1
        keys = state["keys"]
        assert isinstance(keys, list) and len(keys) == 3
        assert [k["label"] for k in keys] == ["ALLOW", "DENY", "TERMINAL"] and state[
            "knob"
        ] == "next"
        await stream.close()

    _serving(scenario, host=FakeHost(frame=RED))


def test_each_new_frame_is_announced_and_the_state_is_the_controls_the_page_shows() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        stream = await Stream.open(server.port)
        first = await stream.state()
        server._display.push(BLUE, None)
        second = await stream.state()
        assert second["seq"] == int(str(first["seq"])) + 1
        assert console.current is not None
        expected = controls_state(console.current, "en").to_dict()
        assert {k: second[k] for k in ("keys", "knob")} == expected
        # the page's HTML and the JSON are one description: same aria text on the same buttons
        _, _, body = await fetch(server.port, "/")
        aria = dict(re.findall(r'aria-label="([^"]+)" data-input="(key\d)"', body.decode()))
        keys = second["keys"]
        assert isinstance(keys, list)
        assert [aria[str(k["aria"])] for k in keys] == ["key1", "key2", "key3"]
        await stream.close()

    _serving(scenario, host=FakeHost(frame=RED))


def test_the_stream_follows_the_bindings_the_console_reports() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        stream = await Stream.open(server.port)
        await stream.state()
        console.current = Bindings(
            approval_bindings(has_request=True, confirming=False, loc="en").keys[:1],
            "◀▶ next",
            "◀▶",
        )
        server._display.push(BLUE, None)
        state = await stream.state()
        keys = state["keys"]
        assert isinstance(keys, list) and [k["used"] for k in keys] == [True, False, False]
        console.current = None  # no active view: nothing to press
        server._display.push(RED, None)
        state = await stream.state()
        keys = state["keys"]
        assert isinstance(keys, list) and not any(k["used"] for k in keys) and state["knob"] == ""
        await stream.close()

    _serving(scenario, host=FakeHost(frame=RED))


def test_the_first_watcher_attaches_the_display_and_the_last_one_leaving_detaches_it() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        assert host.attaches == 0  # nobody is watching: no display is attached
        one = await Stream.open(server.port)
        await one.state()
        two = await Stream.open(server.port)
        await two.state()
        assert host.attaches == 1 and server._display.watchers == 2
        await one.close()
        assert host.detaches == 0  # one tab is still watching
        await two.close()
        assert host.detaches == 1 and server._display.watchers == 0
        three = await Stream.open(server.port)  # and a new tab attaches it again
        await three.state()
        assert host.attaches == 2
        await three.close()

    _serving(scenario)


def test_two_tabs_both_get_every_frame() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        one, two = await Stream.open(server.port), await Stream.open(server.port)
        await one.state()
        await two.state()
        server._display.push(BLUE, None)
        assert (await one.state())["seq"] == (await two.state())["seq"]
        await one.close()
        await two.close()

    _serving(scenario, host=FakeHost(frame=RED))


def test_a_ninth_tab_is_turned_away_and_a_freed_place_can_be_used_again() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        streams = [await Stream.open(server.port) for _ in range(MAX_STREAMS)]
        for stream in streams:
            await stream.state()
        status, _, _ = await fetch(server.port, "/events")
        assert status == 503
        await streams[0].close()
        again = await Stream.open(server.port)
        await again.state()
        for stream in [*streams[1:], again]:
            await stream.close()

    _serving(scenario)


def test_connections_are_capped_and_a_freed_one_can_be_used_again() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        idle = [
            await asyncio.open_connection("127.0.0.1", server.port) for _ in range(MAX_CONNECTIONS)
        ]
        await asyncio.sleep(0.1)  # let the server register them all
        status, _, _ = await fetch(server.port, "/")
        assert status == 503
        for _, writer in idle:
            writer.close()
        await asyncio.sleep(0.2)
        status, _, _ = await fetch(server.port, "/")
        assert status == 200

    _serving(scenario)


def test_an_idle_stream_gets_a_ping_so_a_dead_tab_is_noticed() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        stream = await Stream.open(server.port)
        await stream.state()
        assert await stream.block() == ": ping"
        await stream.close()

    _serving(scenario, ping_interval=0.05)


def test_stopping_the_server_ends_the_streams_and_detaches_the_display() -> None:
    async def run() -> None:
        server, _, host, _ = make_server()
        await server.start()
        stream = await Stream.open(server.port)
        await stream.state()
        await server.stop()
        with pytest.raises(EOFError):
            await stream.block()
        assert host.detaches == 1

    asyncio.run(run())


def test_a_frame_pushed_with_nobody_watching_is_kept_for_the_next_tab() -> None:
    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        server._display.push(RED, None)
        server._display.push(BLUE, None)
        stream = await Stream.open(server.port)
        state = await stream.state()
        assert state["seq"] == 2
        _, _, body = await fetch(server.port, "/frame.png")
        assert _png(body).tobytes() == BLUE.tobytes()
        await stream.close()

    _serving(scenario)


# --- the quota for screen readers -----------------------------------------------------------


def test_the_page_and_the_state_carry_the_quota_sentence() -> None:
    console = FakeConsole()
    console.quota_value = Quota(25, 87)

    async def scenario(server: VirtualDisplayServer, console: FakeConsole, host: FakeHost) -> None:
        _, _, body = await fetch(server.port, "/")
        sentence = "Session window: 25% used. Weekly quota: 87% used."
        assert f'<p class="quota-text" aria-live="polite">{sentence}</p>' in body.decode()
        stream = await Stream.open(server.port)
        assert (await stream.state())["quota"] == sentence
        console.quota_value = Quota(None, None)
        server._display.push(BLUE, None)
        later = await stream.state()
        assert later["quota"] == "Session window: no data. Weekly quota: no data."
        await stream.close()

    _serving(scenario, console=console, host=FakeHost(frame=RED))
