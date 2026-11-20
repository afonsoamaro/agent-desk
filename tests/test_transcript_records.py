import datetime
import hashlib

import pytest

from agent_desk.providers.transcripts.records import Skip, UsageRecord, parse_line
from tests.transcript_helpers import assistant, encode

HOSTILE = [
    "rm‮ -rf /",
    "echo \x1b[31mred\x1b[0m",
    "a\x00b",
    "x" * 10_000,
    "/work/​zero-width",
    "../../etc",
]


def test_a_good_line_gives_the_record_and_keeps_only_a_hash_of_the_ids() -> None:
    record = parse_line(encode(assistant()))
    assert isinstance(record, UsageRecord)
    expected_key = hashlib.blake2b(b"msg_0001\0req_0001", digest_size=16).digest()
    assert record.key == expected_key and len(record.key) == 16
    assert (record.session, record.cwd, record.model) == (
        "session-a",
        "/work/billing-api",
        "claude-example-1",
    )
    assert (record.input, record.output, record.cache_read, record.cache_write) == (
        10,
        100,
        1000,
        50,
    )
    assert record.at == datetime.datetime(2026, 11, 18, 12, tzinfo=datetime.UTC).timestamp()
    assert b"msg_0001" not in repr(record).encode()


def test_the_same_response_on_two_lines_has_the_same_key() -> None:
    a = parse_line(encode(assistant(output=10)))
    b = parse_line(encode(assistant(output=90, uuid="other")))
    assert isinstance(a, UsageRecord) and isinstance(b, UsageRecord)
    assert a.key == b.key


def test_a_different_request_gives_a_different_key() -> None:
    a = parse_line(encode(assistant(req="req_0001")))
    b = parse_line(encode(assistant(req="req_0002")))
    assert isinstance(a, UsageRecord) and isinstance(b, UsageRecord) and a.key != b.key


def test_an_offset_timestamp_is_read_as_its_instant() -> None:
    record = parse_line(encode(assistant(at="2026-11-18T09:00:00-03:00")))
    assert isinstance(record, UsageRecord)
    assert record.at == datetime.datetime(2026, 11, 18, 12, tzinfo=datetime.UTC).timestamp()


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b'{"type":"user","message":{"content":"hello"}}', "other"),
        (b"", "other"),
        (b'{"type":"assistant","usage" ', "not_json"),
        (b'["assistant","usage"]', "not_object"),
        (b'["x", {"type": "assistant", "usage": 1}]', "not_object"),
    ],
)
def test_lines_that_are_not_usage(raw: bytes, reason: str) -> None:
    assert parse_line(raw) == Skip(reason)  # type: ignore[arg-type]


def test_a_line_of_another_type_that_mentions_both_words_is_other() -> None:
    line = {"type": "user", "message": {"content": 'the "assistant" said "usage" is high'}}
    assert parse_line(encode(line)) == Skip("other")


def test_a_synthetic_line_is_other_not_malformed() -> None:
    line = assistant(model="<synthetic>", input_tokens=0, output=0, cache_read=0, cache_write=0)
    assert parse_line(encode(line)) == Skip("other")


def test_a_naive_timestamp_is_refused_not_guessed() -> None:
    assert parse_line(encode(assistant(at="2026-11-18T12:00:00.000"))) == Skip("naive_time")


@pytest.mark.parametrize("stamp", ["yesterday", "2026-13-40T00:00:00Z", ""])
def test_a_bad_timestamp_is_bad_type(stamp: str) -> None:
    expected = Skip("missing_field") if stamp == "" else Skip("bad_type")
    assert parse_line(encode(assistant(at=stamp))) in (expected, Skip("bad_type"))


@pytest.mark.parametrize(
    "field",
    ["input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"],
)
@pytest.mark.parametrize("value", [True, -1, 10**12 + 1, 1.5, "10", None])
def test_every_count_must_be_an_int_from_0_to_10_12(field: str, value: object) -> None:
    line = assistant()
    line["message"]["usage"][field] = value
    assert parse_line(encode(line)) == Skip("bad_type")


def test_the_largest_allowed_count_is_kept() -> None:
    record = parse_line(encode(assistant(output=10**12)))
    assert isinstance(record, UsageRecord) and record.output == 10**12


@pytest.mark.parametrize(
    "drop",
    [
        ("sessionId",),
        ("cwd",),
        ("timestamp",),
        ("requestId",),
        ("message", "id"),
        ("message", "model"),
    ],
)
def test_a_missing_field_is_missing_field(drop: tuple[str, ...]) -> None:
    line = assistant()
    target = line
    for key in drop[:-1]:
        target = target[key]
    del target[drop[-1]]
    assert parse_line(encode(line)) == Skip("missing_field")


@pytest.mark.parametrize("drop", [("message", "usage"), ("message",)])
def test_a_line_without_usage_is_not_a_usage_line(drop: tuple[str, ...]) -> None:
    line = assistant()
    target = line
    for key in drop[:-1]:
        target = target[key]
    del target[drop[-1]]
    assert parse_line(encode(line)) == Skip("other")  # the filter drops it before parsing


def test_an_assistant_line_whose_usage_is_not_an_object_is_missing_field() -> None:
    line = assistant()
    line["message"]["usage"] = 5
    assert parse_line(encode(line)) == Skip("missing_field")


def test_an_empty_session_or_cwd_is_missing() -> None:
    assert parse_line(encode(assistant(session=""))) == Skip("missing_field")
    assert parse_line(encode(assistant(cwd=""))) == Skip("missing_field")


def test_deeply_nested_json_does_not_crash() -> None:
    raw = b'{"type":"assistant","usage":1,"x":' + b"[" * 10_000 + b"]" * 10_000 + b"}"
    assert isinstance(parse_line(raw), Skip)


@pytest.mark.parametrize("cwd", HOSTILE)
def test_hostile_strings_are_kept_as_data(cwd: str) -> None:
    record = parse_line(encode(assistant(cwd=cwd, session=cwd)))
    assert isinstance(record, UsageRecord) and record.cwd == cwd


def test_the_content_is_never_kept() -> None:
    line = assistant()
    line["message"]["content"] = [{"type": "text", "text": "SECRET-TOKEN-123"}]
    record = parse_line(encode(line))
    assert "SECRET" not in repr(record)
