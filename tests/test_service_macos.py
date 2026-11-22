"""macOS only: launchd's own linter accepts the plist, and the process image is the real
interpreter (the binary System Settings lists under Input Monitoring)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_desk.executable import process_image
from agent_desk.service.launchd import render_plist
from agent_desk.service.spec import build_spec

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="launchd only exists on macOS")

SNAPSHOT = Path(__file__).parent / "fixtures" / "service" / "launch_agent.plist"


def lint(path: Path) -> str:
    done = subprocess.run(["/usr/bin/plutil", "-lint", str(path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def test_plutil_accepts_the_snapshot() -> None:
    assert lint(SNAPSHOT).rstrip().endswith("OK")


def test_plutil_accepts_a_plist_for_this_machine(tmp_path: Path) -> None:
    exe = Path(os.path.realpath(sys.executable))  # any absolute path stands in for the tool
    spec = build_spec({"HOME": str(tmp_path)}, exe.parent / "agent-desk", "en")
    target = tmp_path / "local.agent-desk.daemon.plist"
    target.write_bytes(render_plist(spec))
    assert lint(target).rstrip().endswith("OK")


def test_the_process_image_is_the_real_interpreter() -> None:
    assert process_image() == Path(os.path.realpath(sys.executable))
