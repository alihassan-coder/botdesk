"""On-demand tools (ADR 0024): searching a bot's own tools, and which of them go with a model call."""

from botdesk_plugin_sdk import NoArgs, ToolContext, ToolSpec

from src.plugins.registry import RegisteredTool
from src.runtime.tool_search import (
    MAX_TOOLS_PER_CALL,
    app_tokens_limit,
    best_that_fit,
    is_on_demand,
    search,
    tool_tokens,
    tools_for_call,
)


async def _noop(_args: NoArgs, _ctx: ToolContext) -> dict[str, str]:
    return {}


def _tool(plugin_id: str, name: str, title: str, description: str) -> RegisteredTool:
    spec = ToolSpec(name=name, title=title, description=description, args_model=NoArgs, risk="read", handler=_noop)
    return RegisteredTool(plugin_id, spec)


GITHUB_PR = _tool("mcp-github", "create_pull_request", "Create pull request", "Open a pull request from a branch.")
GITHUB_ISSUES = _tool("mcp-github", "list_issues", "List issues", "List the issues of a repository.")
NOTION_PAGE = _tool("mcp-notion", "create_page", "Create page", "Make a new page under a parent page.")
JIRA_ISSUE = _tool("mcp-jira", "create_issue", "Create issue", "File a new issue in a Jira project.")
TOOLS = [GITHUB_ISSUES, NOTION_PAGE, JIRA_ISSUE, GITHUB_PR]
NAMES = {"mcp-github": "GitHub", "mcp-notion": "Notion", "mcp-jira": "Jira"}


def _found(query: str, limit: int = 5) -> list[str]:
    return [tool.name for tool in search(TOOLS, query, plugin_names=NAMES, limit=limit)]


def test_a_plain_request_finds_the_tool_that_does_it() -> None:
    assert _found("open a pull request for the fix")[0] == "mcp-github.create_pull_request"


def test_the_plugins_name_counts() -> None:
    assert _found("add a page in notion")[0] == "mcp-notion.create_page"
    assert _found("new jira ticket issue")[0] == "mcp-jira.create_issue"


def test_singular_and_plural_both_match() -> None:
    assert "mcp-github.list_issues" in _found("show me the issue list")
    assert "mcp-github.list_issues" in _found("list issues")


def test_nothing_relevant_finds_nothing_and_the_limit_holds() -> None:
    assert _found("the weather in Lahore") == []
    assert _found("the and a of") == []
    assert len(_found("create issue page pull request", limit=2)) == 2


# Which tools go with a model call

TEAM = _tool("team", "handoff", "Hand off", "Hand a task to a teammate.")
FILES = [_tool("files", name, name, f"{name} a file") for name in ("read", "save", "list", "delete")]
BIG = [_tool("mcp-notion", f"tool_{i:02}", f"Tool {i}", f"Does thing {i}.") for i in range(60)]
CORE_PLUGINS = frozenset({"team", "files"})


def _names(tools: list[RegisteredTool]) -> list[str]:
    return [tool.name for tool in tools]


def test_a_bot_with_few_tools_gets_them_all_as_before() -> None:
    few = [TEAM, *FILES, *BIG[:30]]
    chosen = tools_for_call(few, core_plugins=CORE_PLUGINS, most_used=[], found=[])
    assert chosen.tools == few
    assert not chosen.on_demand and chosen.not_offered == []


def test_a_bot_with_many_gets_core_most_used_and_found_in_a_steady_order() -> None:
    every = [TEAM, *FILES, *BIG]
    chosen = tools_for_call(
        every,
        core_plugins=CORE_PLUGINS,
        most_used=["mcp-notion.tool_07"],
        found=["mcp-notion.tool_42", "mcp-notion.tool_03"],
    )
    assert chosen.on_demand
    # Core plugins' tools and the most used first (in the tools' own order), then found ones as found.
    assert _names(chosen.tools) == [
        "team.handoff",
        "files.read",
        "files.save",
        "files.list",
        "files.delete",
        "mcp-notion.tool_07",
        "mcp-notion.tool_42",
        "mcp-notion.tool_03",
    ]
    assert len(chosen.not_offered) == 57 and "mcp-notion.tool_42" not in _names(chosen.not_offered)


