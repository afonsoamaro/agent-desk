"""Run the daemon at login: the platform-neutral interface and the one implementation (launchd).

systemd and a Windows service can be added behind the same `ServiceManager` later; until then
`manager_for` answers None off macOS and the CLI says the feature is macOS-only.
"""

from typing import Protocol

from agent_desk.service.manager import Context, LaunchAgentManager


class ServiceManager(Protocol):
    """Each action prints its own localized lines and returns the exit code."""

    def install(self, dry_run: bool = False) -> int: ...

    def uninstall(self) -> int: ...

    def status(self) -> int: ...

    def restart(self) -> int: ...


def manager_for(platform: str, ctx: Context) -> ServiceManager | None:
    return LaunchAgentManager(ctx) if platform == "darwin" else None


__all__ = ["Context", "LaunchAgentManager", "ServiceManager", "manager_for"]
