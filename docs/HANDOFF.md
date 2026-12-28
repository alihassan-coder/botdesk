# Handoff: where the work stands (2026-12-28)

Read this first if you are picking up the work. Delete it when its list is done and [ROADMAP.md](ROADMAP.md) is up to date.

## In one minute

- **Release 1 is live since 2026-12-23** (`main` cbd9589, <https://botdesk-team.vercel.app>): the "next generation" work of 2026-12-22 (section 4), reviewed and green.
- **Release 2 is live since 2026-12-23** (`main` afd51da, section 2).
- **Release 3 is live since 2026-12-23, 14:55** (`main` 74e2caa, section 5), and so is the **desktop app 0.3.0** (tag `desktop-v0.3.0`), which goes with releases 2 and 3.
- **Undo for files is live since 2026-12-23** (`main` 8a6625d). It waited one release, because a review showed three ways it could lose a person's words (ADR 0051).
- **Release 4 is live since 2026-12-23, 16:09** (`main` d59915c): bots that work while your laptop is closed, on a computer of your own that's always on ([ADR 0052](adr/0052-bots-that-work-while-your-laptop-is-closed.md)). The command people run is attached to the desktop release **0.4.0** (tag `desktop-v0.4.0`), and the website offers it by itself while the newest release holds it.
- **Release 5, "bots that finish the job", was built on 2026-12-25 and 26** (section 6). The owner's words: make bots much more powerful, then let them improve themselves. The desktop app that goes with it, **0.5.0**, was released on 2026-12-28 (`main` 0082ac18) while the server was still down: with an older server it leaves out what that server doesn't know. The server's part goes live with the next deploy.
- **The live server's API has been down since 2026-12-24, 17:58 UTC** ([issue 22](https://github.com/alihassan-coder/botdesk/issues/22) closes by itself when it's back). The cause: the live database is over Neon's free quota (seen by the deploy of 2026-12-25, 17:30 local, and the same for the project of the test database and the old site). Neon's free plan has 100 CU-hours a month for each project, and a worker that's always on keeps the database awake: about 17 days at the smallest size. A server that sleeps when nobody needs it is built and off by default ([ADR 0061](adr/0061-a-server-that-sleeps.md); "Switching it on" there says how, and nobody has seen it on the live server yet). **Release 5 is in `main` but not live:** its deploy stops by itself while the database doesn't answer ("Check the database answers" in `deploy.yml`), with nothing changed. **When the database is back:** Actions → Deploy → Run workflow on `main`, look at the live site, then push the tag `desktop-v0.5.0`.
- What comes next is in section 8.
- **The Mac test of that command has its own workflow** ("The command on macOS"), because GitHub sometimes has no Mac free and CI must be green to deploy. Look at it before a desktop release.
- **How a part gets to `main`:** built on its branch, checked by an independent reviewer who runs what they suspect, the fixes looked at once more, then a pull request from `next/<part>` with every check green, and one squash merge. Every review since 2026-12-23 found real faults that no test had, and most second looks found more.
- **[`deploy.yml`](../.github/workflows/deploy.yml) deploys only after CI passes on `main`:** it runs new migrations on the live database and puts `main` live. A green `main` is a release.
- New work is built on `next/*` branches, each cut from `main`. Several that add a migration go in one after the other, each after the last one's. CI and the ["Pictures"](../apps/web/pictures/README.md) workflow (every screen, computer and phone, light and dark) run on each push there, without a pull request.

The direction: the AI plan people already pay for becomes a team that finishes real work while they're away, and whose work they can trust without checking it themselves ([ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md)).

## 1. Before and after a release

- **Self-hosters** who rely on AI keys in the server's environment must set `LEND_SERVER_KEYS=true`, or bots without another key stop answering. Put it at the top of the release notes. The public server has no such keys.
- **Offline development** needs `STAND_IN_MODEL=true` for the stand-in model.
- **Checked with the real thing (2026-12-23):** the desktop app's code with OpenCode 2.0 on a free model: it asks before a command, a config file can't switch that off, and a bot's own tool waits for its answer (`BOTDESK_REAL_OPENCODE=1`, `apps/desktop/tests/local-agents/real-opencode.spec.ts`).
- **Checked on every change:** a whole job through the real desktop app and the real Claude Code, Codex and OpenCode, with only the AI company a stand-in (`apps/web/journeys/desktop-app.spec.ts`): it asks before a command and before an email, the receipt confirms the email, a second message goes on in the same session, and a no is a no. Their versions are fixed in `ci.yml`; raise them now and then.
- **Nobody has checked:** a real AI provider's key, signing in with a real plan and reaching its limit, the installed app (the check above runs the built one), or `apps/api/evals` with a real model.
- For some seconds of a deploy, an old worker can take a new Continue and start it from nothing (reasoned in review, not seen).
- A bot made between the migrations and the deploy has no web search until someone switches it on.

