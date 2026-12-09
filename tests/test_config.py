import os
import pickle
from pathlib import Path

import pytest

from agent_desk import paths
from agent_desk.config import (
    MAX_FILE,
    Config,
    ConfigError,
    UsageConfig,
    dump,
    parse,
    read,
    unknown_views,
    write,
)
from agent_desk.core.devices import Identity
from agent_desk.core.reserved import Reserved
from agent_desk.core.usage import Rates

UID = os.getuid()

FULL = """\
locale = "pt-BR"

[devices.pad]
id = "1189:8890"
location = 17825792

[devices.display]
id = "1a86:5722"
serial = "USB35INCHIPSV2"

[display]
rotation = 90

[bindings]
knob_press = "key3"
key3 = "knob_press"

[views]
enabled = ["approval", "usage"]

[plugins.example]
url = "http://localhost"
retries = 3
ratio = 0.5
on = true
tags = ["a", "b"]
"""


def _error(text: str) -> ConfigError:
    with pytest.raises(ConfigError) as caught:
        parse(text)
    return caught.value


def _file(tmp_path: Path, text: str | bytes, mode: int = 0o600) -> Path:
    path = tmp_path / "config.toml"
    if isinstance(text, str):
        text = text.encode("utf-8")
    path.write_bytes(text)
    path.chmod(mode)
    return path


# --- parsing ------------------------------------------------------------------------------


def test_an_empty_file_is_the_defaults() -> None:
    config = parse("")
    assert config == Config()
    assert config.binding_map() == {
        "key1": "key1",
        "key2": "key2",
        "key3": "key3",
        "knob_press": "knob_press",
        "knob_cw": "knob_cw",
        "knob_ccw": "knob_ccw",
    }


def test_a_minimal_file_selects_the_pad() -> None:
    config = parse('[devices.pad]\nid = "1189:8890"\n')
    assert config.devices == {"pad": Identity(0x1189, 0x8890)}


def test_every_section_is_read() -> None:
    config = parse(FULL)
    assert config.locale == "pt-BR"
    assert config.devices == {
        "pad": Identity(0x1189, 0x8890, location=17825792),
        "display": Identity(0x1A86, 0x5722, serial="USB35INCHIPSV2"),
    }
    assert config.rotation == 90
    assert config.binding_map()["knob_press"] == "key3"
    assert config.binding_map()["key3"] == "knob_press"
    assert config.views_enabled == ("approval", "usage")
    assert config.plugins == {
        "example": {
            "url": "http://localhost",
            "retries": 3,
            "ratio": 0.5,
            "on": True,
            "tags": ["a", "b"],
        }
    }


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('colour = "red"', "colour"),
        ('[devices.keyboard]\nid = "1189:8890"', "devices.keyboard"),
        ('[devices.pad]\nid = "1189:8890"\nport = "/dev/x"', "devices.pad.port"),
        ("[display]\nrotate = 90", "display.rotate"),
        (
            '[display.reserved]\ncorner = "top-left"\nwidth = 9\nheight = 9\ncolour = 1',
            "display.reserved.colour",
        ),
        ("[views]\nenable = []", "views.enable"),
        ("[sources]\ndecide = []\nallow = []", "sources.allow"),
    ],
)
def test_an_unknown_key_is_an_error_naming_it(text: str, key: str) -> None:
    error = _error(text)
    assert (error.code, error.key) == ("unknown_key", key)
    assert f"'{key}'" in error.message(Path("/c.toml"), "en")


