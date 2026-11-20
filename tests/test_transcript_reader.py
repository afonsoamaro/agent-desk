"""The incremental reader, on copies of the fixtures in `tmp_path`: never on the real directory."""

import os
import re
import shutil
import sys
from pathlib import Path

import pytest

from agent_desk.providers.transcripts.reader import MAX_DEPTH, TranscriptReader
from agent_desk.providers.transcripts.records import UsageRecord
from tests.transcript_helpers import FIXTURES, append, assistant, jsonl, write

WINDOW = 0.0  # everything is in the window unless a test says otherwise


class Sink:
    def __init__(self) -> None:
        self.records: list[tuple[str, UsageRecord]] = []
        self.dropped: list[str] = []

    def record(self, path: str, record: UsageRecord) -> None:
        self.records.append((path, record))

    def drop(self, path: str) -> None:
        self.dropped.append(path)

    @property
    def outputs(self) -> list[int]:
        return [r.output for _, r in self.records]


class CountingOpener:
    def __init__(self) -> None:
        self.opened: list[tuple[str, int]] = []

    def __call__(self, path: str, flags: int) -> int:
        self.opened.append((path, flags))
        return os.open(path, flags)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "projects"
    shutil.copytree(FIXTURES, root)
    return root


def scan(reader: TranscriptReader, root: Path, sink: Sink, window: float = WINDOW) -> object:
    return reader.scan(root, window, sink.record, sink.drop)


# --- incremental ------------------------------------------------------------------------------


def test_a_second_scan_with_nothing_new_opens_no_file(tree: Path) -> None:
    opener = CountingOpener()
    reader, sink = TranscriptReader(opener=opener), Sink()
    first = scan(reader, tree, sink)
    assert len(opener.opened) == 7 and first.bytes_read > 0  # type: ignore[attr-defined]
    opener.opened.clear()
    second = scan(reader, tree, sink)
    assert opener.opened == [] and second.bytes_read == 0  # type: ignore[attr-defined]


def test_every_open_is_read_only_and_does_not_follow_links(tree: Path) -> None:
    opener = CountingOpener()
    scan(TranscriptReader(opener=opener), tree, Sink())
    for _, flags in opener.opened:
        assert flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC) == 0
        assert flags & os.O_NOFOLLOW