## 2. Release 2, live

| Part | What it gives | Read |
|---|---|---|
| waiting | A local agent's work waits for the plan's limit, a person or a computer that's away, and carries on in the agent's own session | [ADR 0040](adr/0040-local-turns-wait-and-resume.md) |
| phone | BotDesk on a phone's home screen, with notifications for approvals and finished work | [ADR 0048](adr/0048-notifications-on-your-phone.md) |
| helpers | Up to four research helpers read at the same time | [ADR 0047](adr/0047-helpers-that-read-at-the-same-time.md) |
| capability | Cheaper runs, editing and searching files, errors that say what to do next, tools on demand by their size | ADR [0049](adr/0049-on-demand-tools-by-size.md), [0050](adr/0050-a-run-only-adds-to-its-prompt.md) |
| home | A new public home page; the terms and the privacy policy are back on the public site | [plan](design/landing/plan.md) |

- **Migrations** run in this order: waiting `c91f4e2ab7d0`, helpers `4f8c1a6e93b7`, phone `7d1e5c9a3b60`, capability `a52e7c4d18f6`. The new code needs all four.
- **Installed desktop apps wait and resume from 0.3.0 on.** A desktop release: push the tag `desktop-v<version>` after the server is live ([how](desktop/signing-and-releases.md)).
- **Don't roll back while runs are going:** the old code ends a run that is in the middle of its helpers without a reply.
- **Never tried for real:** a phone, a plan that really runs out, Claude's prompt cache, helpers with a real model.

## 3. Known gaps

- What a local agent read on a computer follows its work to teammates, but not into a person's next message (a decision, [ADR 0042](adr/0042-a-local-agent-that-read-the-computer-asks-before-the-web.md)). Only the choice of who may check the work looks at the whole chat.
- What isn't built of proof and trust: [ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md#what-is-built-and-what-isnt-2026-12-23).

## 4. What was built

| Part | What it gives | Read |
|---|---|---|
| server, desktop | Local agents use the bot's own BotDesk tools | [ADR 0036](adr/0036-local-agents-use-botdesks-tools.md), [contract](architecture/local-agents-tools-contract.md) |
| search | `web.search`, `web.read` and pictures with the AI key a bot already has | [ADR 0037](adr/0037-opening-addresses-a-bot-was-given.md), [0038](adr/0038-bots-search-and-read-the-web.md) |
| storage | Files with nothing to set up, in Postgres | [ADR 0039](adr/0039-built-in-file-storage.md) |
| proof | A receipt under each reply: what was confirmed, sources, a second check | [ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md) |
| trust | Bots earn doing a kind of action alone; only labels and drafts can be earned | ADR 0041, part 3 |
| models | An organization's default model; plain words for provider errors | [ADR 0046](adr/0046-the-default-model.md) |
| senses | Today's date, a memory of tool work, Continue at the limit | [ADR 0045](adr/0045-learning-after-outside-text.md) |
| web | Try again, four marketplace bots that work, fewer settings pages | [ADR 0044](adr/0044-the-marketplace-holds-four-bots-that-work.md) |
| away | "While you were away" on Home, and as a daily email | `apps/web/src/features/home` |
| evals | Everyday jobs scored by code | `apps/api/evals/README.md` |
| e2e | The whole app walked in real Chrome in CI | `apps/web/journeys`, [frontend docs](frontend/README.md) |

Decisions made on the way that aren't obvious from the code: only the computer's owner may approve sending what was read on it; the automatic use of a member's plan happens only for a message a person wrote; a bot may only correct its words after a check, never act again; the "Delete organization" button was removed because it did nothing.

Known limit: built-in storage stops taking files at 600 MB for the whole server, and the table doesn't shrink by itself (`VACUUM FULL file_blobs`, ADR 0039).

## 5. Release 3, live