@pytest.mark.parametrize(
    ("text", "code", "key"),
    [
        ("devices = 1", "type", "devices"),
        ("[devices]\npad = 1", "type", "devices.pad"),
        ("[devices.pad]\nid = 4489", "type", "devices.pad.id"),
        ("[devices.pad]\nserial = 'x'", "missing_key", "devices.pad.id"),
        ('[devices.pad]\nid = "1189:889"', "id", "devices.pad.id"),
        ('[devices.pad]\nid = "1189:8890\\n"', "id", "devices.pad.id"),
        ('[devices.pad]\nid = "1189:889A"', "id", "devices.pad.id"),
        ('[devices.pad]\nid = "1189:8890"\nserial = ""', "serial", "devices.pad.serial"),
        ('[devices.pad]\nid = "1189:8890"\nserial = 7', "serial", "devices.pad.serial"),
        ('[devices.pad]\nid = "1189:8890"\nlocation = -1', "location", "devices.pad.location"),
        (
            '[devices.pad]\nid = "1189:8890"\nlocation = 4294967296',
            "location",
            "devices.pad.location",
        ),
        ('[devices.pad]\nid = "1189:8890"\nlocation = true', "location", "devices.pad.location"),
        ('[devices.pad]\nid = "1189:8890"\nlocation = "1"', "location", "devices.pad.location"),
        ('locale = "fr"', "locale", "locale"),
        ("locale = 1", "locale", "locale"),
        ("[display]\nrotation = 45", "rotation", "display.rotation"),
        ("[display]\nrotation = true", "rotation", "display.rotation"),
        ('[display]\nrotation = "90"', "rotation", "display.rotation"),
        ("[display]\nrotation = 90.0", "rotation", "display.rotation"),
        (
            '[display.reserved]\ncorner = "middle"\nwidth = 60\nheight = 40',
            "reserved_corner",
            "display.reserved.corner",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = 0\nheight = 40',
            "reserved_size",
            "display.reserved.width",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = 481\nheight = 40',
            "reserved_size",
            "display.reserved.width",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = "60"\nheight = 40',
            "reserved_size",
            "display.reserved.width",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = 60\nheight = 0',
            "reserved_size",
            "display.reserved.height",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = 60\nheight = 321',
            "reserved_size",
            "display.reserved.height",
        ),
        (
            '[display.reserved]\ncorner = "bottom-right"\nwidth = 60\nheight = true',
            "reserved_size",
            "display.reserved.height",
        ),
        (
            '[display.reserved]\ncorner = "top-left"\nwidth = 200\nheight = 100',
            "reserved_room",
            "display.reserved",
        ),
        (
            '[display.reserved]\ncorner = "top-left"\nwidth = 250\nheight = 40',
            "reserved_room",
            "display.reserved",
        ),
        (
            '[display.reserved]\ncorner = "top-left"\nwidth = 60',
            "missing_key",
            "display.reserved.height",
        ),
        ("[display]\nreserved = 1", "type", "display.reserved"),
        ('[bindings]\nkey4 = "key1"', "input", "bindings.key4"),
        ('[bindings]\nkey1 = "approve"', "input", "bindings.key1"),
        ("[bindings]\nkey1 = 1", "input", "bindings.key1"),
        ("bindings = 1", "type", "bindings"),
        ('[views]\nenabled = "approval"', "type", "views.enabled"),
        ("[views]\nenabled = [1]", "type", "views.enabled"),
        ("plugins = 1", "type", "plugins"),
        ("[plugins]\nx = 1", "type", "plugins.x"),
        ("[plugins.x]\nwhen = 1979-05-27", "plugin_value", "plugins.x.when"),
        ("[plugins.x.nested]\na = 1", "plugin_value", "plugins.x.nested"),
        ("[plugins.x]\nl = [[1]]", "plugin_value", "plugins.x.l"),
        ("[plugins.x]\nl = [{a = 1}]", "plugin_value", "plugins.x.l"),
    ],
)
def test_a_wrong_value_is_an_error_naming_the_key(text: str, code: str, key: str) -> None:
    error = _error(text)
    assert (error.code, error.key) == (code, key)


def test_a_wrong_type_names_what_was_expected() -> None:
    error = _error("devices = 1")
    assert error.message(Path("/c.toml"), "en") == "/c.toml: 'devices' must be a table."
    assert error.message(Path("/c.toml"), "pt-BR") == "/c.toml: 'devices' precisa ser uma tabela."


