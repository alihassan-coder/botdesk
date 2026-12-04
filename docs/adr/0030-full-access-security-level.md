# 0030: Full access: a security level that never asks

- Status: accepted (owner asked for it on 2026-12-03 and chose the three points marked "owner's choice")
- Date: 2026-12-03
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (levels, risk classes, taint, the fixed rules), [ADR 0014](0014-handoffs-and-tasks.md) (a child run is never looser than its parent), [ADR 0026](0026-always-allow-approval-rules.md) (approval rules and their fixed limits), [ADR 0029](0029-manager-bot-platform-tools.md) (the Manager's platform tools)
- Changes: ADR 0004 §4's fixed rules ("`credential` is never automatic, and in v1 neither is `destructive`") and §5 (taint asks "even for *Autonomous* bots") hold for every level except Full access.

## Context

The owner wants bots that can do everything without stopping, like the coding agents people already use:

- **Claude Code** has a permission mode that skips every prompt (`bypassPermissions`, `--dangerously-skip-permissions`), meant for isolated machines, and an admin can switch that mode off for everyone in managed settings.
- **Codex CLI** has *Full Access*: no sandbox and no approvals (`--dangerously-bypass-approvals-and-sandbox`). Admins can restrict the allowed approval and sandbox modes.

BotDesk's loosest level, *Autonomous within limits*, still asks for `spend`, `destructive` and `credential`, and asks for everything above `write-internal` once a run has read outside text (ADR 0004 §5). A bot working on its own cloud computer (ADR 0020) reads command output all the time, so it asks at almost every step. Approval rules (ADR 0026) help only until the run first reads outside text, on purpose.

## Decision

1. **A fourth security level, Full access** (`full-access`), looser than *Autonomous within limits*. Every risk class is `auto`: `read`, `write-internal`, `write-external`, `external-send`, `spend`, `destructive` and `credential`.
2. **Taint asks nothing at Full access** (owner's choice). A run is still marked tainted when it reads outside text, and everything else taint does stays: no memories saved from it, tainted summaries and the "read outside content" label. Only the approvals go. The decision trace still says so: `level=Full access · risk=external-send · tainted=yes → auto`.
3. **Off until an owner allows it** (owner's choice). The organization's ceiling ("Highest level for every bot") gains Full access as its top value, but every organization keeps *Autonomous within limits* until an **owner** raises it. Admins may lower the ceiling as today, and may not raise it to Full access. Lowering it reaches running runs at their next tool call, as today.
4. **Owners and admins set a bot to Full access** (owner's choice), under that ceiling. Members can't, as with budgets and limits per task. A member may still lower a bot from Full access.
5. **Only a person sets it.**
   - **No bot gives Full access:** the Manager's platform tools can't hire a bot at it or raise one to it.
   - **No template ships with it.**
   - **New bots never start at it:** the organization's default level for new bots stays at most *Autonomous within limits*.
6. **What still holds at Full access** (these are limits and safety nets, not approvals):
   - the strictest of the organization's ceiling, the bot's level and a routine's level wins;
   - a handoff's child run is never looser than its parent (ADR 0014);
   - test sets run at *Read only*;
   - budgets, steps and time per task, and the loop guard rails;
   - a call that may have half run before a crash still stops for a person, so nothing is sent or paid twice;
   - each call acts through the account it was given (ADR 0010).
7. **The app says what it means.** Picking Full access shows a plain warning: the bot sends, spends, deletes and shares without asking, even after reading an email or web page from a stranger, which could trick it. The bot's details show the level as a warning badge.

## Considered options

- **Full access that still asks after outside text** (recommended to the owner): keeps a stranger's email or web page from steering a bot into sending, deleting or sharing. The owner chose no asks at all, as in Codex's Full Access.
- **Owners only set bots to Full access:** the owner chose owners and admins; raising the organization's ceiling stays owner-only, so an owner still decides whether the organization uses Full access at all.
- **Available everywhere without changing the ceiling:** rejected; Claude Code and Codex both let an administrator forbid their no-asks mode, and existing organizations shouldn't gain it silently.
- **Full access for one run only** (a toggle when sending a message, like changing Codex's mode mid-session): useful, later.

## Consequences

- `SecurityLevel` gains `"full-access"`; `POLICY` gains a row of `auto`. The columns are plain strings, so no migration. The ceiling's comment "`autonomous` = no ceiling" becomes "`full-access` = no ceiling".
- New checks: raising the ceiling to Full access is owner-only; setting a bot to Full access is owner-or-admin; the default level for new bots, templates and platform tools stop below Full access.
- **The risk is real and accepted.** A Full access bot that reads a crafted email or web page can be talked into sending data out, deleting things or changing who can reach an account, with nobody asked. The warning, the owner-only ceiling and the per-bot setting are how people choose it knowingly; budgets cap what it can spend.
- The web's level picker, ceiling setting and labels gain the level.
