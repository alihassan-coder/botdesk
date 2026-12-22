# 0044: The marketplace holds four bots that work, and Chief also looks after BotDesk

- Status: accepted (part of the "simpler, honest and calm" work on the web app)
- Date: 2026-12-22
- Changes: [ADR 0029](0029-manager-bot-platform-tools.md), point 1: the Marketplace no longer has a separate **Manager** template. Everything else in it stands.

## Context

The marketplace had more templates than people used, and several couldn't do their job on a real server: their app wasn't loaded, or nothing said what they needed first. Someone hired one, got a chat with an empty message box, and left. Chief (hands work to teammates) and Manager (looks after BotDesk) were also hard to tell apart: a person has one question, "who do I ask?".

## Decision

1. **Four templates**, each with a job BotDesk can do today, full instructions and a first message: **Chief**, **Researcher**, **Inbox Zero** and **Coder**. A new one goes in only when it works end to end; one that stops working comes out.
2. **Chief takes over the Manager's job.** Its template has the `platform` plugin on. The rules of ADR 0029 stay: it acts as the person who asked, only that person decides its approvals, none is ever always allowed, and it can't change itself.
3. **A template says what it needs.** `plugins` names its apps, `needsLocalAgent` says it works through a local agent (ADR 0033), `firstMessage` is a good first thing to ask it. The API lists a template only when its apps are loaded; the web says "Ready to go", or the one thing to do first and where.
4. **Bots already hired aren't touched.** A hired bot is its own bot with its own copy of the instructions, so removing a template changes nothing for it. Hiring a removed template is the 404 it always was.

## Consequences

- Fewer choices, and each one leads to a chat with something to send.
- The Manager, Outbound SDR, Recruiter, Expense Clerk and QA Tester templates are gone. Anyone can still build such a bot on `/bots/new`.
- Coder shows as "needs" to anyone without the desktop app.