def test_appended_lines_are_read_alone_three_times(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    target = tree / "-work-b-api" / "session-e.jsonl"
    for n in range(3):
        before = len(sink.records)
        line = assistant(msg=f"msg_1{n:03}", req=f"req_1{n:03}", output=n + 1)
        added = append(target, line, line)
        stats = scan(reader, tree, sink)
        assert stats.bytes_read == added  # type: ignore[attr-defined]
        assert sink.outputs[before:] == [n + 1, n + 1]


def test_a_final_line_without_newline_is_read_once_when_it_ends(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    assert 500 not in sink.outputs  # msg_0008 has no newline yet
    target = tree / "-work-a-api" / "session-d.jsonl"
    with target.open("ab") as handle:
        handle.write(b"\n")
    scan(reader, tree, sink)
    assert sink.outputs.count(500) == 1
    scan(reader, tree, sink)
    assert sink.outputs.count(500) == 1


def test_a_line_split_across_writes_is_read_whole(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    target = root / "p" / "s.jsonl"
    data = jsonl(assistant(output=77))
    target.parent.mkdir(parents=True)
    reader, sink = TranscriptReader(), Sink()
    for cut in (10, 200, len(data)):
        target.write_bytes(data[:cut])
        os.utime(target, ns=(cut * 10**9, cut * 10**9))
        scan(reader, root, sink)
    assert sink.outputs == [77]


# --- replaced, truncated, gone ------------------------------------------------------------------


def test_truncation_drops_the_file_and_reads_it_again(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    target = tree / "-work-b-api" / "session-e.jsonl"
    short = {"type": "assistant", "sessionId": "s", "cwd": "/w", "message": {"usage": {}}}
    write(target, short)  # shorter than before: truncated and rewritten in place
    before = len(sink.records)
    stats = scan(reader, tree, sink)
    assert str(target) in sink.dropped
    assert stats.files_opened == 1 and len(sink.records) == before  # type: ignore[attr-defined]
    append(target, assistant(msg="msg_2000", req="req_2000", output=3))
    scan(reader, tree, sink)
    assert sink.outputs[-1] == 3


def test_replacement_with_a_new_inode_of_the_same_size_drops_and_rereads(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    target = tree / "-work-b-api" / "session-e.jsonl"
    content = target.read_bytes()
    replacement = target.with_name("tmp")
    replacement.write_bytes(content.replace(b'"output_tokens":22', b'"output_tokens":33'))
    os.replace(replacement, target)
    before = len(sink.records)
    scan(reader, tree, sink)
    assert str(target) in sink.dropped
    assert sink.outputs[before:] == [33]


def test_a_deleted_file_is_dropped(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    target = tree / "-work-b-api" / "session-e.jsonl"
    target.unlink()
    scan(reader, tree, sink)
    assert sink.dropped == [str(target)]
    assert str(target) not in reader.cursors


def test_a_file_older_than_the_window_is_never_opened_and_ages_out(tree: Path) -> None:
    target = tree / "-work-b-api" / "session-e.jsonl"
    opener = CountingOpener()
    reader, sink = TranscriptReader(opener=opener), Sink()
    scan(reader, tree, sink, window=1000.0)
    assert any(p == str(target) for p, _ in opener.opened)
    os.utime(target, (100.0, 100.0))
    opener.opened.clear()
    scan(reader, tree, sink, window=1000.0)
    assert opener.opened == []
    assert sink.dropped == [str(target)]


# --- bounds and the tree --------------------------------------------------------------------


def test_a_line_over_the_cap_is_skipped_counted_and_the_next_line_is_read(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    target = root / "p" / "s.jsonl"
    target.parent.mkdir(parents=True)
    huge = b'{"type":"assistant","usage":"' + b"x" * 5000 + b'"}\n'
    target.write_bytes(huge + jsonl(assistant(output=9)))
    sink = Sink()
    stats = scan(TranscriptReader(max_line=1000), root, sink)
    assert sink.outputs == [9]
    assert stats.skipped == {"too_long": 1}  # type: ignore[attr-defined]


def test_malformed_lines_are_counted_by_reason(tree: Path) -> None:
    stats = scan(TranscriptReader(), tree, Sink())
    assert stats.skipped == {"not_json": 1, "not_object": 1, "naive_time": 1}  # type: ignore[attr-defined]


def test_links_inside_the_root_are_never_followed(tree: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write(outside / "secret.jsonl", assistant(output=4242))
    (tree / "linked-dir").symlink_to(outside, target_is_directory=True)
    link = tree / "-work-b-api" / "linked.jsonl"
    link.symlink_to(outside / "secret.jsonl")
    sink, opener = Sink(), CountingOpener()
    scan(TranscriptReader(opener=opener), tree, sink)
    assert 4242 not in sink.outputs
    # Two layers, each enough: the walk never yields a link, and `O_NOFOLLOW` refuses one.
    assert str(link) not in {path for path, _ in opener.opened}


def test_the_root_itself_may_be_a_link(tree: Path, tmp_path: Path) -> None:
    link = tmp_path / "link-to-projects"
    link.symlink_to(tree, target_is_directory=True)
    sink = Sink()
    scan(TranscriptReader(), link, sink)
    assert 22 in sink.outputs


def test_the_walk_stops_five_levels_down(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    deep_ok = root.joinpath(*[f"d{i}" for i in range(MAX_DEPTH)]) / "ok.jsonl"
    too_deep = root.joinpath(*[f"d{i}" for i in range(MAX_DEPTH + 1)]) / "deep.jsonl"
    write(deep_ok, assistant(msg="m1", output=1))
    write(too_deep, assistant(msg="m2", output=2))
    sink = Sink()
    scan(TranscriptReader(), root, sink)
    assert sink.outputs == [1]


def test_only_jsonl_files_are_read(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    write(root / "p" / "s.jsonl", assistant(msg="m1", output=1))
    write(root / "p" / "s.json", assistant(msg="m2", output=2))
    sink = Sink()
    scan(TranscriptReader(), root, sink)
    assert sink.outputs == [1]


def test_a_scan_never_writes_to_the_tree(tree: Path) -> None:
    def snapshot() -> dict[str, tuple[bytes, int, int]]:
        out = {}
        for path in sorted(tree.rglob("*")):
            if path.is_file():
                info = path.stat()
                out[str(path)] = (path.read_bytes(), info.st_size, info.st_mtime_ns)
        return out

    before = snapshot()
    reader = TranscriptReader()
    scan(reader, tree, Sink())
    scan(reader, tree, Sink())
    assert snapshot() == before


def test_the_module_opens_files_only_read_only() -> None:
    folder = Path(__file__).parent.parent / "src/agent_desk/providers/transcripts"
    for source in folder.glob("*.py"):
        text = source.read_text()
        assert not re.search(r"\bopen\(", text.replace("os.open", "")), source.name
        assert "O_WRONLY" not in text and "O_RDWR" not in text and "O_CREAT" not in text


def test_the_reader_yields_during_a_long_catch_up(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    target = root / "p" / "s.jsonl"
    target.parent.mkdir(parents=True)
    line = jsonl(assistant(output=1))
    target.write_bytes(line * (9 * (1 << 20) // len(line) + 1))
    sleeps: list[float] = []
    TranscriptReader(sleep=sleeps.append).scan(root, 0.0, lambda p, r: None, lambda p: None)
    assert sleeps == [0.005]


# --- an unavailable root ----------------------------------------------------------------------


def test_a_missing_root_is_unavailable_and_a_root_that_appears_is_ready(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    reader, sink = TranscriptReader(), Sink()
    assert scan(reader, root, sink).available is False  # type: ignore[attr-defined]
    shutil.copytree(FIXTURES, root)
    assert scan(reader, root, sink).available is True  # type: ignore[attr-defined]
    assert sink.records


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs a non-root POSIX user"
)
def test_an_unreadable_root_is_unavailable(tree: Path) -> None:
    reader, sink = TranscriptReader(), Sink()
    scan(reader, tree, sink)
    tree.chmod(0)
    try:
        assert scan(reader, tree, sink).available is False  # type: ignore[attr-defined]
        assert len(sink.dropped) == 7  # what it knew is dropped, not shown stale
    finally:
        tree.chmod(0o755)


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs a non-root POSIX user"
)
def test_an_unreadable_file_is_skipped_and_counted(tree: Path) -> None:
    target = tree / "-work-b-api" / "session-e.jsonl"
    target.chmod(0)
    try:
        sink = Sink()
        stats = scan(TranscriptReader(), tree, sink)
        assert stats.unreadable == 1  # type: ignore[attr-defined]
        assert 22 not in sink.outputs and 11 in sink.outputs
    finally:
        target.chmod(0o644)
