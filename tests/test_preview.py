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


def _file_ep() -> EntryPoint:
    return EntryPoint(name="files", value="tests.plugins.dummy:DummyFileView", group=VIEWS)


def test_a_view_that_writes_files_gets_them_written_with_their_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert main(["preview", "files", "--out", str(out)], eps=[_file_ep()]) == 0
    assert (out / "page.html").read_bytes() == b"<p>ok</p>"
    assert (out / "fonts" / "inner.ttf").read_bytes() == b"font"
    assert (out / "idle.png").exists()
    printed = capsys.readouterr().out
    assert "frames" in printed and "files" in printed


def test_a_name_that_would_leave_the_output_folder_is_skipped(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["preview", "files", "--out", str(out)], eps=[_file_ep()]) == 0
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "evil2.txt").exists()
    assert not (tmp_path / "escaped.png").exists()  # frames follow the same rule
    assert not Path("/tmp/agent-desk-evil-absolute.txt").exists()
    assert sorted(p.name for p in out.iterdir()) == ["fonts", "idle.png", "page.html"]


def test_a_view_without_files_prints_no_file_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["preview", "dummy", "--out", str(tmp_path / "o")], eps=[_view_ep()]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1  # only the frames line
