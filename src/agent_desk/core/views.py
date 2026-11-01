"""The contract a view fulfils for `agent-desk preview`."""

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from PIL.Image import Image


class View(Protocol):
    def mock_frames(self) -> dict[str, Image]:
        """Return named mock frames (name -> image) for design review."""
        ...


@runtime_checkable
class FilePreviewable(Protocol):
    """A previewable that also writes files (a page and its stylesheet, fonts, ...)."""

    def mock_files(self) -> dict[str, bytes]:
        """Return named files (relative path -> content) for design review."""
        ...
