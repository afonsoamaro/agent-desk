import pytest

from agent_desk.providers.transcripts.naming import MAX_NAME, display_names, project_of

HOME = "/home/dev"


@pytest.mark.parametrize(
    ("cwd", "key", "name"),
    [
        ("/work/billing-api", "/work/billing-api", "billing-api"),
        ("/work/billing-api/", "/work/billing-api", "billing-api"),
        ("/work/billing-api/src/app", "/work/billing-api/src/app", "app"),
        ("/work/web-store/.claude/worktrees/feature-x", "/work/web-store", "web-store"),
        ("/work/web-store/.claude/worktrees/feature-x/src", "/work/web-store", "web-store"),
        ("/work/web-store/.claude/settings", "/work/web-store/.claude/settings", "settings"),
        ("/home/dev", "/home/dev", "~"),
        ("/home/dev/notes", "/home/dev/notes", "notes"),
        ("/", "/", "/"),
        ("/work/a/../api", "/work/a/../api", "api"),
    ],
)
def test_project_of(cwd: str, key: str, name: str) -> None:
    assert project_of(cwd, HOME) == (key, name)


def test_a_worktree_of_a_repository_at_the_root_belongs_to_the_root() -> None:
    assert project_of("/.claude/worktrees/x", HOME) == ("/", "/")


def test_a_relative_cwd_is_named_by_its_last_component() -> None:
    assert project_of("work/api", HOME) == ("work/api", "api")


def test_without_a_home_the_home_rule_is_off() -> None:
    assert project_of("/home/dev", "") == ("/home/dev", "dev")


def test_a_long_name_is_capped() -> None:
    _, name = project_of("/work/" + "x" * 10_000, HOME)
    assert len(name) == MAX_NAME


def test_shared_names_become_parent_slash_name() -> None:
    names = display_names(
        [("/work/a/api", "api"), ("/work/b/api", "api"), ("/work/billing-api", "billing-api")]
    )
    assert names == {
        "/work/a/api": "a/api",
        "/work/b/api": "b/api",
        "/work/billing-api": "billing-api",
    }


def test_a_key_listed_twice_is_one_project() -> None:
    assert display_names([("/work/a/api", "api"), ("/work/a/api", "api")]) == {"/work/a/api": "api"}


def test_shared_names_are_capped_too() -> None:
    long = "y" * 300
    names = display_names([(f"/{long}/api", "api"), ("/b/api", "api")])
    assert len(names[f"/{long}/api"]) == MAX_NAME
