"""Write the FN-22 Output Check frames: every frame the host composes, at each rotation, with a
reserved corner, composed the way the host and setup compose them.

Usage: uv run python issues/metrics/FN-22/capture.py <output dir>
"""

import sys
from functools import partial
from pathlib import Path

from PIL import Image

from agent_desk.core.displays import Rotation
from agent_desk.core.reserved import Reserved, frame_box
from agent_desk.displays.turing.geometry import frame_size
from agent_desk.setup.model import rotation_label
from agent_desk.theme import get_theme
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import render_frame
from agent_desk.views.quota import MOCK
from agent_desk.views.reserved import mark, place
from agent_desk.views.system.frames import OrientationKey, render_error, render_setup_test
from agent_desk.views.usage.mock import mock_models as usage_models
from agent_desk.views.usage.render import render_usage

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)
BLEMISH = Reserved("bottom-right", 60, 40)
LOC = "pt-BR"


def _setup_test(size: tuple[int, int], label: OrientationKey) -> Image.Image:
    return render_setup_test(size, get_theme("dark"), LOC, label)


def main(out: Path) -> None:
    theme = get_theme("dark")
    background = theme.palette.background
    approval = mock_models(LOC)
    usage = usage_models()
    out.mkdir(parents=True, exist_ok=True)
    for rotation in ROTATIONS:
        size = frame_size(rotation)
        box = frame_box(BLEMISH, rotation, size)
        label = rotation_label(size, rotation)
        frames: dict[str, Image.Image] = {
            "approval": place(
                size,
                box,
                background,
                lambda s: render_frame(approval["long"], s, theme, LOC, MOCK).image,
            ),
            "approval-empty": place(
                size, box, background, lambda s: render_frame(None, s, theme, LOC, MOCK).image
            ),
            "usage": place(
                size,
                box,
                background,
                lambda s: render_usage(usage["week-cost"], s, theme, LOC, MOCK),
            ),
            "error": place(
                size,
                box,
                background,
                lambda s: render_error(s, theme, LOC, "usage", "a1b2c3", MOCK),
            ),
        }
        setup = place(size, box, background, partial(_setup_test, label=label))
        mark(setup, box, theme.palette.warning)
        frames["setup-test"] = setup
        for name, image in frames.items():
            image.save(out / f"{rotation}-{name}.png")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
