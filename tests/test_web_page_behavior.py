import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

HARNESS = Path(__file__).parent / "js" / "page_harness.cjs"
SCRIPT = Path(__file__).parents[1] / "src" / "agent_desk" / "displays" / "virtual" / "page.js"
TOKEN = "abc_DEF-123"
INPUTS = ["key1", "key2", "key3", "knob_ccw", "knob_press", "knob_cw"]

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _run(scenario: str, hash_: str = "") -> dict[str, Any]:
    result = subprocess.run(
        ["node", str(HARNESS), scenario, str(SCRIPT), hash_],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    parsed: dict[str, Any] = json.loads(result.stdout)
    return parsed


def test_the_page_starts_disconnected_and_with_every_button_off() -> None:
    out = _run("initial")
    assert out["eventSourceUrl"] == "events"
    assert out["view"]["state"] == "disconnected" and out["view"]["text"] == "Disconnected"
    assert all(out["view"]["disabled"].values())


def test_without_a_token_the_page_is_read_only_even_when_connected() -> None:
    out = _run("connect")
    assert out["view"]["state"] == "connected" and out["view"]["text"] == "Connected"
    assert all(out["view"]["disabled"].values()) and out["view"]["reasonHidden"] is False
    assert out["replaceCalls"] == []


def test_the_token_is_read_from_the_fragment_and_taken_out_of_the_address_bar() -> None:
    out = _run("connect", f"#token={TOKEN}")
    assert out["replaceCalls"] == [[None, "", "/"]]  # no fragment is left in the URL
    assert not any(out["view"]["disabled"].values()) and out["view"]["reasonHidden"] is True


@pytest.mark.parametrize(
    "fragment",
    ["#token=", "#token=<script>", "#token=a b", "#token=a%20b", "#tok=abc", "#token=abc;def", "#"],
)
def test_a_fragment_that_is_not_a_clean_token_leaves_the_page_read_only(fragment: str) -> None:
    out = _run("connect", fragment)
    assert all(out["view"]["disabled"].values()) and out["view"]["reasonHidden"] is False


def test_a_token_among_other_fragment_parts_is_found() -> None:
    out = _run("connect", f"#a=1&token={TOKEN}&b=2")
    assert not any(out["view"]["disabled"].values())


def test_a_click_posts_the_input_with_the_token_in_a_header_and_never_in_the_url_or_body() -> None:
    out = _run("click", f"#token={TOKEN}")
    (first,) = out["calls"]  # the click on the unused, disabled third key sent nothing
    assert first["url"] == "action" and first["method"] == "POST"
    assert first["headers"] == {"Content-Type": "application/json", "X-Agent-Desk-Token": TOKEN}
    assert json.loads(first["body"]) == {"input": "key1"}
    assert TOKEN not in first["url"] + first["body"]
    assert first["credentials"] == "omit" and first["cache"] == "no-store"


def test_a_refused_action_turns_the_tab_read_only_and_nothing_more_is_sent() -> None:
    out = _run("refused", f"#token={TOKEN}")
    assert all(out["afterRefusal"]["disabled"].values())
    assert out["afterRefusal"]["reasonHidden"] is False
    assert out["calls"] == 1  # the second click sent nothing


def test_while_disconnected_nothing_is_sent_and_a_reconnect_brings_the_controls_back() -> None:
    out = _run("disconnect", f"#token={TOKEN}")
    assert out["afterError"]["state"] == "disconnected" and all(
        out["afterError"]["disabled"].values()
    )
    assert out["callsWhileDown"] == 0
    assert out["afterReconnect"]["state"] == "connected"
    assert not out["afterReconnect"]["disabled"]["key1"]


def test_a_state_event_updates_the_image_the_keys_and_the_knob_only_through_safe_fields() -> None:
    out = _run("state", f"#token={TOKEN}")
    assert out["image"] == {"src": "frame.png?seq=7", "width": 480, "height": 320}
    assert out["figure"] == "screen is-landscape" and out["knob"] == "next"
    one, two, three = out["keys"]
    assert (one["kbd"], one["label"], one["aria"]) == ("1", "ALLOW", "Key 1: ALLOW")
    assert one["className"] == "key tone-muted"  # an unknown tone cannot become a class
    assert two["className"] == "key tone-destructive"
    assert three["className"] == "key" and three["unused"] == "true" and three["label"] == ""
    assert out["view"]["disabled"]["key3"] is True and out["view"]["disabled"]["key1"] is False


def test_a_malformed_event_is_ignored() -> None:
    out = _run("malformed", f"#token={TOKEN}")
    assert out["threw"] is False
    assert out["view"]["state"] == "connected"


def test_the_keyboard_shortcuts_send_the_right_inputs_and_nothing_else() -> None:
    out = _run("keys", f"#token={TOKEN}")
    # key 3 is unused in this state, but the shortcut still goes to the server, which decides
    assert out["sent"] == ["key1", "key2", "key3", "knob_ccw", "knob_cw", "knob_press"]


def test_without_a_token_no_shortcut_sends_anything() -> None:
    out = _run("keys")
    assert out["sent"] == []


def test_a_held_shortcut_sends_one_input() -> None:
    out = _run("repeat", f"#token={TOKEN}")
    assert out["sent"] == ["key1"]  # one press and five repeats


def test_a_held_enter_on_a_focused_button_never_clicks_again() -> None:
    out = _run("repeat", f"#token={TOKEN}")
    held = out["preventedWhileHeld"]
    assert {"key": "Enter", "repeat": True} in held and {"key": " ", "repeat": True} in held
    assert out["preventedOnTap"] == []  # the first Enter still reaches the button, once


def test_a_repeated_key_that_is_not_ours_is_left_alone() -> None:
    out = _run("repeat", f"#token={TOKEN}")
    assert out["preventedOther"] == []


def test_the_quota_sentence_is_rewritten_only_when_it_changes() -> None:
    out = _run("quota")
    assert out["initial"] == "Q0"  # the server's sentence from the first paint
    assert out["seen"] == ["Q0", "Q1", "Q1", "Q2", "Q2"]
    assert out["writes"] == 2  # Q1 and Q2: a repeat is never announced again
