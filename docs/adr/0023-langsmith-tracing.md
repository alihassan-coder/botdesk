# 0023: LangSmith tracing for bots' runs

- Status: accepted (owner asked for it on 2026-11-28, "get the API key from the user"; the design is mine)
- Date: 2026-11-30
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (runs are LangGraph graphs), [ADR 0008](0008-free-and-open-source.md) (bring your own keys)

## Context

When a bot does something odd, the people running it want to see every step: what the model was sent, what it answered, which tools it called with what, and how long each took. LangSmith is LangChain's tracing service, and BotDesk's runs are already LangChain/LangGraph. The owner asked for it, with the key coming from the user.

## Decisions

### 1. An organization's own LangSmith key, off until someone turns it on

- **Settings → Models & keys** gets a **LangSmith tracing** card (owners and admins change it; members see whether it's on). It shows the key's last 4 characters only.
- Fields: the **API key**, the **region** (US `api.smith.langchain.com` or EU `eu.api.smith.langchain.com`, the only two addresses BotDesk calls), the **project** (default `botdesk`), an optional **workspace ID** (for keys that reach several workspaces), **Hide message contents**, and an **on/off** switch that pauses tracing without forgetting the key.
- The key is **checked live** before it's saved (`GET /api/v1/sessions?limit=1` with it) and sealed by the vault like every key. Changing the region needs the key again: a saved key is never sent to a new address.
- `GET/PUT/DELETE /api/v1/orgs/{id}/tracing`.

### 2. What is traced

- **Every stretch of a run** (from its start, or from a resume after an approval or a handoff, until it ends or pauses) is one trace: the LangGraph graph with its nodes. Model calls show their messages, answer, tool calls and token use; tool steps show the call and its result. This is the standard LangGraph + LangSmith set-up.
- Each trace is named after the bot and tagged `botdesk`. Its metadata holds the BotDesk run id, the bot, the organization and the chat's id as `thread_id`, so LangSmith's Threads view groups a chat's runs together.
- **Hide message contents** sends the traces with inputs and outputs hidden: names, timings, token counts and errors only.
- Not traced: memory, chat summaries and voice. They aren't runs.

### 3. Safety

- Off by default. Turning it on sends the bots' conversations (emails, files' text, tool results) to LangSmith: the card says so plainly, next to Hide message contents.
- Keys never go into a trace: model keys live in the clients, not in prompts or state, and tool credentials are never in the graph's state.
- One LangSmith client per organization and key, cached, and flushed when the API shuts down. A trace that can't be sent is dropped (logged without the key), and the run carries on: tracing never fails a run.
- A failed key check, or a key LangSmith later refuses, shows on the card.

## Trade-offs

- Only runs are traced. Memory and summary calls could be added later.
- No "open this run's trace" link yet: LangSmith's run links need the organization's and project's ids from LangSmith. The card links to the project.