- **Second opinion:** before you approve, another AI says when an action doesn't fit what you asked, in two exact quotes. An owner or admin says which company's AI may read bots' work (ADR 0041).
- **Undo:** one click takes back a label, an archive or a draft a bot made, from its receipt or "While you were away" ([ADR 0051](adr/0051-a-person-can-undo-what-a-bot-did.md)); for files it came after release 3 (section "In one minute"). After an undo, Continue and Try again don't take that run up again, because its saved work still says the undone thing is done: the person tells the bot what to do now. What bots did before this release can't be undone. Its migration is `e3b7a90d5c24`.
- **Desktop app:** models that OpenCode lists a moment after it starts are shown; an OpenCode older than 2.0.25 can't list them, so the app says to update it.
- **Models & keys says when bots can't search the web** with the keys there are (Gemini or Groq alone), and what fixes it (ADR 0038).
- **Photos:** one that's too big is sent as a smaller copy instead of being refused (ADR 0039).
- **What was read on a member's computer reaches no other AI company through a check:** one rule for both kinds of check, `runtime/checking/who_may_check.py`, for the whole chat back to `/new`. The part of it that mattered on the live site went out first, as pull request 17.
- **Claude Code and Codex, as they really are:** what they do differently from our stand-ins, found by whole jobs in CI, is in the [contract](architecture/local-agents-contract.md). It reaches people with the desktop app 0.3.0.
- **Every tool call gets an id of its own** (`runtime/call_ids.py`): with AI services that say "call_0" each time, a second action used to be skipped and called done.
- **A Codex before 0.142** still gives up on a tool that waits for an approval. Updating Codex cures it.
- **After work with Codex, quitting the desktop app sometimes takes 14 seconds** in the journeys (Linux, CI), sometimes 0.6. Not known yet: whether the app's own process stays that long, or only something that holds its output. The journey now prints when the process is gone ("gone … seconds after it was asked to quit"): look there in a slow run.
- Never tried for real: undoing with a real Gmail account, a second opinion from a real model.
- After that: undoing settings, bots and routines a bot changed; a second opinion on what a local agent asks; what a bot remembers or saved in a file doesn't carry the mark "read on a member's computer".

The `ng/*` branches are the history behind release 1 (`ng/join` holds all of it).