def test_a_call_never_gets_more_than_the_cap_and_the_newest_found_tools_always_fit() -> None:
    # After many searches, the oldest found tools make room: what a search just found is always offered.
    every = [TEAM, *FILES, *BIG, *[_tool("mcp-jira", f"t{i}", "T", "t") for i in range(80)]]
    found = ["gone.tool", "mcp-notion.tool_01", "mcp-notion.tool_01", *[f"mcp-jira.t{i}" for i in range(80)]]
    chosen = tools_for_call(every, core_plugins=CORE_PLUGINS, most_used=[], found=found)
    names = _names(chosen.tools)
    assert len(names) == MAX_TOOLS_PER_CALL - 1  # with find_tools, MAX_TOOLS_PER_CALL in all
    assert names[:5] == ["team.handoff", "files.read", "files.save", "files.list", "files.delete"]
    assert names[-1] == "mcp-jira.t79" and "mcp-notion.tool_01" not in names  # newest in, oldest out
    assert len(set(names)) == len(names)


def test_one_rule_says_when_a_bot_gets_its_tools_on_demand() -> None:
    limit = app_tokens_limit(200_000)
    assert not is_on_demand(50, 3_000, limit) and is_on_demand(51, 3_000, limit)  # many
    assert not is_on_demand(12, limit, limit) and is_on_demand(12, limit + 1, limit)  # few, but big
    assert not is_on_demand(60, 0, limit)  # only core tools: there's nothing to look up


def test_a_small_model_gets_less_and_a_huge_one_isnt_filled_with_tools() -> None:
    assert app_tokens_limit(32_000) == 3_200
    assert app_tokens_limit(200_000) == app_tokens_limit(1_000_000) == 20_000  # paid for at every step
    assert app_tokens_limit(None) == 12_800  # nobody says: as for 128,000


# 12 tools of about 1,000 tokens each: fewer than 50, and more than a small model should carry.
HEAVY = [_tool("mcp-erp", f"heavy_{i:02}", f"Heavy {i}", "x" * 3_900) for i in range(12)]


def test_a_few_big_tools_are_looked_up_too() -> None:
    every = [TEAM, *FILES, *HEAVY]
    each = tool_tokens(HEAVY[0])
    assert 950 < each < 1_050
    assert not tools_for_call(every, core_plugins=CORE_PLUGINS, most_used=[], found=[], limit=20_000).on_demand

    chosen = tools_for_call(
        every,
        core_plugins=CORE_PLUGINS,
        most_used=[f"mcp-erp.heavy_{i:02}" for i in (7, 3, 5)],  # the most used first
        found=[f"mcp-erp.heavy_{i:02}" for i in (0, 1, 2)],
        limit=4 * each,
    )
    assert chosen.on_demand
    # Half of the room is for the most used (two of them), and of those found the oldest made room.
    assert _names(chosen.tools)[5:] == [f"mcp-erp.heavy_{i:02}" for i in (3, 7, 1, 2)]
    assert sum(map(tool_tokens, chosen.tools[5:])) <= 4 * each


def test_what_a_search_adds_fits_and_is_never_nothing() -> None:
    each = tool_tokens(HEAVY[0])
    assert best_that_fit(HEAVY[:5], 6 * each) == HEAVY[:3]  # half, so the next search leaves them there
    assert best_that_fit(HEAVY[:5], 100) == HEAVY[:1]  # too big, and still the best match
    chosen = tools_for_call(
        [*FILES, *HEAVY], core_plugins=CORE_PLUGINS, most_used=[], found=["mcp-erp.heavy_04"], limit=100
    )
    assert _names(chosen.tools)[4:] == ["mcp-erp.heavy_04"]
