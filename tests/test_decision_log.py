import json
import logging
import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_desk.daemon.decision_log import DecisionLog
from tests.daemon_helpers import short_dir


def _at(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def test_a_record_is_one_json_line_with_keys_in_order() -> None:
    with short_dir() as base:
        log = DecisionLog(base / "data", now=lambda: _at(2026, 3, 4, 5, 6, 7))
        log.append({"ts": "t", "agent": "a", "decision": "allow", "latency_ms": 12})
        text = (base / "data" / "decisions-2026-03.jsonl").read_text()
        assert text.endswith("\n") and text.count("\n") == 1
        record = json.loads(text)
        assert list(record) == ["ts", "agent", "decision", "latency_ms"]


def test_directory_is_0700_and_file_is_0600() -> None:
    with short_dir() as base:
        log = DecisionLog(base / "data", now=lambda: _at(2026, 3, 4))
        log.append({"a": 1})
        assert stat.S_IMODE(os.stat(base / "data").st_mode) == 0o700
        assert stat.S_IMODE(os.stat(base / "data" / "decisions-2026-03.jsonl").st_mode) == 0o600


def test_a_looser_directory_we_own_is_repaired() -> None:
    with short_dir() as base:
        (base / "data").mkdir(mode=0o755)
        (base / "data").chmod(0o755)
        DecisionLog(base / "data", now=lambda: _at(2026, 3, 4)).append({"a": 1})
        assert stat.S_IMODE(os.stat(base / "data").st_mode) == 0o700


def test_files_rotate_by_month_with_a_frozen_clock() -> None:
    with short_dir() as base:
        moments = iter([_at(2026, 1, 31, 23, 59, 59), _at(2026, 2, 1, 0, 0, 0), _at(2026, 2, 1, 9)])
        log = DecisionLog(base / "data", now=lambda: next(moments))
        for n in range(3):
            log.append({"n": n})
        names = sorted(p.name for p in (base / "data").iterdir())
        assert names == ["decisions-2026-01.jsonl", "decisions-2026-02.jsonl"]
        assert (base / "data" / "decisions-2026-01.jsonl").read_text().count("\n") == 1
        assert (base / "data" / "decisions-2026-02.jsonl").read_text().count("\n") == 2


def test_month_is_taken_in_utc_whatever_the_clock_zone() -> None:
    from datetime import timedelta, timezone

    with short_dir() as base:
        local = datetime(
            2026, 2, 1, 0, 30, tzinfo=timezone(timedelta(hours=2))
        )  # 22:30 UTC, Jan 31
        DecisionLog(base / "data", now=lambda: local).append({"a": 1})
        assert (base / "data" / "decisions-2026-01.jsonl").exists()


def test_non_ascii_values_stay_valid_json() -> None:
    with short_dir() as base:
        log = DecisionLog(base / "data", now=lambda: _at(2026, 3, 4))
        log.append({"cwd": "/Users/dev/projeto-ação"})
        line = (base / "data" / "decisions-2026-03.jsonl").read_text()
        assert json.loads(line)["cwd"] == "/Users/dev/projeto-ação"
        assert line.isascii()


def test_a_write_failure_does_not_raise_and_warns_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with short_dir() as base:
        blocked = base / "data"
        blocked.write_text("a file where the directory should be")
        log = DecisionLog(blocked, now=lambda: _at(2026, 3, 4))
        with caplog.at_level(logging.WARNING, logger="agent_desk.decision_log"):
            log.append({"a": 1})
            log.append({"a": 2})
        assert [r.getMessage() for r in caplog.records] == ["decision log write failed"]


def test_an_unserializable_record_does_not_raise() -> None:
    with short_dir() as base:
        DecisionLog(base / "data", now=lambda: _at(2026, 3, 4)).append({"a": object()})
        assert not (Path(base) / "data" / "decisions-2026-03.jsonl").exists()


def test_a_read_only_parent_does_not_raise_and_warns_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with short_dir() as base:
        parent = base / "ro"
        parent.mkdir(mode=0o500)
        parent.chmod(0o500)  # nothing can be created inside
        log = DecisionLog(parent / "data", now=lambda: _at(2026, 3, 4))
        try:
            with caplog.at_level(logging.WARNING, logger="agent_desk.decision_log"):
                log.append({"a": 1})
                log.append({"a": 2})
        finally:
            parent.chmod(0o700)
        assert [r.getMessage() for r in caplog.records] == ["decision log write failed"]
        assert not (parent / "data").exists()
