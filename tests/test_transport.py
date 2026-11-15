import contextlib
import os
import socket
import stat
import threading
from pathlib import Path

import pytest

from agent_desk import paths
from agent_desk.daemon import transport
from agent_desk.daemon.transport import (
    AlreadyRunningError,
    RuntimeDirError,
    UnixTransport,
    bind_unix_socket,
    check_runtime_dir,
    peer_uid,
    permission_wait,
    prepare_runtime_dir,
)
from tests.daemon_helpers import short_dir

UID = os.getuid()


def test_runtime_dir_is_0700_and_socket_is_0600_and_both_are_ours() -> None:
    with short_dir() as base:
        runtime = base / "agent-desk"
        prepare_runtime_dir(runtime, UID)
        sock = bind_unix_socket(runtime / "d.sock", UID)
        try:
            dir_stat = os.lstat(runtime)
            sock_stat = os.lstat(runtime / "d.sock")
            assert stat.S_IMODE(dir_stat.st_mode) == 0o700
            assert stat.S_IMODE(sock_stat.st_mode) == 0o600
            assert stat.S_ISSOCK(sock_stat.st_mode)
            assert dir_stat.st_uid == UID and sock_stat.st_uid == UID
        finally:
            sock.close()


def test_a_loose_directory_we_own_is_repaired() -> None:
    with short_dir() as base:
        runtime = base / "agent-desk"
        runtime.mkdir(mode=0o755)
        runtime.chmod(0o755)
        prepare_runtime_dir(runtime, UID)
        assert stat.S_IMODE(os.lstat(runtime).st_mode) == 0o700


def test_a_symlink_a_file_and_a_foreign_directory_are_refused() -> None:
    with short_dir() as base:
        real = base / "real"
        real.mkdir(mode=0o700)
        link = base / "link"
        link.symlink_to(real)
        with pytest.raises(RuntimeDirError):
            prepare_runtime_dir(link, UID)
        plain = base / "plain"
        plain.write_text("x")
        with pytest.raises(RuntimeDirError):
            prepare_runtime_dir(plain, UID)
        with pytest.raises(RuntimeDirError):
            prepare_runtime_dir(real, UID + 1)  # pretend we are another user
        assert not check_runtime_dir(real, UID + 1)


def test_missing_parent_is_an_error_not_a_makedirs() -> None:
    with short_dir() as base, pytest.raises(RuntimeDirError):
        prepare_runtime_dir(base / "nope" / "agent-desk", UID)


def test_a_stale_socket_is_replaced() -> None:
    with short_dir() as base:
        path = base / "d.sock"
        first = bind_unix_socket(path, UID)
        first.close()  # leaves the file behind, nothing listening
        assert path.exists()
        second = bind_unix_socket(path, UID)
        second.close()


def test_a_live_daemon_blocks_a_second_one() -> None:
    with short_dir() as base:
        path = base / "d.sock"
        live = bind_unix_socket(path, UID)
        try:
            with pytest.raises(AlreadyRunningError):
                bind_unix_socket(path, UID)
        finally:
            live.close()


def test_a_regular_file_at_the_socket_path_is_never_deleted() -> None:
    with short_dir() as base:
        path = base / "d.sock"
        path.write_text("precious")
        with pytest.raises(RuntimeDirError):
            bind_unix_socket(path, UID)
        assert path.read_text() == "precious"


def test_socket_path_stays_under_104_bytes_for_a_very_long_home() -> None:
    env = {"HOME": "/Users/" + "x" * 200}
    assert len(os.fsencode(paths.socket_path(env, uid=UID))) < 104


def test_too_long_a_socket_path_is_refused() -> None:
    with short_dir() as base, pytest.raises(RuntimeDirError):
        bind_unix_socket(base / ("s" * 120), UID)


def test_peer_uid_matches_our_uid_on_a_real_connection() -> None:
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        assert peer_uid(a) == UID
        assert peer_uid(b) == UID
    finally:
        a.close()
        b.close()


