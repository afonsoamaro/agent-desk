"""Plugin registry: loads installed entry points, skipping the ones that break."""

import logging
from collections.abc import Callable, Iterable
from importlib.metadata import EntryPoint, entry_points

GROUPS = (
    "agent_desk.agents",
    "agent_desk.inputs",
    "agent_desk.displays",
    "agent_desk.views",
    "agent_desk.sources",
    "agent_desk.providers",
)

CONSENT_GROUPS = frozenset({"agent_desk.sources", "agent_desk.providers"})
"""Groups whose plugins run only when the config names them: `load_all` never touches them."""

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
        except Exception as err:
            _log.error(
                "plugin %r in group %s failed to load; skipped (%s)",
                ep.name,
                group,
                type(err).__name__,
            )
    return loaded


def load_enabled(
    group: str,
    names: Iterable[str],
    eps: Iterable[EntryPoint] | None = None,
    on_problem: Callable[[str, str], None] | None = None,
) -> dict[str, object]:
    """Load only the entry points of `group` that `names` asks for, by name.

    An installed plugin the user did not enable is never imported, so its code never runs. A
    name with no entry point is logged and skipped. A name that two entry points provide loads
    neither: with first-wins, any package installed later could shadow a plugin the user trusts.
    A plugin that fails to import is logged and skipped, as in `load_group`. `on_problem` is told
    each skipped name with `not_installed`, `ambiguous` or `failed`.
    """

    def problem(name: str, code: str) -> None:
        if on_problem is not None:
            on_problem(name, code)

    wanted = list(dict.fromkeys(names))
    found = entry_points(group=group) if eps is None else eps
    by_name: dict[str, list[EntryPoint]] = {}
    for ep in found:
        if ep.name in wanted:
            by_name.setdefault(ep.name, []).append(ep)
    loaded: dict[str, object] = {}
    for name in wanted:
        candidates = by_name.get(name, [])
        if not candidates:
            _log.warning("enabled plugin in group %s not installed; skipped", group)
            problem(name, "not_installed")
            continue
        if len({(ep.value, getattr(ep.dist, "name", None)) for ep in candidates}) > 1:
            _log.warning("enabled plugin in group %s provided twice; neither loaded", group)
            problem(name, "ambiguous")
            continue
        chosen = candidates[0]
        try:
            loaded[name] = chosen.load()
        except Exception:
            _log.warning("enabled plugin in group %s failed to load; skipped", group)
            problem(name, "failed")
    return loaded


def load_all() -> dict[str, dict[str, object]]:
    """Every group that loads without consent. Sources and providers are loaded by name only."""
    return {group: load_group(group) for group in GROUPS if group not in CONSENT_GROUPS}