def test_a_syntax_error_carries_its_line() -> None:
    error = _error('locale = "en"\n\n[devices.pad\nid = 1\n')
    assert (error.code, error.line) == ("syntax", 3)
    assert "line 3" in error.message(Path("/c.toml"), "en")


def test_a_comment_and_a_trailing_newline_are_fine() -> None:
    assert parse('# mine\nlocale = "es" # here\n').locale == "es"


@pytest.mark.parametrize(
    "bindings",
    [
        'key1 = "key2"',  # key2 still acts as itself: two controls would mean key2
        'knob_cw = "key1"',
        'key1 = "key3"\nkey2 = "key3"',
    ],
)
def test_two_controls_never_act_as_the_same_input(bindings: str) -> None:
    error = _error(f"[bindings]\n{bindings}\n")
    assert error.code == "duplicate_binding"
    text = error.message(Path("/c.toml"), "en")
    assert "both act as" in text


def test_the_duplicate_binding_error_names_both_controls_and_the_target() -> None:
    error = _error('[bindings]\nkey1 = "key3"\nkey2 = "key3"\n')
    assert error.key == "bindings.key1"
    assert error.params == {"other": "bindings.key2", "target": "key3"}
    text = error.message(Path("/c.toml"), "en")
    assert "'bindings.key1' and 'bindings.key2' would both act as 'key3'" in text


def test_a_permutation_is_accepted_and_mapping_to_itself_is_a_no_op() -> None:
    config = parse('[bindings]\nkey1 = "key2"\nkey2 = "key3"\nkey3 = "key1"\nknob_cw = "knob_cw"\n')
    acting = config.binding_map()
    assert (acting["key1"], acting["key2"], acting["key3"]) == ("key2", "key3", "key1")
    assert sorted(acting.values()) == sorted(acting)


def test_the_plugin_tables_are_capped_at_64_kib() -> None:
    small = "[plugins.x]\nv = '" + "a" * 60_000 + "'\n"
    assert parse(small).plugins["x"]["v"] == "a" * 60_000
    error = _error("[plugins.x]\nv = '" + "a" * 70_000 + "'\n")
    assert (error.code, error.key) == ("plugins_too_large", "plugins")


def test_an_unknown_view_is_a_warning_not_an_error() -> None:
    config = parse('[views]\nenabled = ["approval", "gone"]\n')
    assert unknown_views(config, frozenset({"approval", "usage"})) == ["gone"]
    assert unknown_views(Config(), frozenset()) == []


def test_hostile_text_in_a_key_is_shown_escaped() -> None:
    error = _error('"\\u202e\\u0007evil" = 1\n')
    text = error.message(Path("/c.toml"), "en")
    assert "‮" not in text and "\x07" not in text
    assert "\\u202e" in text


def test_an_error_survives_pickle_with_its_fields() -> None:
    error = _error('[bindings]\nkey1 = "key3"\nkey2 = "key3"\n')
    # The bytes come from the line above, not from outside: this checks `__reduce__` only.
    copy = pickle.loads(pickle.dumps(error))
    assert (copy.code, copy.key, copy.params) == (error.code, error.key, error.params)


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
@pytest.mark.parametrize(
    "error",
    [
        ConfigError("syntax", line=4),
        ConfigError("duplicate_binding", key="bindings.key1", other="key2", target="key3"),
        ConfigError("type", key="views.enabled", expected="names"),
        ConfigError("writable"),
        ConfigError("owner"),
        ConfigError("link"),
        ConfigError("reserved_corner", key="display.reserved.corner"),
        ConfigError("reserved_size", key="display.reserved.width", limit="480"),
        ConfigError("reserved_room", key="display.reserved"),
    ],
)
def test_every_error_reads_in_every_locale(error: ConfigError, loc: str) -> None:
    text = error.message(Path("/home/me/c.toml"), loc)
    assert "/home/me/c.toml" in text and "{" not in text and "config.error" not in text