def test_peer_uid_over_a_bound_socket_connection() -> None:
    with short_dir() as base:
        path = base / "d.sock"
        server = bind_unix_socket(path, UID)
        server.setblocking(True)
        accepted: list[socket.socket] = []
        thread = threading.Thread(target=lambda: accepted.append(server.accept()[0]))
        thread.start()
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.connect(str(path))
        thread.join(5)
        try:
            assert peer_uid(client) == UID
            assert peer_uid(accepted[0]) == UID
        finally:
            client.close()
            accepted[0].close()
            server.close()


def _serve_once(server: socket.socket, reply: bytes) -> threading.Thread:
    server.setblocking(True)

    def run() -> None:
        conn, _ = server.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(reply)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _prepared_server(base: Path) -> tuple[Path, socket.socket]:
    runtime = base / "agent-desk"
    prepare_runtime_dir(runtime, UID)
    return runtime / "d.sock", bind_unix_socket(runtime / "d.sock", UID)


def test_client_round_trip_on_a_good_socket() -> None:
    with short_dir() as base:
        path, server = _prepared_server(base)
        thread = _serve_once(server, b'{"v":1,"decision":null}\n')
        try:
            reply = UnixTransport(path).ask({"v": 1}, timeout=5)
            assert reply == {"v": 1, "decision": None}
        finally:
            thread.join(5)
            server.close()


def test_client_refuses_a_socket_owned_by_someone_else() -> None:
    with short_dir() as base:
        path, server = _prepared_server(base)
        try:
            assert UnixTransport(path, uid=UID + 1).ask({"v": 1}, timeout=1) is None
        finally:
            server.close()


def test_client_refuses_a_group_writable_runtime_dir() -> None:
    with short_dir() as base:
        path, server = _prepared_server(base)
        path.parent.chmod(0o770)
        try:
            assert UnixTransport(path).ask({"v": 1}, timeout=1) is None
        finally:
            server.close()


def test_client_rejects_a_peer_with_a_different_uid(monkeypatch: pytest.MonkeyPatch) -> None:
    with short_dir() as base:
        path, server = _prepared_server(base)
        server.setblocking(True)

        def accept_and_ignore() -> None:
            # the client may hang up on its own after rejecting the peer
            with contextlib.suppress(OSError):
                server.accept()

        thread = threading.Thread(target=accept_and_ignore, daemon=True)
        thread.start()
        monkeypatch.setattr(transport, "peer_uid", lambda _sock: UID + 1)
        try:
            assert UnixTransport(path).ask({"v": 1}, timeout=1) is None
        finally:
            server.close()


def test_client_with_no_socket_returns_none_fast() -> None:
    with short_dir() as base:
        assert UnixTransport(base / "agent-desk" / "d.sock").ask({"v": 1}, timeout=1) is None
        UnixTransport(base / "agent-desk" / "d.sock").send({"v": 1})  # must not raise


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 590.0), ("", 590.0), ("2.5", 2.5), ("abc", 590.0), ("-1", 590.0), ("0", 590.0)],
)
def test_permission_wait(raw: str | None, expected: float) -> None:
    env = {} if raw is None else {"AGENT_DESK_PERMISSION_WAIT": raw}
    assert permission_wait(env) == expected


def test_is_running_is_true_only_while_a_daemon_listens() -> None:
    with short_dir() as base:
        path = base / "d.sock"
        assert transport.is_running(path) is False  # no socket file
        sock = bind_unix_socket(path, UID)
        try:
            assert transport.is_running(path) is True
        finally:
            sock.close()
        assert path.exists()  # the stale file of a daemon that died
        assert transport.is_running(path) is False


def test_is_running_counts_a_probe_that_cannot_tell_as_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(self: socket.socket, address: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(socket.socket, "connect", broken)
    with short_dir() as base:
        assert transport.is_running(base / "d.sock") is True
