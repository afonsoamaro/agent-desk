"""The system frames. Not an entry point: they are the engine's, not a view the user navigates."""

from PIL.Image import Image

from agent_desk.theme import Mode
from agent_desk.views.system.mock import mock_frames


class SystemFrames:
    def __init__(self, mode: Mode = "dark", loc: str | None = None) -> None:
        self._mode = mode
        self._loc = loc

    def mock_frames(self) -> dict[str, Image]:
        """Every mock frame, named `<frame>-<orientation>` (and `-flipped` for the setup test)."""
        return mock_frames(self._mode, self._loc)
