"""Write the FN-24 Output Check frames: every frame the host and setup compose, drawn around a
reserved corner as a notch, with the owner's area at each rotation and the measured blemish at
rotation 0.

Usage: uv run python issues/metrics/FN-24/capture.py <output dir>
"""

import sys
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
from agent_desk.views.reserved import mark
from agent_desk.views.system.frames import render_error, render_setup_test
from agent_desk.views.usage.mock import mock_models as usage_models
from agent_desk.views.usage.render import render_usage

LOC = "pt-BR"
# (file prefix, area, rotations)
NOTCHES: tuple[tuple[str, Reserved, tuple[Rotation, ...]], ...] = (
    ("owner-50x100", Reserved("bottom-right", 50, 100), (0, 90, 180, 270)),
    ("measured-90x100", Reserved("bottom-right", 90, 100), (0,)),
)


def main(out: Path) -> None:
    theme = get_theme("dark")
    approval = mock_models(LOC)
    usage = usage_models()
    out.mkdir(parents=True, exist_ok=True)
    for prefix, reserved, rotations in NOTCHES:
        for rotation in rotations:
            size = frame_size(rotation)
            box = frame_box(reserved, rotation, size)
            frames: dict[str, Image.Image] = {
                "approval": render_frame(approval["long"], size, theme, LOC, MOCK, notch=box).image,
                "approval-short": render_frame(
                    approval["short"], size, theme, LOC, MOCK, notch=box
                ).image,
                "approval-empty": render_frame(None, size, theme, LOC, MOCK, notch=box).image,
                "usage": render_usage(usage["week-cost"], size, theme, LOC, MOCK, notch=box),
                "error": render_error(size, theme, LOC, "usage", "a1b2c3", MOCK, notch=box),
            }
            setup = render_setup_test(size, theme, LOC, rotation_label(size, rotation), notch=box)
            mark(setup, box, theme.palette.warning)
            frames["setup-test"] = setup
            for name, image in frames.items():
                image.save(out / f"{prefix}-{rotation}-{name}.png")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
