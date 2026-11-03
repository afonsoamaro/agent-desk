"""The usage view: what the agent sessions consumed today and this week, per project."""

from PIL.Image import Image

from agent_desk.theme import Mode, get_theme
from agent_desk.views.orientation import SIZES
from agent_desk.views.usage.mock import mock_models
from agent_desk.views.usage.render import render_usage


class UsageView:
    def __init__(self, mode: Mode = "dark", loc: str | None = None) -> None:
        self._mode = mode
        self._loc = loc

    def mock_frames(self) -> dict[str, Image]:
        """Every mock frame in both orientations, named `<frame>-<orientation>`."""
        theme = get_theme(self._mode)
        frames: dict[str, Image] = {}
        for name, model in mock_models().items():
            for orientation, size in SIZES.items():
                frames[f"{name}-{orientation}"] = render_usage(model, size, theme, self._loc)
        return frames
