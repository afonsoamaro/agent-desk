"""License hygiene: the MIT source credited, the GPL library never used, three opcodes only."""

import re
from pathlib import Path

from agent_desk.displays.turing.protocol import OPCODES

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
UPSTREAM = "https://github.com/viktorkav/usb-lcd-dashboard"
# The GPL-3.0 reference library's import names: none may appear in the shipped code.
FORBIDDEN = re.compile(r"turing_smart_screen|^\s*(from|import)\s+library\b", re.MULTILINE)


def test_the_protocol_credits_the_mit_source() -> None:
    text = (SRC / "agent_desk/displays/turing/protocol.py").read_text()
    assert UPSTREAM in text
    assert "MIT License" in text
    assert "Copyright (c) 2026 ViktorKav" in text
    assert re.search(r"commit [0-9a-f]{40}", text)


def test_the_readme_credits_the_mit_source() -> None:
    text = (ROOT / "README.md").read_text()
    assert UPSTREAM in text
    assert "MIT License" in text


def test_no_shipped_file_imports_the_gpl_library() -> None:
    hits = [p for p in SRC.rglob("*.py") if FORBIDDEN.search(p.read_text())]
    assert hits == []


def test_the_forbidden_pattern_does_catch_an_import() -> None:
    assert FORBIDDEN.search("from library.lcd.lcd_comm import LcdComm\n")
    assert FORBIDDEN.search("import turing_smart_screen_python\n")


def test_no_dependency_on_the_gpl_library() -> None:
    assert "turing-smart-screen" not in (ROOT / "pyproject.toml").read_text().lower()


def test_only_the_three_opcodes_can_be_sent() -> None:
    assert frozenset({0x45, 0x6E, 0xC5}) == OPCODES
