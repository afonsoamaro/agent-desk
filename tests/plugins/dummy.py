"""Stand-ins for installed plugins, addressed by `module:attribute` entry points."""

from PIL import Image


class DummyPlugin:
    pass


class DummyView:
    """A view with one 8x8 mock frame, for the `preview` command."""

    def mock_frames(self) -> dict[str, Image.Image]:
        return {"idle": Image.new("RGB", (8, 8), "black")}
