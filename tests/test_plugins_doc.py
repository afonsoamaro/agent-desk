"""`docs/plugins.md` says what the code does: the field table, the limits and the results."""

import dataclasses
import json
import re
import typing
from pathlib import Path

from agent_desk.core.sources import AnswerResult, SourceLimits, SourceRequest

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "plugins.md").read_text(encoding="utf-8")


def _table(heading: str) -> list[list[str]]:
    """The rows (without the header) of the first table after `heading`."""
    section = DOC.split(heading, 1)[1]
    rows: list[list[str]] = []
    for line in section.splitlines():
        if not line.startswith("|"):
            if rows:
                break
            continue
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    assert len(rows) > 2, heading
    return rows[2:]


def _names(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def _event_properties() -> list[str]:
    schema = json.loads((ROOT / "schema" / "v1" / "event.json").read_text(encoding="utf-8"))
    (branch,) = [b for b in schema["oneOf"] if b["title"] == "permission_requested"]
    return list(branch["properties"])


def test_the_field_table_covers_every_property_of_a_request_event() -> None:
    rows = _table("## What a source sees")
    assert [_names(row[0])[0] for row in rows] == _event_properties()


def test_the_field_table_names_every_source_request_field_and_nothing_else() -> None:
    given = [name for row in _table("## What a source sees") for name in _names(row[1])]
    fields = [f.name for f in dataclasses.fields(SourceRequest)]
    assert sorted(given) == sorted(fields)


def test_the_withheld_fields_are_the_ones_the_plan_withholds() -> None:
    rows = {_names(row[0])[0]: row[1] for row in _table("## What a source sees")}
    assert rows["suggestions"] == "(withheld)"
    for secret in ("session_id", "cwd", "request_key"):
        assert secret not in _names(rows[secret])


def test_the_limits_table_matches_the_defaults() -> None:
    documented = {_names(row[0])[0]: row[1] for row in _table("## Limits")}
    defaults = {f.name: getattr(SourceLimits(), f.name) for f in dataclasses.fields(SourceLimits)}
    assert set(documented) == set(defaults)
    for name, value in defaults.items():
        assert documented[name] == str(value), name


def test_the_results_table_lists_every_answer_result() -> None:
    documented = [_names(row[0])[0] for row in _table("## Answer results")]
    assert documented == list(typing.get_args(AnswerResult))


def test_the_decision_record_the_doc_points_to_exists() -> None:
    for name in re.findall(r"docs/decisions/[\w.-]+\.md", DOC):
        assert (ROOT / name).is_file(), name
