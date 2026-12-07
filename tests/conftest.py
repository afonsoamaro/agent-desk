"""Suite-wide fixtures.

The suite pins `AGENT_DESK_LOCALE=en`, so its results don't depend on the machine's locale. A test
that wants another language sets the variable itself; tests of the lookup remove it.
"""

import pytest


@pytest.fixture(autouse=True)
def _english(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DESK_LOCALE", "en")
