"""Mock pages for `agent-desk preview virtual-display`: four states of the page, its stylesheet,
the frame images and the bundled font, written to a folder you can open in a browser."""

from pathlib import Path

from PIL.Image import Image

from agent_desk.displays.virtual.page import (
    FONT_FILES,
    FrameRef,
    PageState,
    render_css,
    render_page,
)
from agent_desk.theme import font_path
from agent_desk.views.approval import ApprovalView
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.orientation import SIZES

LANDSCAPE = "frame-landscape"
PORTRAIT = "frame-portrait"


class VirtualDisplayPreview:
    def __init__(self, loc: str | None = None) -> None:
        self._loc = loc

    def mock_frames(self) -> dict[str, Image]:
        """The PP-01 long-command frame in both orientations. The frame is always dark: it stands
        for the physical screen, whatever scheme the page follows."""
        frames = ApprovalView(mode="dark", loc=self._loc).mock_frames()
        return {LANDSCAPE: frames["long-landscape"], PORTRAIT: frames["long-portrait"]}

    def mock_files(self) -> dict[str, bytes]:
        loc = self._loc
        bindings = approval_bindings(has_request=True, confirming=False, loc=loc)
        landscape = FrameRef(f"{LANDSCAPE}.png", *SIZES["landscape"])
        portrait = FrameRef(f"{PORTRAIT}.png", *SIZES["portrait"])
        connected, read_only = PageState("connected", False), PageState("connected", True)
        pages = {
            "index.html": (connected, landscape),
            "portrait.html": (connected, portrait),
            "read-only.html": (read_only, landscape),
            "disconnected.html": (PageState("disconnected", False), landscape),
        }
        files = {
            name: render_page(bindings, state, frame=frame, loc=loc).encode("utf-8")
            for name, (state, frame) in pages.items()
        }
        files["page.css"] = render_css().encode("utf-8")
        for weight, name in FONT_FILES.items():
            source = font_path("regular" if weight == 400 else "bold")
            files[f"fonts/{name}"] = Path(source).read_bytes()
        return files
