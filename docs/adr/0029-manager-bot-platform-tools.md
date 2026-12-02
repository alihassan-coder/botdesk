# 0029: A Manager bot that runs BotDesk for you (platform tools)

- Status: accepted (owner asked on 2026-12-01, `docs/CHANGES-TODO.md` "A Manager bot that runs the platform for you", and on 2026-12-02 "build and fix all the other things the correct way"; the design is mine)
- Date: 2026-12-02
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (risk classes, approvals, taint), [ADR 0014](0014-handoffs-and-tasks.md) (the Chief, an ordinary bot with a core tool), [ADR 0017](0017-bot-browsers-and-file-storage.md) (a core plugin reaching the app through a protocol)

## Context

People want to run BotDesk by asking in chat: "make me a researcher bot", "switch Gmail off for Writer", "what did the bots spend this week?", "pause the morning routine". The Chief only splits work between bots (`team.handoff`); no bot can change BotDesk itself.

## Decision

1. **A core plugin, `platform`** (shown as "BotDesk"), with tools that look after the team. It's off for every bot by default. The Marketplace gets a **Manager** template that has it on, and anyone who may edit a bot can switch it on in that bot's Tools tab. The Manager is an ordinary bot with the same settings as any other (security level, model, budget, instructions).
2. **It acts as the person who asked.** Every tool calls the app's own services through a `PlatformAccess` protocol (like `FileAccess`), never the database directly, as the run's requester, with their role in the organization and the same checks as the web: a member can't do through the bot what only an admin can do in the app. A run with no person behind it (no requester) can't use these tools.
3. **Risk classes, so approvals work as for every tool:**
   - **Reading** (the bots, one bot's settings and tools, routines, recent runs, waiting approvals, usage): `read`.
   - **Changing the team** (create a bot; edit a bot's name, role, instructions or model; create, edit or pause a routine; switch a plugin off): `write-external`. These change more than the bot's own work, so they ask under *Ask before acting* and run on their own under *Autonomous*.
   - **Giving power** (switch a plugin on, make a bot's security level looser): `credential`, which always asks a person, at every level.
   - **Spending** (raise a bot's monthly budget): `spend`, which always asks.
   - **Removing** (delete a bot or a routine): `destructive`, which always asks.
4. **Limits.** A bot never changes itself through these tools (its own level, tools, budget or instructions); that is refused. It can list approvals but never decide them: only people decide (ADR 0004). Organization settings, members, invitations, keys and providers aren't offered.
5. **Outside text.** A run that read outside text (tainted) asks before any of these changes, as the policy already does for everything above `write-internal`.

## Consequences

- One bot can set up and look after the team in chat, and every change shows as a tool line, or as an approval card where it matters.
- A new platform tool is a method on `PlatformAccess` plus a `ToolSpec` with its risk class.
- Build order: reading first, then creating and editing bots, then routines, then tools, budgets and deletes.