# --- writing ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "config",
    [
        Config(),
        parse(FULL),
        Config(devices={"pad": Identity(0x1189, 0x8890)}),
        Config(views_enabled=()),
        Config(reserved=Reserved("bottom-right", 60, 40)),
        Config(rotation=180, reserved=Reserved("top-left", 30, 20)),
    ],
)
def test_a_round_trip_gives_the_same_config(config: Config) -> None:
    assert parse(dump(config).decode("utf-8")) == config


def test_a_reserved_area_is_read_in_the_panels_terms() -> None:
    config = parse(
        "[display]\nrotation = 180\n"
        '[display.reserved]\ncorner = "bottom-right"\nwidth = 60\nheight = 40'
    )
    assert (config.rotation, config.reserved) == (180, Reserved("bottom-right", 60, 40))
    assert parse("").reserved is None


def test_the_dump_carries_only_what_differs_from_the_defaults() -> None:
    assert dump(Config()) == b""
    text = dump(Config(devices={"pad": Identity(0x1189, 0x8890)})).decode()
    assert text == '[devices.pad]\nid = "1189:8890"\n'


def test_write_puts_a_private_file_in_place(tmp_path: Path) -> None:
    path = tmp_path / "new" / "config.toml"
    config = Config(devices={"pad": Identity(0x1189, 0x8890)})
    write(path, config)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert read(path, UID) == config
    assert sorted(p.name for p in path.parent.iterdir()) == ["config.toml"]


def test_a_failed_write_leaves_no_temp_file_and_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _file(tmp_path, 'locale = "es"\n')

    def boom(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write(path, Config(locale="en"))
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]
    assert read(path, UID).locale == "es"


# --- reading the file ---------------------------------------------------------------------


def test_no_file_is_the_defaults(tmp_path: Path) -> None:
    assert read(tmp_path / "missing.toml", UID) == Config()


def test_a_valid_file_is_read(tmp_path: Path) -> None:
    assert read(_file(tmp_path, FULL), UID) == parse(FULL)


def test_a_file_of_another_user_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        read(_file(tmp_path, FULL), UID + 1)
    assert caught.value.code == "owner"


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o666])
def test_a_file_others_can_write_is_refused(tmp_path: Path, mode: int) -> None:
    with pytest.raises(ConfigError) as caught:
        read(_file(tmp_path, FULL, mode), UID)
    assert caught.value.code == "writable"


def test_a_file_others_can_only_read_is_fine(tmp_path: Path) -> None:
    assert read(_file(tmp_path, FULL, 0o644), UID).locale == "pt-BR"


def test_a_symlink_is_refused_even_to_a_good_file(tmp_path: Path) -> None:
    target = _file(tmp_path, FULL)
    link = tmp_path / "link.toml"
    link.symlink_to(target)
    with pytest.raises(ConfigError) as caught:
        read(link, UID)
    assert caught.value.code == "link"


def test_a_directory_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "config.toml"
    folder.mkdir()
    with pytest.raises(ConfigError) as caught:
        read(folder, UID)
    assert caught.value.code == "not_regular"


def test_a_fifo_is_refused_without_blocking(tmp_path: Path) -> None:
    fifo = tmp_path / "config.toml"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(ConfigError) as caught:
        read(fifo, UID)
    assert caught.value.code == "not_regular"


def test_a_file_over_1_mib_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        read(_file(tmp_path, "# " + "a" * MAX_FILE + "\n"), UID)
    assert caught.value.code == "too_large"


def test_a_file_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        read(_file(tmp_path, b'locale = "\xff"\n'), UID)
    assert caught.value.code == "encoding"


def test_agent_desk_config_selects_the_file(tmp_path: Path) -> None:
    path = _file(tmp_path, 'locale = "es"\n')
    chosen = paths.config_file({"AGENT_DESK_CONFIG": str(path), "HOME": "/nowhere"})
    assert chosen == path and read(chosen, UID).locale == "es"
    default = paths.config_file({"HOME": "/home/me"})
    assert default == Path("/home/me/.config/agent-desk/config.toml")


