"""`scripts/check_dist.py` against small synthetic archives, one case per rule."""

import importlib.util
import io
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
VERSION = "2.3.4"
EXPRESSION = "MIT AND OFL-1.1"

PYPROJECT = f"""\
[project]
name = "agent-desk"
version = "{VERSION}"
license = "{EXPRESSION}"

[project.scripts]
agent-desk = "agent_desk.cli:main"

[project.entry-points."agent_desk.views"]
approval = "agent_desk.views.approval:ApprovalView"
"""

ENTRY_POINTS = """\
[console_scripts]
agent-desk = agent_desk.cli:main

[agent_desk.views]
approval = agent_desk.views.approval:ApprovalView
"""

DIST_INFO = f"agent_desk-{VERSION}.dist-info"
WHEEL_FILES = {
    "agent_desk/assets/fonts/JetBrainsMono-Regular.ttf": "x",
    "agent_desk/assets/fonts/JetBrainsMono-Bold.ttf": "x",
    "agent_desk/assets/fonts/OFL.txt": "x",
    "agent_desk/displays/virtual/page.js": "x",
    "agent_desk/messages/en.json": "{}",
    "agent_desk/messages/es.json": "{}",
    "agent_desk/messages/pt-BR.json": "{}",
    "agent_desk/py.typed": "",
    f"{DIST_INFO}/licenses/LICENSE": "x",
    f"{DIST_INFO}/licenses/THIRD_PARTY_NOTICES.md": "x",
    f"{DIST_INFO}/METADATA": f"Metadata-Version: 2.4\nName: agent-desk\nVersion: {VERSION}\n"
    f"License-Expression: {EXPRESSION}\n",
    f"{DIST_INFO}/entry_points.txt": ENTRY_POINTS,
}
SDIST_FILES = {
    f"agent_desk-{VERSION}/LICENSE": "x",
    f"agent_desk-{VERSION}/THIRD_PARTY_NOTICES.md": "x",
    f"agent_desk-{VERSION}/pyproject.toml": PYPROJECT,
    f"agent_desk-{VERSION}/src/agent_desk/__init__.py": "",
}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_dist", ROOT / "scripts" / "check_dist.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_dist = _load()


def _write_wheel(dist: Path, files: dict[str, str], version: str = VERSION) -> None:
    with zipfile.ZipFile(dist / f"agent_desk-{version}-py3-none-any.whl", "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)


def _write_sdist(dist: Path, files: dict[str, str], version: str = VERSION) -> None:
    with tarfile.open(dist / f"agent_desk-{version}.tar.gz", "w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def _build(
    tmp_path: Path,
    wheel: Callable[[dict[str, str]], dict[str, str]] = lambda files: files,
    sdist: Callable[[dict[str, str]], dict[str, str]] = lambda files: files,
) -> list[str]:
    dist = tmp_path / "dist"
    dist.mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT)
    _write_wheel(dist, wheel(dict(WHEEL_FILES)))
    _write_sdist(dist, sdist(dict(SDIST_FILES)))
    result: list[str] = check_dist.check(dist, pyproject)
    return result


def _without(*names: str) -> Callable[[dict[str, str]], dict[str, str]]:
    return lambda files: {k: v for k, v in files.items() if k not in names}


def _with(**extra: str) -> Callable[[dict[str, str]], dict[str, str]]:
    return lambda files: {**files, **{k.replace("__", "/"): v for k, v in extra.items()}}


def test_a_good_build_has_no_problems(tmp_path: Path) -> None:
    assert _build(tmp_path) == []


@pytest.mark.parametrize(
    "missing",
    [
        "agent_desk/assets/fonts/JetBrainsMono-Regular.ttf",
        "agent_desk/assets/fonts/JetBrainsMono-Bold.ttf",
        "agent_desk/assets/fonts/OFL.txt",
        "agent_desk/displays/virtual/page.js",
        "agent_desk/messages/en.json",
        "agent_desk/messages/es.json",
        "agent_desk/messages/pt-BR.json",
        "agent_desk/py.typed",
        f"{DIST_INFO}/licenses/LICENSE",
        f"{DIST_INFO}/licenses/THIRD_PARTY_NOTICES.md",
    ],
)
def test_a_missing_wheel_file_is_named(tmp_path: Path, missing: str) -> None:
    assert _build(tmp_path, wheel=_without(missing)) == [f"wheel: missing {missing}"]


