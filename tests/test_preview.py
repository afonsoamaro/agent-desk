from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from PIL import Image

from agent_desk.cli import main

VIEWS = "agent_desk.views"


def _view_ep() -> EntryPoint:
    return EntryPoint(name="dummy", value="tests.plugins.dummy:DummyView", group=VIEWS)


def test_preview_writes_one_png_per_frame(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "frames"
    assert main(["preview", "dummy", "--out", str(out)], eps=[_view_ep()]) == 0
    with Image.open(out / "idle.png") as img:
        assert img.size == (8, 8)
    assert "1" in capsys.readouterr().out


def test_unknown_view_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["preview", "ghost", "--out", str(tmp_path)], eps=[_view_ep()]) == 1
    assert "ghost" in capsys.readouterr().err
