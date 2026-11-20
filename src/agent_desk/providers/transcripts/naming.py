"""Which project a response belongs to, from its `cwd`. Pure: paths are text, never touched.

A `cwd` inside `<root>/.claude/worktrees/<name>` (where Claude Code keeps its own worktrees)
belongs to `<root>`. The home directory is `~` and `/` is `/`; anything else is named by its
last component. Rows group by the full path, so two directories called `api` stay two rows;
`display_names` then tells them apart as `parent/name`. The full paths stay in memory only.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath

MAX_NAME = 256


def _cap(name: str) -> str:
    return name[:MAX_NAME]


def _root_of(path: PurePosixPath) -> PurePosixPath:
    parts = path.parts
    for index in range(len(parts) - 2):
        if parts[index] == ".claude" and parts[index + 1] == "worktrees" and index > 0:
            return PurePosixPath(*parts[:index])
    return path


def project_of(cwd: str, home: str) -> tuple[str, str]:
    """(grouping key, display name) for a `cwd`."""
    path = _root_of(PurePosixPath(cwd))
    key = str(path)
    if home and path == PurePosixPath(home):
        return key, "~"
    if str(path) == "/":
        return key, "/"
    return key, _cap(path.name or str(path))


def display_names(projects: Iterable[tuple[str, str]]) -> Mapping[str, str]:
    """Key to the name to show. Names shared by several keys become `parent/name`."""
    by_name: dict[str, list[str]] = defaultdict(list)
    for key, name in projects:
        if key not in by_name[name]:
            by_name[name].append(key)
    shown: dict[str, str] = {}
    for name, keys in by_name.items():
        for key in keys:
            if len(keys) == 1:
                shown[key] = name
                continue
            parent = PurePosixPath(key).parent.name
            shown[key] = _cap(f"{parent}/{name}") if parent else name
    return shown