def test_a_wrong_license_expression_is_named(tmp_path: Path) -> None:
    metadata = f"Name: agent-desk\nVersion: {VERSION}\nLicense-Expression: MIT\n"
    problems = _build(tmp_path, wheel=_with(**{f"{DIST_INFO}__METADATA": metadata}))
    assert problems == ["wheel: METADATA License-Expression is MIT, pyproject has MIT AND OFL-1.1"]


def test_a_metadata_version_that_differs_from_pyproject_is_named(tmp_path: Path) -> None:
    metadata = f"Name: agent-desk\nVersion: 0.0.1\nLicense-Expression: {EXPRESSION}\n"
    problems = _build(tmp_path, wheel=_with(**{f"{DIST_INFO}__METADATA": metadata}))
    assert problems == [f"wheel: METADATA version is 0.0.1, pyproject has {VERSION}"]


def test_an_entry_point_missing_from_the_wheel_is_named(tmp_path: Path) -> None:
    text = "[console_scripts]\nagent-desk = agent_desk.cli:main\n"
    problems = _build(tmp_path, wheel=_with(**{f"{DIST_INFO}__entry_points.txt": text}))
    assert problems == ["wheel: entry point agent_desk.views:approval is missing"]


def test_an_extra_entry_point_in_the_wheel_is_named(tmp_path: Path) -> None:
    text = ENTRY_POINTS + "\n[agent_desk.inputs]\nrogue = pkg:thing\n"
    problems = _build(tmp_path, wheel=_with(**{f"{DIST_INFO}__entry_points.txt": text}))
    assert problems == ["wheel: entry point agent_desk.inputs:rogue is not in pyproject"]


def test_an_entry_point_with_another_target_is_named(tmp_path: Path) -> None:
    text = ENTRY_POINTS.replace("cli:main", "cli:other")
    problems = _build(tmp_path, wheel=_with(**{f"{DIST_INFO}__entry_points.txt": text}))
    assert problems == [
        "wheel: entry point console_scripts:agent-desk is agent_desk.cli:other, "
        "not agent_desk.cli:main"
    ]


@pytest.mark.parametrize("name", ["LICENSE", "THIRD_PARTY_NOTICES.md"])
def test_a_missing_sdist_file_is_named(tmp_path: Path, name: str) -> None:
    problems = _build(tmp_path, sdist=_without(f"agent_desk-{VERSION}/{name}"))
    assert problems == [f"sdist: missing {name}"]


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".claude/settings.local.json",
        "CLAUDE.md",
        "CLAUDE.local.md",
        "notes/session.jsonl",
        "config.local.toml",
    ],
)
def test_a_private_file_in_the_sdist_is_named(tmp_path: Path, path: str) -> None:
    full = f"agent_desk-{VERSION}/{path}"
    problems = _build(tmp_path, sdist=_with(**{full.replace("/", "__"): "secret"}))
    assert problems == [f"sdist: contains {full}, which must not be published"]


def test_an_older_build_in_dist_is_not_checked_as_the_current_one(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT)
    _write_wheel(dist, {}, version="0.0.1")
    _write_sdist(dist, {}, version="0.0.1")
    assert check_dist.check(dist, pyproject) == [
        f"wheel: no wheel for version {VERSION} in {dist}",
        f"sdist: no sdist for version {VERSION} in {dist}",
    ]


def test_main_exits_one_and_names_the_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT)
    _write_wheel(dist, _without("agent_desk/py.typed")(dict(WHEEL_FILES)))
    _write_sdist(dist, dict(SDIST_FILES))
    assert check_dist.main([str(dist), str(pyproject)]) == 1
    assert "wheel: missing agent_desk/py.typed" in capsys.readouterr().err


def test_main_exits_zero_on_a_good_build(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT)
    _write_wheel(dist, dict(WHEEL_FILES))
    _write_sdist(dist, dict(SDIST_FILES))
    assert check_dist.main([str(dist), str(pyproject)]) == 0
