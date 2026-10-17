"""The contract a view fulfils for `agent-desk preview`."""

from typing import Protocol

from PIL.Image import Image


class View(Protocol):
    def mock_frames(self) -> dict[str, Image]:
        """Return named mock frames (name -> image) for design review."""
        ...
