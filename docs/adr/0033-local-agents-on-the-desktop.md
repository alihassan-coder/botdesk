# 0033: Local agents: bots work through a member's own AI tools, on their desktop

- Status: accepted (the owner asked for it on 2026-12-18: people should use the AI plans they already pay for, such as Claude Code, Codex, OpenCode and Antigravity, in BotDesk, only through the desktop app)
- Date: 2026-12-18
- Changes: [ADR 0031](0031-desktop-app.md) decision 1 (the desktop app "runs no agent") and decision 9 (a bot using the person's own computer "needs its own ADR")
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (policy, approvals, taint), [ADR 0008](0008-free-and-open-source.md) (people bring their own AI), [ADR 0013](0013-the-job-queue-lands.md) (runs pause and resume), [ADR 0032](0032-public-server-on-vercel.md) (the public server)
- Contract: [local agents contract](../architecture/local-agents-contract.md)

## Context

Many people already pay for an AI coding plan, such as Claude (Pro or Max), ChatGPT (Codex) or Google AI (Antigravity). Others use the free models in OpenCode. A bot in BotDesk needs an API key today, which costs money on top of the plan they have.

A plan can't be turned into an API key:

- Anthropic doesn't let other apps use Claude.ai sign-ins or route requests through a person's plan. It does allow a person to run the **unmodified** Claude Code program they signed in to themselves.
- OpenAI's Codex app server is for local use and has "never been permitted for commercial or hosted services".
- Google's Antigravity terms allow wrapping the unmodified tool with another interface through the Agent Client Protocol. They forbid using its sign-in tokens in other software.

All three allow the same thing: the person's own tool, on their own computer, signed in by them, driven by another app. A website can't start programs on a computer. The BotDesk desktop app can.

## Decision

1. **A bot can work through a local agent.** A **local agent** is an AI coding tool installed on a member's own computer: Claude Code, Codex, OpenCode, Antigravity or Copilot CLI. A bot uses one by choosing it as its model, in the model picker's "On your computer" group. The model id is `desktop:<agent>/<model>`, for example `desktop:claude-code/sonnet` or `desktop:opencode/opencode/big-pickle`. The id names the tool and model, not a computer.
2. **Only the desktop app runs them, for its own member.** A member links their computer from Settings → Local agents in the desktop app, which makes it a **desktop**. The app finds which tools are installed and signed in, and which models each offers. It reports them to the server and then waits for work. A website can only show the desktops a member has linked; it never runs tools.
3. **Your own plan serves only your own runs.** This is the rule that already covers a member's own **Connection**. A bot's local agent runs on the desktop of the run's **requester**: the person whose message, routine or webhook started it. If another member asks a bot that uses `desktop:claude-code/sonnet`, their own Claude Code does the work, if they have it. If the requester has no ready desktop with that tool, the bot uses its backup model. If it has none, the run fails with a sentence saying why. BotDesk never sends one person's work to another person's computer or plan.
4. **The desktop does one turn, and the run waits.** When a run's model is a local agent, the server hands the requester's desktop a **local turn**: the bot's instructions, the chat so far and the request. The run waits in a new state, `waiting_desktop`, so no server worker is held while a tool works for minutes. The desktop starts the tool in the member's chosen folder and streams back the reply text and each step. When it finishes, the run resumes and saves the reply like any other. If the desktop is offline, the turn waits for it for a limited time ("Waiting for Ali's PC"). After that, the run uses the backup model or fails.
5. **The tools' permission questions become Approvals.** Each tool asks before it edits files or runs commands: Claude Code through its permission prompt tool, Codex through its approval requests, and the others through the Agent Client Protocol. The desktop sends every question to the server, which decides it with the bot's **security level** and **policy**, exactly as for a built-in tool. Reads are allowed. Edits on the computer count as `write-external`. Commands, deletes and anything unknown count as `destructive`. So "Ask before acting" asks, "Read only" refuses, and each decision keeps its trace. Questions that need a person appear as Approvals in BotDesk and on the phone. The desktop never answers a question by itself.
6. **We drive the tools, never their sign-ins.** The desktop starts the program the person installed and signed in to, unmodified. It talks to it through that program's documented interface:
   - Claude Code: `claude -p` with stream-json.
   - Codex: `codex app-server`.
   - OpenCode, Antigravity and Copilot: the Agent Client Protocol.

   It never reads, copies or sends their credential files or tokens. It never runs a tool on the server. It never serves one plan to several people. Signing in stays in the tool itself: the app shows the command to run in a terminal. If an API key in the environment would bill the person instead of their plan (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), the app says so.
7. **The desktop's link is its own key.** Linking creates a desktop token. It is shown to the app once, stored on the server only as a hash, and kept in the app with the operating system's secure storage (Electron `safeStorage`). It is good only for the desktop's own endpoints: reporting tools, taking local turns and sending their events and questions. It can't sign in or call the rest of the API. Unlinking, in the app or on the website, deletes it at once.
8. **The member picks the folder, and it isn't a sandbox.** Local agents work in a folder the member chooses: by default `BotDesk` in their home folder, with one subfolder per bot. The tools run with the member's own rights on their computer. Their permission questions and BotDesk's policy are the guard. The settings page says this plainly.
9. **No new runtime in the app.** The desktop app spawns the tools as child processes from Electron's main process. Commands are fixed per tool. Only checked model names are passed as arguments. Prompts go over stdin, never on a command line. Windows `.cmd` launchers are started through `cmd.exe` with quoted, checked arguments. The app ships no Node, Python or tool of its own.

## Considered options

- **Turning plans into API keys** (proxying OAuth tokens through BotDesk). Rejected: forbidden by Anthropic, OpenAI and Google, and it would put people's sign-ins on our server.
- **Running the tools on the server or on a bot's cloud computer.** Rejected for this ADR: Codex forbids hosted use, and the person's plan would serve a shared machine. A bot computer running the person's own tool is a separate question for later.
- **The Agent SDK or community adapters** (for example `claude-agent-acp`) instead of the Claude Code program. Rejected: Anthropic requires its approval for products built on the Agent SDK with plan sign-ins, and the program itself is allowed.
- **Keeping the worker busy while the desktop works.** Rejected: a turn can take many minutes, and the public server has few workers. The `waiting_desktop` pause reuses the way runs already wait for approvals and handoffs.
- **Using the session cookie instead of a desktop token.** Rejected: a separate token can be listed, revoked per computer and kept to a few endpoints.

## Consequences

- Runs gain a paused state, `waiting_desktop`, and a new record, the local turn. Approvals gain a kind that belongs to a local turn rather than a graph step, so deciding one doesn't resume the run: the desktop picks the decision up.
- Local turns cost the server almost nothing: the tool and the model run on the member's computer. Usage is saved with tokens and no cost, because the plan pays.
- A bot set to a local agent works only while its requester's computer is on and the app is open. A backup model covers the rest. The settings page and the model picker say so.
- BotDesk's own tools (team, files, connections) aren't offered to local agents yet. A local agent works in its folder and answers in the chat. Offering them over MCP is next.