Waiting local turns ([ADR 0040](adr/0040-local-turns-wait-and-resume.md), [backend](backend/README.md#local-turns-wait-and-carry-on-adr-0040)): not tried yet with a real Claude Code or Codex: a limit reached for real, a computer that sleeps in the middle, an agent ended while it waits for an answer.

## 6. Release 5: bots that finish the job

| Part | What it gives | Read |
|---|---|---|
| Real files | Word, Excel, PowerPoint and PDF files, made on our server with any model, and read when people send them; work done with code at Anthropic or OpenAI | [ADR 0053](adr/0053-bots-make-real-files.md) |
| Coming back | Follow-ups ("I'll check on Thursday"), watches that stay quiet, and long tasks that go on by themselves for up to three more rounds | [ADR 0054](adr/0054-bots-that-come-back-and-carry-on.md) |
| Files to and from your computer | A bot in your own Claude Code, Codex or OpenCode puts what it made into the chat, and opens what you attach. Needs the desktop app 0.5.0 | [ADR 0057](adr/0057-files-between-your-computer-and-the-chat.md) |
| Fewer questions | "Always allow" for one command on one computer | [ADR 0056](adr/0056-always-allow-on-your-own-computer.md) |
| Reading on | A long answer of a tool is kept, and the bot reads the rest of it instead of asking again | `runtime/read_result.py` |
| Bots that learn | Correct a bot (change, refuse or undo what it did, or tell it "from now on"), and it asks once whether to always do it like that. Its page shows what it was taught, and whether it's corrected less | [ADR 0062](adr/0062-lessons-from-corrections.md) |
| Bots that offer to take over | Ask a bot for the same thing again and again with a rhythm, and it asks once whether to do that by itself. A yes makes a routine with your own words. Plain code finds it, no AI; only in your own chat with the bot, at most once a week, and rather never than wrongly | [ADR 0065](adr/0065-bots-that-offer-to-do-it-by-themselves.md) |
| Your bots in Slack | Write to a bot in a private Slack conversation: one Slack thread is one chat, files go both ways. Sending an email and writing a draft can be approved there; everything else gives a link to BotDesk. Not on a server that sleeps yet | [ADR 0063](adr/0063-talk-to-bots-from-slack.md), [try it](testing/slack.md) |
| Any app with an API | An admin connects an app by its address, key and description; its bots read and change things there, and ask before deleting or paying on Autonomous | [ADR 0060](adr/0060-connect-any-app-that-has-an-api.md) |
| A browser on your own computer | **Switched off** (`BROWSER_ON_OWN_COMPUTERS`), and stays so until a review says yes. What a page wants to send is held until a person has seen it, and a yes sends just that. The fourth review's ten faults are fixed (seen in a real Chrome), and so are most of the fifth review's six (in `main`). The sixth review (2026-12-28) still found ways round it: a page's "regular message" could carry a real change, and a yes to one thing could end the no to another. `next/browser-third` closes them with one rule: only what is exactly the same goes without asking, and guessing may only make it stricter. The server gives the browser only to apps from 0.5.1 on (`BROWSER_SINCE`), so **no app 0.5.1 may be released before that branch is in `main` and a seventh review says yes**; if an app has to go out earlier, raise `BROWSER_SINCE` first. The switch per bot (migration `7a2e9c4b5d18`) shows only where the server's is on | [ADR 0058](adr/0058-a-browser-on-your-own-computer.md), [ADR 0064](adr/0064-what-a-page-wants-to-send-waits-for-a-person.md) |
| A server that sleeps | **Switched off** (`WORKER_SLEEPS`): the worker and the database run only while there's work. For every server: a clear answer within 5 seconds when the database is gone. `vercel.json` has a queue trigger, four daily schedules and a binding from `web` to `api`, also with the switch off; only a deploy shows whether Vercel takes them, and the running version stays if it doesn't | [ADR 0061](adr/0061-a-server-that-sleeps.md) |
| More tools at once | Tools come on demand from 51, not 41 | [ADR 0059](adr/0059-fifty-tools-before-they-come-on-demand.md) |

- **Migrations**, in this order: `5a9d3c7e1f42`, `8c2f6b0d9e34`, `9e4b7f2c6d13`, `6b1f4d8e2a57`, `2c7d9e5a1b68`, `3f8a6c1d7b42`, `7d2c5e9b1a43`, `7a2e9c4b5d18`, `7d4a1f9c3e58`, `c4a7e1d93f58`, `5c8e1b7f4a29`, `a3f6d8b20c71`. They add columns, twelve tables, and the two new core plugins to every bot there is.
- **Nobody has tried:** the code tool with a live key, the made files in Microsoft's, Google's or Apple's own programs, a follow-up that waits for days on the live server, a real app through "Connect any API", a real model writing a lesson or keeping to one, an offer to a real person, a real Slack, the sleeping server on Vercel.
- **One test failed once and nobody knows why:** `apps/desktop/tests/local-agents/turn-tools.spec.ts`, "the app is closed in the middle of a turn" with Codex (GitHub, 2026-12-26). It then passed 60 times on GitHub and 12 on Windows. It now prints the turn and what the agent was told when it fails: read that first if it's red again.

## 7. Working on this

- The owner isn't a developer: plain words and short progress reports.
- Never run the API or migrations with the `DATABASE_URL` in `apps/api/.env`: it is a live database. Use `TEST_DATABASE_URL`; Postgres tests empty it, so run one at a time.
- The owner's computer is small (4 cores, 8 GB) and its network slow: run targeted tests there and full runs on GitHub.
- A full run for a branch: push it as `next/<name>`.
- Several builders at once: one git worktree per branch, as sibling folders `botdesk-wt-*`. Those of 2026-12-23 are removed; their branches are on GitHub. Cut a new one from `main`, and remove it with `git worktree remove` once its work is in `main`.
- **A red "Desktop app" run whose Mac job has no steps** means that GitHub had no Mac free within 15 minutes, not that something is broken. The release stays a draft; "Re-run failed jobs" finishes it.
- Waiting on the owner: Claude logo and Anthropic's Commercial Terms; a database that stays up all month (the live one is out of its free hours since 2026-12-24), then the steps of "Switching it on" in [ADR 0061](adr/0061-a-server-that-sleeps.md), because the worker's free memory on Vercel lasts about 17 days a month when it's always on; an AI key for the scored jobs.

## 8. What could come next

0. **First:** the live database, and then the deploy. Then the browser's third round (`next/browser-third`), a seventh review, the app 0.5.1, and only then the switch.

1. **One real try of everything nobody has tried for real,** with the owner: Undo in a real Gmail account, approvals on a real phone, a real plan that reaches its limit, `botdesk` on a real computer that's always on. The lists are in sections 1, 2 and 5 and in ADR 0052 ("Known").
2. **A faster first answer:** after a quiet time the API's first answer took 9 seconds (measured 2026-12-23, 15:32), the next ones about one.
3. **Hosting that stays up** (section 7). First measure and switch on the server that sleeps ([ADR 0061](adr/0061-a-server-that-sleeps.md)), then build its second half, the desktop app's doorbell: until then, an app left open all day uses up the API's free month. Beyond three to five small teams: Neon's paid Launch plan.
4. **First real users,** and the scored jobs (`apps/api/evals`) with a real model.
5. **More power:** Slack in channels, then Telegram (private conversations in Slack are built, [ADR 0063](adr/0063-talk-to-bots-from-slack.md), and need [one session with a real Slack](testing/slack.md)); reading back what it did in more apps than Gmail, for the receipt; what a job will cost, before it starts; a cheap model first and a strong one when a check fails.
6. **Smaller:** a bot's time limit starts again after each pause, though the step limit counts the whole run; a person isn't told when a computer is linked to their account; "Put it back" for a file after an undo.
