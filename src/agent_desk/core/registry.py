"""Plugin registry: loads installed entry points, skipping the ones that break."""

import logging
from collections.abc import Iterable
from importlib.metadata import EntryPoint, entry_points

GROUPS = (
    "agent_desk.agents",
    "agent_desk.inputs",
    "agent_desk.displays",
    "agent_desk.views",
    "agent_desk.sources",
)

_log = logging.getLogger("agent_desk.registry")


def load_group(group: str, eps: Iterable[EntryPoint] | None = None) -> dict[str, object]:
    """Load every entry point of `group` by name.

    A plugin that fails to import is logged and skipped, never raised: one broken plugin
    must not take the process down. On a duplicate name the first one wins.
    """
    found = entry_points(group=group) if eps is None else eps
    loaded: dict[str, object] = {}
    for ep in found:
        if ep.name in loaded:
            _log.warning("duplicate plugin %r in group %s ignored", ep.name, group)
            continue
        try:
            loaded[ep.name] = ep.load()
        except Exception:
            _log.exception("plugin %r in group %s failed to load; skipped", ep.name, group)
    return loaded


def load_all() -> dict[str, dict[str, object]]:
    return {group: load_group(group) for group in GROUPS}
