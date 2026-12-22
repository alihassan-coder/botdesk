# Handoff: where the work stands (2026-12-22, 17:00)

Read this first if you are picking up the work. It says what was just built, what is broken, and what to do next, in order. Delete it when its list is done and [ROADMAP.md](ROADMAP.md) is up to date.

## In one minute

The "next generation" release was built in twelve parallel parts, each reviewed by someone who didn't build it, then joined. It is on `main` **before its tests are green**, because the working session ended.

- **The live site still runs the version before it.** [`deploy.yml`](../.github/workflows/deploy.yml) deploys only after CI passes on `main`. The first green CI on `main` runs the new migrations on the live database and puts all of this live. Treat the change that turns it green as the release.
- **First jobs: fix the open review findings, then get CI green** (sections 1 and 2). In that order: green means live. Nothing else should land before that.

The direction: the AI plan people already pay for becomes a team that finishes real work while they're away, and whose work they can trust without checking it themselves ([ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md)).

## 1. Review findings still open

- **Blocker: a bot can act again after a check sends its answer back.** `after_check` in `runtime/graph/routing.py` returns to `call_model` with every tool still there, so "fix your words" can send a second email. While `check.state` is `sent_back`, no tool call and no handoff may run. Not started.
- **Sources:** BotDesk should judge only pages the bot opened and read whole. Half done in the `wip:` commit on `ng/proof` (`runtime/checking/record.py`, `sources.py`), never run.
- **Receipts:** check that failed and denied actions show, that evidence is escaped, and that ADR 0041 says what isn't built. Asked of the same builder; not confirmed done.
- **The check step:** its other reader believed they had found three holes in `check_step.py` and was stopped before writing them down. Read that file with fresh eyes.
- **Web:** Try again and Continue are fixed. Not confirmed: the marketplace dialog's scroll, and what a member (not an owner) sees when a hired bot needs an organization's account.
- The other findings (server, desktop, search, senses, storage, trust, models, away) have fixes on `main`. Nobody has reviewed those fixes a second time.

## 2. Get CI green

The last full run was on `cdcf16f`, before the review fixes: 2,391 of 2,435 SQLite tests passed, 44 failed, and 1 Postgres test failed. What is on `main` now has had **no** full run, only `ruff`; expect some new failures. What we know:

| Tests | Cause | State |
|---|---|---|
| `tests/journeys/test_evals_jobs.py` (28) | `settings_for` in `evals/harness.py` builds its own `Settings`, where `stand_in_model` is off, so the scripted model is probably never reached | To do: turn it on there when a `chat_model` is given |
| `tests/local_agents/*` (14, and the Postgres one) | The tests' teammate had no model, so it got the member's own local agent (ADR 0046); a pretend plugin was also called `web` | Fixed in `b4886b3`, not run since |
| `tests/away/test_away_email.py` | The email no longer shows that error sentence | To do: read what it says now, then update the test |
| `tests/files/test_built_in_storage.py` | The storage view gained `serverFull` | To do: add it to the expected answer |
| `tests/checking/test_check_step.py::test_an_invented_link…` | The number check answers before the link check | To do, maybe fixed by later proof commits |
| `tests/tools/test_file_tools.py::test_saving_and_deleting…` | Tool names need their plugin: `files.save`, not `save` | To do |
| `apps/web/e2e`, `apps/web/journeys` | Two unclear selectors | Fixed in `380d7b9`, not run since |

Run `mypy` in `apps/api` and the web's type check too: neither has run on the joined version with the fixes.

## 3. Before it goes live

- **Migrations** are one line after the live head `e6b0c4d92f17`, ending at `9b4e7d2c6a18`. They add tables, nullable columns and one index built without locking.
- **Self-hosters** who rely on AI keys in the server's environment must set `LEND_SERVER_KEYS=true`, or bots without another key stop answering. Put it at the top of the release notes. The public server has no such keys.
- **Offline development** needs `STAND_IN_MODEL=true` for the stand-in model.
- **Nobody has checked:** a real AI provider's key, a real local agent (Claude Code, Codex, OpenCode) in the real desktop app, the new screens in a browser on a phone and in dark mode, or `apps/api/evals` with a real model.
- **A live gap this release closes:** a local agent that goes on from a stopped or failed turn can open a web address without asking, though that turn had read files ([ADR 0042](adr/0042-a-local-agent-that-read-the-computer-asks-before-the-web.md)). The same fix alone is pull request 14, branch `fix/stopped-turn-leak`. If green takes long, deploy that one first from the commit before this release.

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
| evals | 20 everyday jobs scored by code | `apps/api/evals/README.md` |
| e2e | The whole app walked in real Chrome in CI | `apps/web/journeys`, [frontend docs](frontend/README.md) |

Decisions made on the way that aren't obvious from the code: only the computer's owner may approve sending what was read on it; the automatic use of a member's plan happens only for a message a person wrote; a bot may only correct its words after a check, never act again; the "Delete organization" button was removed because it did nothing.

Known limit: built-in storage stops taking files at 600 MB for the whole server, and the table doesn't shrink by itself (`VACUUM FULL file_blobs`, ADR 0039).

## 5. Saved, not in this release

All on GitHub:

- `ng/server-waiting`, `ng/desktop-waiting`, `ng/waiting`: a local agent waits and goes on after the app closes ([ADR 0040](adr/0040-local-turns-wait-and-resume.md)). The web part is green on demo data; the server part isn't built. Contract gaps found: `resumeAt` must be null when unknown; `LocalTurnView` needs `requesterId` and `waitingSince`; saved messages need `waited`.
- `ng/proof-next`: a second opinion on an approval that doesn't fit the request.
- A `wip:` commit at the tip of an `ng/*` branch is unfinished work saved when the session ended, untested and not on `main`. See it with `git show origin/ng/<name>` (`ng/proof` and `ng/search`). `ng/join` holds the whole history behind the one commit on `main`.

After that: a new public home page, smaller photos before upload, `searchesWeb` in Models & keys, roadmap ticks.

## 6. Working on this

- The owner isn't a developer: plain words and short progress reports.
- Never run the API or migrations with the `DATABASE_URL` in `apps/api/.env`: it is a live database. Use `TEST_DATABASE_URL`; Postgres tests empty it, so run one at a time.
- The owner's computer is small (4 cores, 8 GB) and its network slow: run targeted tests there and full runs on GitHub.
- A full run for a branch: open a pull request (the `ng/*` push trigger is only in the old branches' own `ci.yml`).
- Sibling folders `botdesk-wt-*` are git worktrees, one per `ng/*` branch. Remove them after checking that nothing in them is unsaved.
- Waiting on the owner: Claude logo and Anthropic's Commercial Terms; hosting that stays up, needed before about 18 January 2027; an AI key for the 20 jobs.
