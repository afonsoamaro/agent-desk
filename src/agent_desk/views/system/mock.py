"""Mock data for the system frames. The banner is composed over a real approval frame."""

from PIL import Image

from agent_desk import __version__
from agent_desk.i18n import t
from agent_desk.theme import Mode, get_theme
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import render
from agent_desk.views.orientation import SIZES
from agent_desk.views.quota import MOCK
from agent_desk.views.system.banner import compose_banner
from agent_desk.views.system.frames import (
    OrientationKey,
    render_boot,
    render_error,
    render_setup_key,
    render_setup_test,
)

VERSION = __version__
VIEW_NAME = "usage"
ERROR_ID = "view:usage#a3f9"
FLIPPED: dict[str, OrientationKey] = {
    "landscape": "landscapeFlipped",
    "portrait": "portraitFlipped",
}


def mock_frames(mode: Mode = "dark", loc: str | None = None) -> dict[str, Image.Image]:
    """Twelve frames: four situations in both orientations, and the setup test four times."""
    theme = get_theme(mode)
    short = mock_models(loc)["short"]
    assert short is not None
    frames: dict[str, Image.Image] = {}
    for orientation, size in SIZES.items():
        key: OrientationKey = "landscape" if orientation == "landscape" else "portrait"
        frames[f"boot-{orientation}"] = render_boot(size, theme, loc, VERSION)
        frames[f"setup-key-{orientation}"] = render_setup_key(size, theme, loc)
        frames[f"view-error-{orientation}"] = render_error(
            size, theme, loc, VIEW_NAME, ERROR_ID, MOCK
        )
        frames[f"banner-{orientation}"] = compose_banner(
            render(short, orientation, theme, loc, MOCK),
            t("system.banner.padDisconnected", loc),
            theme,
        )
        frames[f"setup-test-{orientation}"] = render_setup_test(size, theme, loc, key)
        # A display mounted upside down shows the frame turned half a revolution.
        flipped = render_setup_test(size, theme, loc, FLIPPED[orientation])
        frames[f"setup-test-{orientation}-flipped"] = flipped.transpose(Image.Transpose.ROTATE_180)
    return frames
