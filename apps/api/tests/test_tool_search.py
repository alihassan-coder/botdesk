"""On-demand tools (ADR 0024): searching a bot's own tools, and which of them go with a model call."""

from botdesk_plugin_sdk import NoArgs, ToolContext, ToolSpec

from src.plugins.registry import RegisteredTool
from src.runtime.tool_search import MAX_TOOLS_PER_CALL, is_on_demand, search, tools_for_call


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
    assert not is_on_demand(40) and is_on_demand(41)
