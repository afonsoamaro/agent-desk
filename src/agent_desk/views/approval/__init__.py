"""The approval view: shows the oldest pending permission request and its bindings."""

from PIL.Image import Image

from agent_desk.theme import Mode, get_theme
from agent_desk.views.approval.mock import mock_models, quota_frames
from agent_desk.views.approval.model import SIZES, Orientation
from agent_desk.views.approval.render import render
from agent_desk.views.quota import MOCK


class ApprovalView:
    def __init__(self, mode: Mode = "dark", loc: str | None = None) -> None:
        self._mode = mode
        self._loc = loc

    def mock_frames(self) -> dict[str, Image]:
        """Every mock frame in both orientations, named `<frame>-<orientation>`. Each carries the
        mock quota indicator; the `quota-*` frames show its other states."""
        theme = get_theme(self._mode)
        frames: dict[str, Image] = {}
        for name, model in mock_models(self._loc).items():
            for orientation in SIZES:
                key: Orientation = orientation
                frames[f"{name}-{orientation}"] = render(model, key, theme, self._loc, MOCK)
        for name, (model, quota) in quota_frames(self._loc).items():
            for orientation in SIZES:
                key = orientation
                frames[f"{name}-{orientation}"] = render(model, key, theme, self._loc, quota)
        return frames
