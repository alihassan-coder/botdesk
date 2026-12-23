"""Which tools the model is offered each step: all of them, or the core ones plus those found for
the task when the bot has many, or big ones (on-demand tools, ADR 0024 and 0049)."""

from src.plugins.core import CORE_PLUGIN_IDS
from src.runtime import tool_search, toolset
from src.runtime.graph.state import RunState
from src.runtime.prompt import (
    PluginTools,
)
from src.services.mcp_server_service import is_mcp_plugin


def _offered(state: RunState, tools: toolset.Toolset, found: list[str]) -> tool_search.OfferedTools:
    """The tools a model call of this run gets (ADR 0024): all of a small set; else core, most used and found."""
    return tool_search.tools_for_call(
        tools.tools(),
        core_plugins=CORE_PLUGIN_IDS,
        most_used=state.get("most_used_tools", []),
        found=found,
        limit=app_tokens(state),
    )


def app_tokens(state: RunState) -> int:
    """How many tokens the apps' tools may take in this run's calls (ADR 0049)."""
    return state.get("app_tokens_limit", tool_search.DEFAULT_LIMIT)


def _matching_names(state: RunState, tools: toolset.Toolset, query: str, *, found: list[str], limit: int) -> list[str]:
    """The names of the bot's tools not offered yet that best match `query` (none when it gets all of them),
    at most `limit`, and as many as fit."""
    return names_that_fit(_offered(state, tools, found), tools, query, limit=limit, app_tokens=app_tokens(state))


def names_that_fit(
    offered: tool_search.OfferedTools, tools: toolset.Toolset, query: str, *, limit: int, app_tokens: int
) -> list[str]:
    """Of the tools a call isn't offered, the ones that best match `query`: at most `limit`, and as many as one
    search may add when apps' tools may take `app_tokens`."""
    if not offered.on_demand:
        return []
    names = {tool.plugin_id: _plugin_name(tools, tool.plugin_id) for tool in offered.not_offered}
    matching = tool_search.search(offered.not_offered, query, plugin_names=names, limit=limit)
    return [tool.name for tool in tool_search.best_that_fit(matching, app_tokens)]


def _plugin_name(tools: toolset.Toolset, plugin_id: str) -> str:
    plugin = tools.plugin(plugin_id)
    return plugin.name if plugin else plugin_id


def _more_tools(tools: toolset.Toolset) -> list[PluginTools]:
    """The plugins whose tools the bot looks up: every one that isn't core, with how many tools it has
    in all (the same at every step, so the system prompt doesn't change and stays cached). What it's for
    only when it's built in: an MCP server's own description came from outside, so it stays out of the
    system prompt; the name an admin gave it doesn't."""
    counts: dict[str, int] = {}
    for tool in tools.tools():
        if tool.plugin_id not in CORE_PLUGIN_IDS:
            counts[tool.plugin_id] = counts.get(tool.plugin_id, 0) + 1
    more = []
    for plugin_id, count in counts.items():
        plugin = tools.plugin(plugin_id)
        about = "" if plugin is None or is_mcp_plugin(plugin_id) else plugin.description
        more.append(PluginTools(name=_plugin_name(tools, plugin_id), tools=count, about=about))
    return more