# --- [usage] (FN-13) ----------------------------------------------------------------------

USAGE = """
[usage]
provider = "transcripts"
refresh_seconds = 120
week_start = "sunday"
transcripts_dir = "/srv/claude/projects"

[usage.prices."claude-example-1"]
input = 3.0
output = 15
cache_read = 0.3
cache_write = 3.75
"""


def test_the_usage_section_is_read_and_written_back() -> None:
    config = parse(USAGE)
    usage = config.usage
    assert (usage.provider, usage.refresh_seconds, usage.week_start) == (
        "transcripts",
        120,
        "sunday",
    )
    assert usage.transcripts_dir == "/srv/claude/projects"
    assert usage.prices == {"claude-example-1": Rates(3.0, 15.0, 0.3, 3.75)}
    assert parse(dump(config).decode()) == config


def test_without_a_usage_section_the_defaults_apply_and_nothing_is_written() -> None:
    usage = parse("").usage
    assert usage == UsageConfig()
    assert (usage.provider, usage.refresh_seconds, usage.week_start, usage.prices) == (
        "transcripts",
        60,
        "monday",
        {},
    )
    assert b"usage" not in dump(parse(""))


@pytest.mark.parametrize(
    ("text", "code", "key"),
    [
        ('[usage]\nprovider = "Bad Name"', "provider", "usage.provider"),
        ("[usage]\nprovider = 3", "provider", "usage.provider"),
        ("[usage]\nrefresh_seconds = 59", "refresh", "usage.refresh_seconds"),
        ("[usage]\nrefresh_seconds = 3601", "refresh", "usage.refresh_seconds"),
        ("[usage]\nrefresh_seconds = 60.5", "refresh", "usage.refresh_seconds"),
        ("[usage]\nrefresh_seconds = true", "refresh", "usage.refresh_seconds"),
        ('[usage]\nweek_start = "friday"', "week_start", "usage.week_start"),
        ('[usage]\ntranscripts_dir = "relative/dir"', "transcripts_dir", "usage.transcripts_dir"),
        ('[usage]\ntranscripts_dir = ""', "transcripts_dir", "usage.transcripts_dir"),
        ("[usage]\nfrequency = 1", "unknown_key", "usage.frequency"),
        ('[usage.prices."Claude-X"]\ninput = 1', "model_key", "usage.prices.Claude-X"),
        (
            '[usage.prices."m-1"]\ninput = 1\noutput = 1\ncache_read = 1',
            "missing_key",
            "usage.prices.m-1.cache_write",
        ),
        (
            '[usage.prices."m-1"]\ninput = -1\noutput = 1\ncache_read = 1\ncache_write = 1',
            "rate",
            "usage.prices.m-1.input",
        ),
        (
            '[usage.prices."m-1"]\ninput = 1\noutput = 10001\ncache_read = 1\ncache_write = 1',
            "rate",
            "usage.prices.m-1.output",
        ),
        (
            '[usage.prices."m-1"]\ninput = 1\noutput = 1\ncache_read = true\ncache_write = 1',
            "rate",
            "usage.prices.m-1.cache_read",
        ),
        (
            '[usage.prices."m-1"]\ninput = 1\noutput = 1\ncache_read = 1\ncache_write = nan',
            "rate",
            "usage.prices.m-1.cache_write",
        ),
        (
            '[usage.prices."m-1"]\ninput = 1\noutput = 1\ncache_read = 1\ncache_write = 1\nx = 1',
            "unknown_key",
            "usage.prices.m-1.x",
        ),
    ],
)
def test_a_bad_usage_value_names_its_key(text: str, code: str, key: str) -> None:
    error = _error(text)
    assert (error.code, error.key) == (code, key)


def test_the_quota_section_is_read_and_written_back() -> None:
    config = parse('[quota]\nprovider = "my-quota"\nstale_seconds = 600\n')
    assert (config.quota.provider, config.quota.stale_seconds) == ("my-quota", 600)
    assert parse(dump(config).decode()) == config


