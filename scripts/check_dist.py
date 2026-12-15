#!/usr/bin/env python3
"""Check the built wheel and sdist against `pyproject.toml`. Standard library only.

Run after `uv build` (the `build` target does). It reads `dist/` and `pyproject.toml` and nothing
else, picks the artifacts for the version `pyproject.toml` declares (an older build left in
`dist/` is ignored), and prints one line per broken rule. Exit status 1 if any rule is broken.
"""

import configparser
import fnmatch
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path
from typing import Any

WHEEL_REQUIRED = (
    "agent_desk/assets/fonts/JetBrainsMono-Regular.ttf",
    "agent_desk/assets/fonts/JetBrainsMono-Bold.ttf",
    "agent_desk/assets/fonts/OFL.txt",
    "agent_desk/displays/virtual/page.js",
    "agent_desk/messages/en.json",
    "agent_desk/messages/es.json",
    "agent_desk/messages/pt-BR.json",
    "agent_desk/py.typed",
)
WHEEL_LICENSES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
SDIST_REQUIRED = ("LICENSE", "THIRD_PARTY_NOTICES.md")
# Names that must never travel in an sdist: local secrets, assistant instructions, logs, config.
SDIST_FORBIDDEN_NAMES = (".env", ".claude", "CLAUDE*.md", "*.jsonl", "config.local.toml")


def _metadata_value(metadata: str, key: str) -> str | None:
    match = re.search(rf"^{re.escape(key)}: (.*)$", metadata, re.MULTILINE)
    return match.group(1).strip() if match else None


def _entry_points_from_pyproject(project: dict[str, Any]) -> dict[str, dict[str, str]]:
    expected: dict[str, dict[str, str]] = {}
    if project.get("scripts"):
        expected["console_scripts"] = dict(project["scripts"])
    for group, table in project.get("entry-points", {}).items():
        expected[group] = dict(table)
    return expected


def _entry_points_from_text(text: str) -> dict[str, dict[str, str]]:
    parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]  # keep the case of names
    parser.read_string(text)
    return {section: dict(parser[section]) for section in parser.sections()}


def _check_wheel(wheel: Path, project: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    version = str(project["version"])
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        for required in WHEEL_REQUIRED:
            if required not in names:
                problems.append(f"wheel: missing {required}")
        dist_info = f"agent_desk-{version}.dist-info"
        for name in WHEEL_LICENSES:
            if f"{dist_info}/licenses/{name}" not in names:
                problems.append(f"wheel: missing {dist_info}/licenses/{name}")
        try:
            metadata = archive.read(f"{dist_info}/METADATA").decode()
        except KeyError:
            problems.append(f"wheel: missing {dist_info}/METADATA")
            metadata = ""
        try:
            entry_text = archive.read(f"{dist_info}/entry_points.txt").decode()
        except KeyError:
            problems.append(f"wheel: missing {dist_info}/entry_points.txt")
            entry_text = ""
    if metadata:
        found_version = _metadata_value(metadata, "Version")
        if found_version != version:
            problems.append(f"wheel: METADATA version is {found_version}, pyproject has {version}")
        expression = _metadata_value(metadata, "License-Expression")
        if expression != project.get("license"):
            problems.append(
                f"wheel: METADATA License-Expression is {expression}, "
                f"pyproject has {project.get('license')}"
            )
    if entry_text:
        expected = _entry_points_from_pyproject(project)
        found = _entry_points_from_text(entry_text)
        for group in sorted(expected.keys() | found.keys()):
            for name in sorted(expected.get(group, {}).keys() | found.get(group, {}).keys()):
                want = expected.get(group, {}).get(name)
                have = found.get(group, {}).get(name)
                if want == have:
                    continue
                if have is None:
                    problems.append(f"wheel: entry point {group}:{name} is missing")
                elif want is None:
                    problems.append(f"wheel: entry point {group}:{name} is not in pyproject")
                else:
                    problems.append(f"wheel: entry point {group}:{name} is {have}, not {want}")
    return problems


def _check_sdist(sdist: Path, version: str) -> list[str]:
    problems: list[str] = []
    root = f"agent_desk-{version}"
    with tarfile.open(sdist) as archive:
        names = archive.getnames()
    for required in SDIST_REQUIRED:
        if f"{root}/{required}" not in names:
            problems.append(f"sdist: missing {required}")
    for name in names:
        for part in name.split("/")[1:]:
            if any(fnmatch.fnmatchcase(part, pattern) for pattern in SDIST_FORBIDDEN_NAMES):
                problems.append(f"sdist: contains {name}, which must not be published")
                break
    return problems


def check(dist_dir: Path, pyproject: Path) -> list[str]:
    """Every broken rule for the artifacts of the version `pyproject` declares, one line each."""
    project = tomllib.loads(pyproject.read_text())["project"]
    version = str(project["version"])
    problems: list[str] = []
    wheels = sorted(dist_dir.glob(f"agent_desk-{version}-*.whl"))
    if wheels:
        problems += _check_wheel(wheels[-1], project)
    else:
        problems.append(f"wheel: no wheel for version {version} in {dist_dir}")
    sdist = dist_dir / f"agent_desk-{version}.tar.gz"
    if sdist.is_file():
        problems += _check_sdist(sdist, version)
    else:
        problems.append(f"sdist: no sdist for version {version} in {dist_dir}")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    dist_dir = Path(args[0]) if args else Path("dist")
    pyproject = Path(args[1]) if len(args) > 1 else Path("pyproject.toml")
    problems = check(dist_dir, pyproject)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(f"dist ok: version {tomllib.loads(pyproject.read_text())['project']['version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
