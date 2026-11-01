"""Stand-ins for installed plugins, addressed by `module:attribute` entry points."""

from PIL import Image


class DummyPlugin:
    pass


class DummyView:
    """A view with one 8x8 mock frame, for the `preview` command."""

    def mock_frames(self) -> dict[str, Image.Image]:
        return {"idle": Image.new("RGB", (8, 8), "black")}


class DummyFileView:
    """A view that also writes files, some of them trying to leave the output folder."""

    def mock_frames(self) -> dict[str, Image.Image]:
        return {"idle": Image.new("RGB", (8, 8), "black"), "../escaped": Image.new("RGB", (8, 8))}

    def mock_files(self) -> dict[str, bytes]:
        return {
            "page.html": b"<p>ok</p>",
            "fonts/inner.ttf": b"font",
            "../evil.txt": b"no",
            "a/../../evil2.txt": b"no",
            "/tmp/agent-desk-evil-absolute.txt": b"no",
        }
