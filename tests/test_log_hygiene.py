"""Every logging call in the package keeps payload text out of the log.

A traceback prints the exception message, and an f-string or a variable message bakes whatever
the caller passed into the record. The rules: no `.exception(`, the message is a string
constant, and no argument is an f-string. Values go in `%s` arguments that are not f-strings.
"""

import ast
from pathlib import Path

import pytest

import agent_desk

LOGGER_NAMES = {"_log", "log", "logger", "_logger", "logging"}
LEVELS = {"debug", "info", "warning", "warn", "error", "critical", "exception", "fatal"}


def problems_in(source: str, name: str = "<snippet>") -> list[str]:
    """The logging calls in `source` that break a rule, one line each."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in LOGGER_NAMES
        ):
            continue
        method = node.func.attr
        if method != "log" and method not in LEVELS:
            continue
        where = f"{name}:{node.lineno} {node.func.value.id}.{method}"
        if method == "exception":
            found.append(f"{where}: uses .exception(), which prints the exception message")
        message_at = 1 if method == "log" else 0
        message = node.args[message_at] if len(node.args) > message_at else None
        if message is None or not (
            isinstance(message, ast.Constant) and isinstance(message.value, str)
        ):
            found.append(f"{where}: the message is not a string constant")
        everything = [*node.args, *(kw.value for kw in node.keywords)]
        if any(isinstance(sub, ast.JoinedStr) for arg in everything for sub in ast.walk(arg)):
            found.append(f"{where}: an argument contains an f-string")
    return found


@pytest.mark.parametrize(
    "snippet",
    [
        '_log.exception("x")',
        '_log.info(f"{x}")',
        "logger.warning(msg)",
        '_log.error("x %s", f"{y}")',
        '_log.warning("a" + b)',
        '_log.warning("a %s" % b)',
        '_log.log(logging.INFO, f"{x}")',
        "_log.info()",
    ],
)
def test_the_scanner_flags_a_bad_call(snippet: str) -> None:
    assert problems_in(snippet)


@pytest.mark.parametrize(
    "snippet",
    [
        '_log.info("x %s", name)',
        '_log.error("failed (%s)", type(err).__name__)',
        '_log.log(logging.INFO, "x %s", name)',
        'print(f"{x}")',
        'other.exception("not a logger")',
        "_log.setLevel(10)",
    ],
)
def test_the_scanner_passes_a_good_call(snippet: str) -> None:
    assert problems_in(snippet) == []


def test_the_package_logging_calls_follow_the_rules() -> None:
    root = Path(agent_desk.__file__).parent
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        found += problems_in(path.read_text(), path.relative_to(root).as_posix())
    assert found == []