def test_without_a_quota_section_the_defaults_apply_and_nothing_is_written() -> None:
    config = parse("")
    assert (config.quota.provider, config.quota.stale_seconds) == ("statusline", 900)
    assert b"quota" not in dump(config)


@pytest.mark.parametrize(
    ("text", "code", "key"),
    [
        ('[quota]\nprovider = "Bad Name"', "quota_provider", "quota.provider"),
        ("[quota]\nprovider = 3", "quota_provider", "quota.provider"),
        ("[quota]\nstale_seconds = 59", "stale", "quota.stale_seconds"),
        ("[quota]\nstale_seconds = 86401", "stale", "quota.stale_seconds"),
        ("[quota]\nstale_seconds = 90.5", "stale", "quota.stale_seconds"),
        ("[quota]\nstale_seconds = true", "stale", "quota.stale_seconds"),
        ("[quota]\nrefresh = 1", "unknown_key", "quota.refresh"),
        ("quota = 1", "type", "quota"),
    ],
)
def test_a_bad_quota_value_names_its_key(text: str, code: str, key: str) -> None:
    error = _error(text)
    assert (error.code, error.key) == (code, key)


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
@pytest.mark.parametrize(
    "code",
    [
        "provider",
        "refresh",
        "week_start",
        "transcripts_dir",
        "model_key",
        "rate",
        "quota_provider",
        "stale",
    ],
)
def test_every_new_error_has_a_message(code: str, loc: str) -> None:
    text = ConfigError(code, key="usage.x").message(Path("/c.toml"), loc)
    assert "usage.x" in text and "config.error" not in text


# --- [sources] --------------------------------------------------------------------------------


def test_the_sources_section_is_read_and_written_back() -> None:
    config = parse('[sources]\ndecide = ["phone", "chat-bot"]\nobserve = ["watch_1"]\n')
    assert (config.sources.decide, config.sources.observe) == (("phone", "chat-bot"), ("watch_1",))
    assert parse(dump(config).decode()).sources == config.sources


def test_without_a_sources_section_nothing_is_enabled_or_written() -> None:
    config = parse("")
    assert (config.sources.decide, config.sources.observe) == ((), ())
    assert b"sources" not in dump(config)


def test_eight_sources_are_allowed() -> None:
    names = ", ".join(f'"s{n}"' for n in range(8))
    assert len(parse(f"[sources]\ndecide = [{names}]\n").sources.decide) == 8


@pytest.mark.parametrize(
    ("text", "code", "key"),
    [
        ('[sources]\ndecide = ["Phone"]', "source_name", "sources.decide"),
        ('[sources]\nobserve = ["a b"]', "source_name", "sources.observe"),
        ('[sources]\ndecide = ["x" ]\nobserve = ["-x"]', "source_name", "sources.observe"),
        (f'[sources]\ndecide = ["{"a" * 33}"]', "source_name", "sources.decide"),
        ('[sources]\ndecide = ["phone\\n"]', "source_name", "sources.decide"),
        ('[sources]\ndecide = ["phone", "phone"]', "source_twice", "sources.decide"),
        ('[sources]\ndecide = ["phone"]\nobserve = ["phone"]', "source_twice", "sources.observe"),
        ('[sources]\ndecide = "phone"', "type", "sources.decide"),
        ("[sources]\ndecide = [1]", "type", "sources.decide"),
        ("sources = 1", "type", "sources"),
        ("[sources]\nallow = []", "unknown_key", "sources.allow"),
        (
            "[sources]\ndecide = [" + ", ".join(f'"s{n}"' for n in range(9)) + "]",
            "too_many_sources",
            "sources",
        ),
    ],
)
def test_a_bad_sources_value_names_its_key(text: str, code: str, key: str) -> None:
    error = _error(text)
    assert (error.code, error.key) == (code, key)
