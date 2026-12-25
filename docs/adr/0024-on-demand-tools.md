# 0024: On-demand tools: a run gets the tools it needs, and finds the rest

- Status: accepted (owner asked for it on 2026-12-01, "we can't give all tools at the start"; the design is mine)
- Date: 2026-12-01
- Changed by: [ADR 0049](0049-on-demand-tools-by-size.md) (the tools' size counts too, for when it switches on and for what goes along) and [ADR 0059](0059-fifty-tools-before-they-come-on-demand.md) (50 instead of 40)
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (runs are LangGraph graphs; every tool call goes through the policy), [ADR 0012](0012-mcp-servers.md) (MCP servers bring many tools), [ADR 0008](0008-free-and-open-source.md) (no paid services)

## Context

Every model call carried the definition of every tool on the bot. Real bots showed what that costs: Writer (Notion 77 tools, Jira 26) sent about 90,000 tokens of tool definitions with each message, and Coder (Notion 77, GitHub 46, 22 built-in) had 145 tools, so OpenAI and Groq refused every call ("maximum number of items is 128"; Groq's 8,000-token-a-minute free tier refused "request too large"). Asking people to pick tools by hand fixes it only for those who know to. LangChain's [langgraph-bigtool](https://github.com/langchain-ai/langgraph-bigtool) (MIT) shows the pattern that scales: the agent gets a search tool over a tool registry and loads what it finds. Claude Code works the same way (deferred tools and ToolSearch).

## Decision

1. **Small Tools stay as they are.** A bot with up to 40 tools gets all of them with every call, as before.
2. **Above that, each call gets core tools + found tools + `find_tools`.**
   - **Core tools**: those of the core plugins (Team, Files, Browser, Computer) and the 8 tools the bot used most in the last 30 days. Always there.
   - **Found tools**: before the first call, the 8 tools that best match the message that started the run (whoever wrote it: it only picks among the bot's own tools); after that, whatever the bot finds with `find_tools(query)` (5 per search). Found tools stay for the rest of the run; when they no longer all fit, the oldest make room, so what a search just found is always offered.
   - At most 60 tools per call, `find_tools` included, never more than 128. `find_tools` first, then core, then found tools in the order they were found, so the start of the list doesn't change between steps and providers can cache it. Core tools don't take most-used places: they come anyway.
3. **The system prompt lists the bot's other plugins**, one line each with how many tools they have in all (the same at every step, so it stays cached), and says to use `find_tools`. The bot knows what it can look for. An MCP server appears by the name an admin gave it, never its own description (that came from outside).
4. **Search is keyword search (BM25) over the bot's own tools**: name, title, description and the plugin's name, in the API's own process. No key, no service, no index to keep: the bot's tools are read fresh each step anyway.
5. **`find_tools` changes nothing in the world.** It is handled inside the graph, not as a plugin: no approval, no tool execution record, no tool line in the chat. It only ever lists tools the bot already has. Every tool call still goes through the policy (ADR 0004), whichever way the model came to know the tool; a call to a tool the bot has but wasn't offered in that call runs as before.
6. **The Tools tab says which plugins are on demand** for that bot, so "adds N tokens to every message" stays true.

## Considered options

- **All tools, always** (what we had): fails above 128 tools and costs the most.
- **People pick tools per bot**: still worth offering later, but it only helps those who know to, and every new MCP tool needs another visit.
- **A cheap model picks tools before each call** (LangChain's `LLMToolSelectorMiddleware`): one more model call per message, more cost and latency, and it needs a model key.
- **Search by meaning (embeddings, pgvector)**: better recall for words that don't match ("tell Sara" → `send_email`), but needs an embeddings key and an index to keep current. A later upgrade behind the same `find_tools`, for organizations that have a memory key.
- **Anthropic's own tool search** (`defer_loading`): only Claude models; BotDesk serves every provider. Could be used for Claude bots later.
- **langgraph-bigtool's own agent**: it would replace our graph (approvals, handoffs, limits, streaming). We take its pattern, not its agent.

## Consequences

- A bot can miss a tool if it doesn't search. The preselection from the message, the core tools and the prompt's list of plugins cover most of it; LangSmith traces (ADR 0023) show the rest.
- Tools found in one run don't carry over to the next run (the most-used tools do, through the core set).
