import re
import tomllib
from pathlib import Path

import agent_desk


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", agent_desk.__version__)


def test_the_package_version_equals_the_project_version() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text())["project"]
    assert agent_desk.__version__ == project["version"]
