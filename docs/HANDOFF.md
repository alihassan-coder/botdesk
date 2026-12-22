# Handoff: where the work stands (2026-12-22, 17:00)

Read this first if you are picking up the work. It says what was just built, what is broken, and what to do next, in order. Delete it when its list is done and [ROADMAP.md](ROADMAP.md) is up to date.

## In one minute

The "next generation" release was built in twelve parallel parts, each reviewed by someone who didn't build it, then joined. It is on `main` **before its tests are green**, because the working session ended.

- **The live site still runs the version before it.** [`deploy.yml`](../.github/workflows/deploy.yml) deploys only after CI passes on `main`. The first green CI on `main` runs the new migrations on the live database and puts all of this live. Treat the change that turns it green as the release.
- **First job: get CI green** (next section). Nothing else should land before that.

The direction: the AI plan people already pay for becomes a team that finishes real work while they're away, and whose work they can trust without checking it themselves ([ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md)).

## 1. Get CI green

The last full run was on `cdcf16f`, before the review fixes were joined: 2,391 of 2,435 SQLite tests passed and 44 failed; 1 Postgres test failed. The joined version with the review fixes has **not** had a full run, so expect a few new ones. Known failures and what we know of each:

| Tests | Cause | Likely fix |
|---|---|---|
| `tests/journeys/test_evals_jobs.py` (28) | `settings_for` in `evals/harness.py` builds its own `Settings`, where `stand_in_model` is off, so the scripted model is never reached | Turn `stand_in_model` on there when a `chat_model` is given |
| `tests/local_agents/test_local_tools.py`: `Plugin 'web' is already registered`, `UNIQUE … bot_tools` (8) | The tests register a pretend plugin called `web`; there is a real one now | Rename the pretend one (`site`), in `_web`, `_having_read`, `_sales_may_post` and the calls |
| `test_local_tools.py`, `test_one_turn_per_chat.py`, `test_local_turn_limits.py`, `test_local_tools_postgres.py`: a teammate stays `pending` or `waiting_desktop` | **Not confirmed.** The teammate `@sales` is made without a model, and since [ADR 0046](adr/0046-the-default-model.md) such a bot may use the member's own plan, so it waits for the desktop too | Check that first. If so, give `@sales` a model with a key in `_with_sales`; if not, it is a real bug in handoffs |
| `test_local_tools.py`: `receipt` where `text` was expected (2) | Replies now carry a receipt part | Update the expected parts |
| `test_one_turn_per_chat.py::test_stopping_the_turn…` | It calls `/runs/{id}/stop`; the route is `/runs/{id}/cancel` | Use `/cancel` |
| `tests/away/test_away_email.py` | A failed run's email no longer shows the raw provider error | Read what it says now, then update the sentence |
| `tests/files/test_built_in_storage.py` | The storage view gained `serverFull` | Add it to the expected answer |
| `tests/checking/test_check_step.py::test_an_invented_link…` | The number check now answers before the link check | May be fixed already by the joined proof commits |
| `tests/tools/test_file_tools.py::test_saving_and_deleting_are_confirmed…` | Tool names need their plugin: `files.save`, not `save` | Use full names |

The browser tests (`apps/web/e2e`, `apps/web/journeys`) failed for two reasons, both changed since and not run again: the model list also holds "Organization default · stand-in-large", and a second approved card is on the demo page.

Also run `ruff check`, `ruff format --check` and `mypy` in `apps/api`, and take `"ng/*"` and its comment out of the `push` trigger in [`ci.yml`](../.github/workflows/ci.yml) once the `ng/*` branches are no longer used.

## 2. Before it goes live

- **Migrations** are one line after the live head `e6b0c4d92f17`, ending at `9b4e7d2c6a18`. They add tables, nullable columns and one index built without locking.
- **Self-hosters** who rely on AI keys in the server's environment must set `LEND_SERVER_KEYS=true`, or bots without another key stop answering. Put it at the top of the release notes. The public server has no such keys.
- **Offline development** needs `STAND_IN_MODEL=true` for the stand-in model.
- **Nobody has checked:** a real AI provider's key, a real local agent (Claude Code, Codex, OpenCode) in the real desktop app, the new screens in a browser on a phone and in dark mode, or `apps/api/evals` with a real model.
- **A live gap this release closes:** a local agent that goes on from a stopped or failed turn can open a web address without asking, though that turn had read files ([ADR 0042](adr/0042-a-local-agent-that-read-the-computer-asks-before-the-web.md)). The same fix alone is pull request 14, branch `fix/stopped-turn-leak`. If green takes long, deploy that one first from the commit before this release.

## 3. What was built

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

## 4. Saved, not in this release

All on GitHub:

- `ng/server-waiting`, `ng/desktop-waiting`, `ng/waiting`: a local agent waits and goes on after the app closes ([ADR 0040](adr/0040-local-turns-wait-and-resume.md)). The web part is green on demo data; the server part isn't built. Contract gaps found: `resumeAt` must be null when unknown; `LocalTurnView` needs `requesterId` and `waitingSince`; saved messages need `waited`.
- `ng/proof-next`: a second opinion on an approval that doesn't fit the request.
- A `wip:` commit at the tip of an `ng/*` branch is unfinished work saved when the session ended, untested and not on `main`. Compare it with `git diff origin/main...origin/ng/<name>`.

After that: a new public home page, smaller photos before upload, `searchesWeb` in Models & keys, roadmap ticks.

## 5. Working on this

- The owner isn't a developer: plain words and short progress reports.
- Never run the API or migrations with the `DATABASE_URL` in `apps/api/.env`: it is a live database. Use `TEST_DATABASE_URL`; Postgres tests empty it, so run one at a time.
- The owner's computer is small (4 cores, 8 GB) and its network slow: run targeted tests there and full runs on GitHub.
- Sibling folders `botdesk-wt-*` are git worktrees, one per `ng/*` branch. Remove them after checking that nothing in them is unsaved.
- Waiting on the owner: Claude logo and Anthropic's Commercial Terms; hosting that stays up, needed before about 18 January 2027; an AI key for the 20 jobs.
