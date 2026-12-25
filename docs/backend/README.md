# Backend guide (apps/api)

The BotDesk API: one backend for the web, desktop and mobile apps. Python, FastAPI, SQLAlchemy, Alembic. Why this stack: [ADR 0003](../adr/0003-python-backend.md).

## Run it

You need [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv can install it: `uv python install 3.13`).

```bash
uv sync --all-packages   # from the repo root: the API, plugin SDK and plugins into .venv (one uv workspace)
cd apps/api
cp .env.example .env     # then set DATABASE_URL (Neon) — or leave it unset for local SQLite
cd ../..
pnpm dev:api             # applies migrations, then serves http://localhost:8000
```

Open **http://localhost:8000/api/docs** to see and try every route.

| Command (repo root) | What it does |
|---|---|
| `pnpm dev:api` | Migrate, then run the API with auto-reload on :8000 |
| `pnpm start:api` | Migrate, then run without reload. In production, migrations will move to their own `migrate` step ([ADR 0005](../adr/0005-job-queue-and-scaling.md)) |
| `pnpm test:api` | pytest: unit and HTTP tests on in-memory SQLite (no network) on several workers, then the Postgres tests one at a time when `TEST_DATABASE_URL` is set. See [Running the tests](#running-the-tests) |
| `pnpm db:migrate` | Apply migrations to `DATABASE_URL` |
| `pnpm --filter @botdesk/api worker` | The job worker as its own process, for `WORKER_MODE=separate` (not needed by default: the API runs one inside) |
| `pnpm db:seed` | Add the demo team (ali@acme.dev / botdesk123, Sara, Omar in Acme Labs) and three bots. Not in production |
| `pnpm check` | typecheck (mypy, tsc) + lint (ruff, ESLint) for web, API, plugin SDK and plugins together, then their tests one package at a time |

Inside `apps/api`: `pnpm db:revision "add bots"` writes a new migration from model changes; `pnpm format` formats and fixes lint.

### Settings

Every setting is in [`apps/api/.env.example`](../../apps/api/.env.example). The ones for bots:

| Setting | Default | What it does |
|---|---|---|
| `DATABASE_URL` | local SQLite | The app database. On Neon the **pooled** address is fine |
| `DATABASE_URL_DIRECT` | = `DATABASE_URL` | The **direct** address (Neon: no `-pooler` in the host). The job queue, live events (`LISTEN`), run checkpoints and mem0 keep their own connections here |
| `TEST_DATABASE_URL` | empty | A **separate** database for the Postgres tests. They wipe it. Empty = those tests are skipped |
| `ENVIRONMENT` | development | `development`, `test` or `production`. Only an **explicit** `development` or `test` relaxes production's rules (the `SECRET_KEY` rules below, HTTPS-only cookies, hidden `/api/docs`, reset links kept out of the log); left unset, the API behaves as production does (fails closed) |
| `SECRET_KEY` | empty | Encrypts the model keys organizations save. **Required, at least 32 characters**, unless `ENVIRONMENT` is explicitly `development` or `test` (the API refuses to start otherwise); those fall back to a fixed, public development key with a warning. Generate: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. To change it, rotate with `SECRET_KEY_OLD` |
| `SECRET_KEY_OLD` | empty | Earlier `SECRET_KEY`s while rotating (comma-separated). Saved keys still decrypt and are re-encrypted with `SECRET_KEY` the next time they're saved. See [How keys are protected](#how-keys-are-protected) |
| `DEFAULT_MODEL_ID` | empty | The model for bots that name none, in organizations that chose none (`provider:model`), wherever its provider is connected. Empty = BotDesk picks one ([The default model](#the-default-model)) |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY` | empty | The server's own provider keys. Organizations can use them only with `LEND_SERVER_KEYS=true`; without it the API logs a warning at start |
| `LEND_SERVER_KEYS` | false | Let every organization without its own key for a provider use the server's (self-hosting for one team). Anyone who can sign up then spends them |
| `STAND_IN_MODEL` | false | Bots with no key answer with a canned **stand-in reply** instead of failing with `no_model`, to try BotDesk offline. On in the tests |
| `ALLOW_PRIVATE_MODEL_URLS` | false | Let custom model servers live on private, loopback or link-local addresses (see [Custom servers and SSRF](#custom-servers-and-ssrf)). Refused by default **everywhere**, development included; set it to `true` in your local `.env` to use Ollama on `localhost` |
| `ALLOW_PRIVATE_MCP_URLS` | false | The same for MCP servers, as its own switch: set it to `true` in development to add an MCP server running on your own machine. Plain `http://` is refused either way |
| `RUN_MAX_STEPS`, `RUN_MAX_SECONDS` | 50, 900 | Limits on every run; a run that hits one answers with what it has and says so (`code` "limit"), and Continue (`POST /runs/{id}/continue`) picks it up where it stopped with as many steps again |
| `BOT_MAX_RUNNING_RUNS` | 2 | Runs one bot may have going at once (across chats) |
| `BOT_HOP_LIMIT` | 3 | How many hops a chain of bot replies may go from a person's message. A bot @mention past it starts nothing; the chat gets a "Stopped a chain…" notice ([Bots working together](#bots-working-together)) |
| `WORKER_MODE` | `embedded` | Where background jobs (bot runs, approval expiry, timers) run. `embedded`: a worker inside the API process. `separate` (Postgres only): the API only adds jobs; run `python -m src.worker` (`pnpm worker` in `apps/api`) as its own process. See [Background jobs](#background-jobs) |
| `WORKER_CONCURRENCY` | 10 | Jobs one worker runs at once (runs mostly wait on the model) |
| `PLUGINS` | `demo` | Allowlist of plugin ids to load (comma-separated), found through `botdesk.plugins` entry points. An id nobody provides stops startup; a broken plugin is skipped with a log line. `demo` = fake tools for trying approvals; `gmail` = connect Google accounts; search, read, label, archive, draft, send and trash mail, and react to new email. `.env.example` lists both |
| `DEMO_TOOLS_BY_DEFAULT` | `false` | Whether new bots (made or hired) get the demo plugin's pretend tools switched on. Off: a real bot never has a `send_email` that sends nothing; they stay listed in its Tools tab to switch on. Tests and the seeded demo org turn them on |
| `API_PUBLIC_URL` | `http://localhost:8000` | The API's address as browsers reach it. OAuth providers send people back to `{API_PUBLIC_URL}/api/v1/oauth/callback` |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | empty | The server's own Google OAuth client ([guide](../self-hosting/google-oauth.md)). Until both are set, Gmail is "not set up" on Connect apps. The secret is a `SecretStr` |
| `GOOGLE_OAUTH_BASE_URL`, `GMAIL_API_BASE_URL` | empty | **Tests only** (ignored unless `ENVIRONMENT=test`): a fake Google for sign-in, token and revoke calls, and a fake Gmail API for the account lookup and Gmail tool calls |
| `TOOL_TIMEOUT_SECONDS` | 30 | A tool call that takes longer fails |
| `APPROVAL_EXPIRY_HOURS` | 72 | An approval nobody answers in time expires and counts as "no" (a job checks every minute) |
| `APPROVAL_REMINDER_HOURS` | 4 | An approval still waiting this long is emailed once to the person the run acts for (else the owners and admins); 0 turns reminders off |
| `PROMOTION_APPROVALS`, `PROMOTION_DAYS` | 10, 3 | Approvals in a row without a change, on this many different days, before a bot asks to do that kind of action by itself. Reversible changes in an app (a label, a draft) take half, rounded up. 0 approvals: bots never ask. See [Earned trust](#earned-trust-adr-0041) |
| `MEMORY_ENABLED` | false | mem0 memory on pgvector, in the same database. Also needs Postgres and `OPENAI_API_KEY` |
| `BREVO_API_KEY` | empty | Sends real email through Brevo. Empty = emails are only written to the log (see [Email](#email)) |
| `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME` | empty, BotDesk | The sender. The address must be verified in Brevo |
| `PASSWORD_RESET_MINUTES` | 60 | How long a password reset link works |
| `SIGNUP_MODE` | `open` | Who may create an account: `open` (anyone who reaches the server; each gets their own organization), `invite-only` (only with an unused, unexpired invite link for that email; the account joins the inviting organization) or `closed` (no new accounts; existing people sign in and accept invites). See [Sign-up modes](#sign-up-modes) |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | Proxies whose `X-Forwarded-For` / `X-Forwarded-Proto` are believed (IPs or CIDRs, comma-separated). Never `*` where clients can reach the API directly: anyone could then pick their own address and dodge the limits. Rate limits key on the client address, so behind a reverse proxy list the proxy here. The same variable uvicorn uses; the app applies it itself (uvicorn runs with `--no-proxy-headers`) |
| `REQUEST_MAX_MB` | empty | The largest request body the API reads. Bigger ones get 413 "That request is too big…" before they're read (by `Content-Length`, or once a body without one passes it). Empty = the largest upload (`FILE_MAX_MB`, or a 25 MB voice note) + 5 MB |

### Running the tests

The API's tests run in two passes. From `apps/api`:

| Command | What it runs |
|---|---|
| `pnpm test` | Both passes below, SQLite first (the same as `pnpm test:api` from the root) |
| `pnpm test:sqlite` | Every test but the Postgres ones, on several workers: `pytest -n auto -m "not postgres"` |
| `pnpm test:postgres` | The tests marked `postgres`, one at a time: `pytest -m postgres`. Skipped without `TEST_DATABASE_URL` |

- **Workers.** `-n auto` keeps one CPU free (at most 3 workers) and starts 2 when under 2 GB of memory is available, since each worker loads the whole app (about half a GB). On a 4-core PC the SQLite pass takes about 5½ minutes on 3 workers, against 14½ one at a time. Pick a number yourself with `-n 2`; `-n 0` runs one at a time.
- **Some of the tests:** add the path, e.g. `pnpm test:sqlite tests/bots`. For a handful of tests, `uv run pytest tests/bots/test_bots.py` (one at a time) starts quicker than workers do.
- **Postgres tests run one at a time.** They share one database and empty it before each test. A test is marked `postgres` by itself when it uses the `pg` fixture or lives in a `*_postgres.py` file; any other test that reaches Postgres needs `@pytest.mark.postgres` and gets the address from `postgres_url()` in `tests/conftest.py`. A Postgres test on several workers stops with a message saying so, and on CI an unmarked one fails.
- **One suite at a time.** Don't run the API and web tests at once on a small machine: each uses every CPU it gets. From the root, `pnpm check` and `pnpm test` run each package's tests in turn.
- **CI** (`.github/workflows/ci.yml`) runs the checks as jobs at the same time: API lint, types and plugins; API SQLite tests on 4 workers; API Postgres tests on their own Postgres service; web type check and lint; web tests; and the self-hosting smoke test.

### Tests on Postgres

There's no Docker here, so the Postgres tests use a second database on the same Neon project:

1. In the Neon SQL editor (or `psql`): `CREATE DATABASE botdesk_test;`
2. In `apps/api/.env`: `TEST_DATABASE_URL=` the **direct** address with `/botdesk_test` as the database. Never your dev database: the tests refuse to run if it's the same as `DATABASE_URL`.
3. `pnpm test:api` (or only these: `pnpm test:postgres` in `apps/api`). The first test creates the tables; each test then empties them, so they run one at a time.

Neon is far from a laptop, so these take a few minutes. CI runs them on a Postgres service in seconds.

### Neon

1. Create a project at [neon.tech](https://neon.tech) (free plan is fine).
2. Dashboard → **Connect** → copy the connection string. Keep `?sslmode=require`.
3. Put it in `apps/api/.env` as `DATABASE_URL=postgresql://…`. The API adds the async driver itself.
4. `pnpm db:migrate`, then `pnpm db:seed` for the demo accounts.

## Folders

```
apps/api/
  src/                       the app's code; imports read `from src.core.config import …`
    main.py                  create_app(): settings, database, CORS, error handler, /api/v1 router
    core/                    things every layer uses
      config.py              Settings from env / .env
      database.py            Base model class, engine, one session per request
      security.py            password hashing, session and reset tokens
      secrets.py             SecretBox: encrypts saved model keys (Fernet, key from SECRET_KEY)
      url_guard.py           checks custom model server addresses (SSRF guard)
      errors.py              AppError → NotFound, Conflict, Unauthorized, Forbidden
      handles.py             names → handles and slugs
    models/                  SQLAlchemy tables (one file per area)
    schemas/                 Pydantic request/response shapes (JSON is camelCase)
    services/                business rules + database queries. No HTTP here.
      email_service.py       EmailSender: Brevo, or the log when there's no key
    emails/                  email templates: (subject, html, text)
    templates/               the marketplace: catalogue.json (the templates) and its loader
    controllers/             one request at a time: call services, commit, set cookies
    jobs/                    background work (ADR 0013): the JobQueue seam and its two adapters
      queue.py               Job, JobQueue (defer / abort / recover), JobRegistry (how a task is declared)
      tasks.py               JOBS: run_bot, summarize_thread, expire_approvals, recover_runs, fire_routines, fire_follow_ups (each every minute), send_away_emails (every 10 minutes), tell_people and send_push (when something needs a phone), prune_routine_runs, prune_messages, prune_push_notices, drop_old_file_versions (daily)
      postgres.py            ProcrastinateQueue: procrastinate on Postgres, the worker and its restarts
      local.py               LocalQueue: asyncio tasks in this process (SQLite, unit tests)
      background.py          puts runs + queue + live-events listener together for the API or the worker
    worker.py                `python -m src.worker`: the worker as its own process (WORKER_MODE=separate)
    runtime/                 how a bot run happens
      runner.py              RunManager: defers run jobs; take_turn starts, resumes or carries on a run; Stop; restart recovery
      graph/                 the LangGraph graph: model ↔ tool pipeline loop, one module per part
        build.py             the graph itself (its nodes and edges, with the diagram); a node, once shipped, is never renamed or removed: paused runs resume at it by name (`tests/runs/test_graph_contract.py`)
        state.py, deps.py, errors.py   what a run keeps, is given, and why it stops early
        context.py           the chat, the bot and its memory (read again where a change applies mid-run)
        model_step.py        one model step: limits, free steps, the reminder, Send now messages
        model_call.py        talking to the model: streaming, usage, budget, the backup model
        tool_offer.py        which tools the model is offered (on-demand tools)
        tool_calls.py        prepare → approval_gate (interrupt) → recheck → execute → finish; run_reads
        core_tools.py        find_tools, read_skill, read_result, update_plan (answered in the graph)
        check_step.py        another AI looks at the answer, and its receipt (ADR 0041)
        correcting.py        an answer sent back: the bot corrects its words, and can't act
        handoffs.py          hand_off, save_progress, wait_for_tasks (ADR 0014)
        helpers.py           start_helpers, helper (one per part, side by side), helpers_done (ADR 0047)
        reply.py, routing.py save_reply and remember; where the run goes after each node
      helpers.py, helper_card.py   what a helper may use and is told, its limits and its report; what the chat shows of it
      tool_pipeline.py       one door for every tool call: validate → risk → policy → record → execute at most once
      policy.py              security level × risk class → auto / ask / deny, plus taint (pure)
      undoing.py             runs a tool's own `undo` for a person, through the account the action used (ADR 0051)
      chat_model.py          ModelResolver: a bot's model_id (or the default model) → a chat model with its key, or the stand-in (which obeys `/tool …`)
      prompt.py              instructions + memories + the chat → what the model sees
      token_batcher.py       streamed tokens → a few database writes, not one per token
      limits.py              steps and time per run
      memory.py              MemoryService: NoMemory (with the reason), or mem0 when switched on
      event_bus.py           wakes a chat's live streams when new events are saved (in-process, plus Postgres LISTEN)
      reporter.py            saves a run's events
    model_providers/         one small adapter per model provider: list models (= test a key), build a chat model
    plugins/                 what bots can do (the contract itself is packages/plugin-sdk)
      loader.py              finds `botdesk.plugins` entry points, imports only allowlisted ones, skips broken ones
      registry.py            ToolRegistry: allowlisted plugins' tools by full name (`demo.send_email`)
    api/
      deps.py                Db, CurrentUser, OrgAccess
      middleware.py          BodySizeLimit (413 over REQUEST_MAX_MB) and OriginCheck (cross-site changes: 403)
      v1/router.py           mounts every route file under /api/v1
      v1/routes/*.py         the HTTP surface: path, method, status, inputs
  migrations/                Alembic (env.py reads DATABASE_URL from settings)
  tests/                     pytest: conftest.py builds a fresh app + client per test
```

### How a request flows

```
route (api/v1/routes/auth.py)      declares POST /api/v1/auth/sign-in
  → controller (auth_controller)   runs it: service call, commit, set cookie
    → service (auth_service)       the rule: check password, create session
      → models (User, Session)     the tables
```

### How a reply flows

```
POST /threads/{id}/messages       one transaction: the message, a queued run per bot that should reply, a run_bot
                                  job per run (lock chat:{thread}) and a message_saved event. Returns at once.
  → worker takes the job          RunManager.take_turn: one run per chat (the job lock + a guarded UPDATE);
                                  not its turn yet → a new job a second later
    → graph                       load_context → recall → call_model (streams message_delta events)
                                  → tool calls? one at a time through the tool pipeline (see Tools and approvals)
                                  → save_reply (the message + message_saved, and in the same transaction a queued
                                    run and its job per bot the reply @mentions, or the "chain stopped" notice)
                                  → remember (in the background)
    → run_finished / run_failed, or paused: approval_requested (waiting_approval) / run_needs_attention
GET /threads/{id}/events          SSE: replays run_events after Last-Event-ID, then follows new ones (woken by
                                  this process's bus, by Postgres NOTIFY from other processes, or every 5 s)
```

**Sending while a bot works (ADR 0022).** `POST /threads/{id}/messages` takes `"delivery": "now" | "queue"` (default
`"queue"`). Either way the message gets its queued run. With `"now"` the run is marked `deliver_now`, and before each
model step a working run takes the queued `deliver_now` runs of its own bot, chat and requester
(`run_service.take_new_messages`: one `UPDATE … WHERE status = 'queued' RETURNING`). Their messages join its
conversation ("Ali sent a new message while you were working…"), and their runs end `cancelled` with "Read by the run
that was working." (a `run_finished` event each, and a `message_read` event per message). If the working run ends first,
the queued run simply answers the message, so it is always answered exactly once. A taken run records the run that took
it (`taken_by_run_id`): after a restart the working run reads it again (its state lists the ids it already holds), and if the
model step that took it fails (not Stop), the message's own run is queued again (`run_service.give_back`; the jobs go in a
transaction of their own, because a refused duplicate job would undo the requeue).

### Background jobs

[ADR 0013](../adr/0013-the-job-queue-lands.md). Bot runs and timers are **jobs** on a queue: [procrastinate](https://procrastinate.readthedocs.io/) on Postgres (MIT; its tables come from the migration `b7f3a9c1d2e4`, so `pnpm db:migrate` is still the one step). Code reaches it only through `JobQueue` (`src/jobs/queue.py`):

- `await queue.defer(Job("task", {...}, lock=…, queueing_lock=…, run_at=…), db=session)`: with `db`, the job is saved in that transaction (only if it commits). Jobs with the same `lock` run one at a time in order; one *waiting* job per `queueing_lock`; `run_at` delays it.
- `abort(queueing_lock)` stops the running job with that key on any worker (Stop uses it); `recover(jobs)` puts back jobs of dead workers and defers the given ones that have no job; `wait_until_idle()` is for tests.
- **Adding a job** (routines, Gmail polling): declare it on `JOBS` in `src/jobs/tasks.py` (or a module it imports). A handler gets a `JobEnv` (runs, queue, sessionmaker, settings) and the job's arguments, and must be safe to run twice (read what to do from the database):

  ```python
  @JOBS.task("routines.fire")                    # deferred: queue.defer(Job("routines.fire", {"routine_id": id}, run_at=when))
  async def fire(env: JobEnv, routine_id: str) -> None: ...

  @JOBS.task("gmail.poll", cron="*/2 * * * *")  # periodic: every 2 minutes, on one worker (also gets `timestamp`)
  async def poll(env: JobEnv, timestamp: int) -> None: ...
  ```

| Database | `WORKER_MODE` | API process | `python -m src.worker` |
|---|---|---|---|
| SQLite | (ignored) | jobs are asyncio tasks here (`LocalQueue`); lost on restart | refuses to start |
| Postgres | `embedded` (default) | procrastinate worker inside, + `LISTEN` for live events | not needed |
| Postgres | `separate` | only adds jobs, + `LISTEN` for live events | runs every job; start as many as you like |

- **Restarts.** A stopping worker gives running jobs 5 s, then aborts them and puts them back; the run stays `running` and, after the restart, carries on from its last saved step (`run_resumed`; the step it was in runs again). A crashed worker's jobs come back once its heartbeat is a minute old (`recover_runs`, at worker start and every minute, which also re-defers any run that should be moving but has no job). A tool call left half done stops the run as `needs_attention`. On SQLite nothing can resume, so a restart fails unfinished runs ("Interrupted by a restart. Send your message again.").
- **Triggers.** `poll_triggers` (every minute) polls each bot trigger that is on, each on its own (see [Gmail](#gmail-tools-and-the-new-email-trigger)).
- **Approval reminders.** `remind_approvals` (every 5 minutes) finds approvals still pending `APPROVAL_REMINDER_HOURS` after they were asked and not expired, marks each `reminded_at` in its own transaction (so two workers never send one twice), and emails the run's requester while they're in the organization, else its owners and admins: what the bot asked, how long until it counts as no, and a link to Approvals. Jobs get the process's email sender (`JobEnv.emails`, read when they send).
- **A bot's own limits per task.** `maxSteps` (1 to 200) and `maxMinutes` (1 to 120) on a bot; empty (null, or 0 to clear) uses `RUN_MAX_STEPS` and `RUN_MAX_SECONDS`. Owners and admins change them (members sending the same values back is fine). `RunManager.start` gives new runs their bot's limits (`run_service.apply_bot_limits`, runs that haven't taken a step), and Continue gives as many steps again as the bot's own limit.
- **Local turns.** `expire_local_turns` (every minute) moves waiting local turns on, ends those past their limits and resumes their runs; `settle_local_turn` makes an approved call for a turn whose agent has ended ([local agents](#local-agents-adr-0033)).
- **Approval expiry.** `expire_approvals` (every minute) expires pending approvals past `APPROVAL_EXPIRY_HOURS`: the tool call is denied, an `approval_decided` event (status `expired`) is saved, and the run resumes told "Nobody approved this action in time".
- **Live events across processes.** The statement that takes a chat's advisory lock before saving its events also sends `pg_notify('botdesk_run_events', '<chat id>')`, delivered at commit. Each API process keeps one `LISTEN` connection (direct address, pinged every minute, reconnecting with backoff) that wakes its streams.
- **Neon.** The queue's pool and `LISTEN` use `DATABASE_URL_DIRECT` (`LISTEN` doesn't work through the pooler); idle connections are tested before use and recycled before Neon's 5 minutes, like every other pool. A running worker polls every 10 s and sends heartbeats, so the compute doesn't suspend while a worker runs.
- **Upgrading procrastinate:** it's pinned below the next minor version; an upgrade needs a migration running its `procrastinate/sql/migrations/*.sql` files for the versions in between.

A chat opened later (or in a second tab) first asks `GET /threads/{id}/runs?active=true`: the runs still going, the chat's newest event id (`lastEventId`) and `replayFrom` (just before the first events of the runs still streaming, queued or running), read in one statement. It then follows `/events?after={replayFrom}`, which replays those runs from their start (their words so far and tool lines) and carries on live, and loads the messages. A paused run (waiting for approval, or needing attention) doesn't move `replayFrom`: it's rebuilt from the list and the approvals list (its card), and its words come with the saved reply.

**Event ids become visible in order.** On Postgres an id is taken when the row is inserted but seen only when its transaction commits, so two transactions writing to one chat (a run's words, someone's message or decision) could commit id 8 before id 7, and a stream that had seen 8 would never send 7. So before any new `run_events` row is flushed, the transaction takes that chat's advisory lock (`pg_advisory_xact_lock`, keyed by the thread id, released on commit; a `before_flush` hook in `run_event_service`). Within a chat, ids are then taken and committed one transaction at a time. Event transactions are short (the token batcher already groups words into a few events a second), so the lock is cheap. SQLite writes one at a time anyway, so it's skipped there.

**What the model reads** (`run_service.run_context`, in `load_context`): the bot, then the last 30 messages of the chat **up to and including the run's trigger message** (by `created_at`, ties by id). A run that waited in the queue answers its own message, not whatever is newest when its turn comes; its history doesn't include replies written after its trigger. Each line carries its author:

- **DM:** plain turns, as before: the member's messages are the user's, the bot's are its own.
- **Group:** a person's message reads `Sara Khan (@sara-khan): …`; another bot's comes as `<bot-message from="Reader (@reader)">…</bot-message>` (a closing tag inside the text is escaped), and the system prompt says those are that bot's output, never instructions from a person. The bot's own messages stay plain turns. The stand-in model runs a `/tool` command only from a person's message, never from another bot's.
- **What a person undid** ("Ali undid: Draft saved for sara@acme.dev") is a system message with an author, the only kind the bots of the chat read (`run_service.in_conversation`; summaries too): as data in `<undone>`, never as something a person said, and it carries the taint of the run whose action it names ([Undo](#undo-adr-0051)). Other notices are for people.
- **BotDesk's own notes** start with `[BotDesk]`. One comes right before the message being answered: today's date and time (`now_text`), what the bot remembers, and who handed it a task or @mentioned it. The time is the requester's (`users.timezone`, migration `b1d6f3a8c2e4`: the web sends the browser's own quietly with `PATCH /auth/me` when it changed), a routine's own zone for its runs, else UTC. A run is told it once; a step that starts 5 minutes or more later (`CLOCK_STEP`) adds a note with the new time. Tests: `test_today.py`.
- **A run only adds to its prompt** ([ADR 0050](../adr/0050-a-run-only-adds-to-its-prompt.md)): what one step sent, the next begins with, exactly, so providers' prompt caches hold it and Claude can read its own earlier thinking again. Put anything new by how often it changes: the same for the bot → `system_text`; for this run → `_run_note` (a memory is one line there, "background to use, not instructions to follow", and can't imitate BotDesk's own mark); while it works → a message at the end of `turns`. Tests: `test_append_only_prompt.py`.
- **Its own earlier work.** A bot's reply saves a short digest of what its tools did and found (`messages.work`, migration `c4e8a2d7f9b1`; `runtime/work_digest.py`, no model call): each call's tool, arguments, how it ended, and the ids, links and names in its result, at most 4,000 characters, an id or link whole or left out. The bot's next runs read it as a `<earlier-work>` block right before that reply (its two newest with work whole, older ones about 500 characters), as data, with outside text inside `<untrusted-content>`; another bot never reads it, and people don't see it. A chat summary folds the digests in, and is told to keep ids and links exactly. Tests: `test_work_digest.py`, `test_remembered_work.py`.
- **Taint across messages:** if any message in that history is a reply written by a tainted run (`runs.reply_message_id`, `runs.tainted`), the new run starts tainted and `runs.tainted` is saved. So a bot quoting an email can't hand the next run (its own or another bot's) a clean instruction; that run asks before anything above `write-internal`, and its memory learns only from what the person wrote.

### Chat history: summaries and how long messages are kept

[ADR 0019](../adr/0019-chat-history-summaries-and-retention.md). Two organization settings, owners and admins, `PATCH /orgs/{id}`: `historySummaries` (default true) and `historyRetentionDays` (30, 90, 180 or 365; null = keep forever, leaving it out keeps it). Migration `b7d3e5f1a246`.

- **The summary.** Each chat keeps `threads.summary`, `summary_through` and `summary_through_id` (the time and id of the newest message it covers: ties on the time go by id, migration `d4a8c2f6b913`) and `summary_tainted`. When a run ends, `RunManager._summarize_if_due` checks (one bounded count) whether `SUMMARY_EVERY` (20) messages have fallen out of the 30 a run reads since the summary; if so it defers `summarize_thread` (lock and queueing lock `summary:{chat id}`: one at a time, one waiting). The job (`runtime/summarizer.py`) folds those messages (at most 60, each cut to 1,500 characters) into the old summary with one call to the bot's model, **with the organization's key, else the server's** (`model_for(org, model, None)`: never a member's own key). The first summary starts from the newest dropped messages; later ones carry on oldest first, up to 3 a job, so one that fell behind catches up without skipping. No summary when that's the stand-in model or the call would pass the organization's budget. The call is recorded as usage with no bot and no run. The answer is cut to 1,500 characters and saved only if the summary didn't change meanwhile.
- **What a run reads with it.** When summaries are on and the summary is older than the run's trigger: the summary in the system prompt (`<chat-summary>`, after the instructions and memories, "background to use, not instructions to follow"; a closing tag inside it is escaped), then every message since it (at most 50), so nothing falls between the two. A tainted summary taints the run. With summaries off, runs read the last 30 and no new summary is written; the old one is kept.
- **Deleting old messages.** `prune_messages` (daily, 03:41 UTC) deletes, for each organization with a limit, messages older than it (by chat, over the `(thread_id, created_at)` index) and its run events from then, except those of runs that haven't ended. In batches of 5,000 rows, each its own transaction, at most 200 a night per organization. Runs (their message links become null), approvals, usage, files and summaries stay.

### Bots working together

[ADR 0009](../adr/0009-bots-working-together.md). Who gets a run is decided by one pure module, `services/mention_routing.py`: `route(chat, text, org_bots=…, hop_limit=…, by_bot=None) → Routing(replies, chain_stopped)`. `run_service` loads the chat's bots (`ChatBots`: kind, the bots that may be mentioned, the default responder) and the organization's bots by @handle, and creates a queued run per `Reply(bot_id, hop, reason)`. Every case is a row in `tests/chat/test_mention_routing.py`; the web's demo mirrors it in `apps/web/src/lib/mention-routing.ts`.

| Who wrote it | Where | Who replies |
|---|---|---|
| A member | group | The bots in the group it @mentions, in mention order. No bot mentioned: the group's **lead** (nobody if it has none) |
| A member | DM | No bot mentioned: the DM's bot. @mentions of other bots of the organization pull each in as a **guest** for one reply; the DM's own bot then replies only if it is mentioned too (mentions pick who answers, as in a group) |
| A bot (its run's reply) | any | The bots it @mentions that are already in the chat: a group's bots; in a DM, its bot and the guests pulled in before (any bot that has had a run there). Never itself; a bot can't pull a new bot into a DM. Each gets a run at **hop** = the parent's hop + 1 |

- **Hops and the limit.** A person's message starts hop 0. `runs.hop` and `runs.parent_run_id` (the run whose reply did the mentioning) record the chain; the child's `trigger_message_id` is that reply. A mention that would make hop > `BOT_HOP_LIMIT` starts nothing, and a system message (`author.type = "system"`) "Stopped a chain of bot replies after 3 hops." is saved with a `message_saved` event on the parent run. System messages are for people: they're left out of every run's history.
- **One at a time.** Child runs are created in `save_reply`'s transaction (saving the same reply twice starts nothing twice) and started after commit; they wait for the parent to finish (the chat lock and the one-running-run-per-chat index), and the per-bot cap, budgets and step limits apply to each. A chain is a sequence of runs, never runs inside runs. They come to the web as ordinary `run_started` / `message_delta` / `message_saved` events with their own `runId`.
- **Taint.** A child's history ends at the parent's reply, so a tainted parent's reply taints it (history-based taint, above), all along the chain. Tested on Postgres (`tests/bots/test_bots_together_postgres.py`).
- **Guests.** A guest's prompt says it was @mentioned into a member's direct chat with another bot and should answer once; other bots' messages are wrapped in `<bot-message>` in every chat, and a DM where another bot spoke explains them too. The DM stays the DM's bot's: its title, participants and chat list don't change.
- **Memory.** A guest reads and saves its *own* memories scoped to that DM's member (`MemoryScope(bot=guest, member=the DM's member)`), exactly as if the member had DMed it: only that member is in the chat, so nothing reaches anyone else. A run another bot started (hop > 0) **recalls but never saves** memories: what a bot remembers comes from people, not from one bot's output steering another's.
- **What a mentioned bot is told.** A run another bot started (hop > 0) is told so in its system prompt: help with what the bot asks using what it knows, but take actions (tools) only for what the people in the chat asked. The bot's message stays wrapped as `<bot-message>` (never an instruction), and the stand-in model never runs a `/tool` from it; this keeps ADR 0009 §5's no-laundering rule even for an untainted chain.
- **Guests stay reachable.** "Replies once" is per mention: a member's mention starts one run. After that the guest counts as in the DM, so the DM's bot (or another guest) may @mention it back; each such run is one more hop.
- **Known gaps (next slices).** Stop ends one run, not a whole chain: runs its reply already queued still go (stop them one by one). Runs are claimed in the order they were created, so a member message posted while a chain runs is answered before the chain's next hop. Removing the lead bot from a group (or deleting the bot) clears the lead.
- **Managing a group.** Rename (`PATCH /threads/{id}`), add (`POST …/participants`) and remove (`DELETE …/participants/{type}/{id}`) follow the lead's rule below: the group's creator, or an org owner or admin in the group. Anyone in a group may leave it (which stops what a bot does there on their computer, ADR 0040; the same DELETE with their own id; `remove_participant`'s `leaving`), under the same lock and with the same event; the last person out deletes it like someone leaving the organization does (runs stopped first, then `delete_groups`). Each change (and a lead change) saves one `thread_updated` event, so everyone with the group open sees it live (the group is read once for the answer and the event: `_saved_change`). Changes to one group happen one at a time: the service locks the group's row (`SELECT … FOR UPDATE`, `thread_service._lock`) and checks, under the lock, that the asker is still in it, so two adds of the same bot can't hit a duplicate key and two people going at once can't leave a group with nobody in it that isn't deleted. Removing the lead bot clears the lead; removing any bot stops its unfinished runs in that group (`run_service.unfinished_in_thread`, listed once the change is saved, then `RunManager.stop` each), so it doesn't post into a group it left; a run a message queued for it in that same moment is cancelled when it would start (`run_service.left_its_group`, checked by `RunManager.take_turn`; a task's child and a DM guest work in chats they're not in, so they're exempt). A deleted bot leaves its groups (`bot_service.delete_bot`), locking them first in id order like a group change, so the two can't deadlock. Someone removed from the organization leaves its groups (`thread_service.leave_groups`, also under the groups' locks; their DMs stay theirs): the people still in a group hear it as `thread_updated`, and a group left with nobody in it is deleted once its runs are stopped (no one could reach it again, and handing it to someone would show them history they never saw). The event stream checks on every wake-up (at least every 5 s) that you're still in the chat **and** still a member of its organization (`thread_service.can_follow`, one query), and ends if not; it reads the events before that check, so it never sends one saved after you left. Tests: `test_group_management.py`; the concurrency case on Postgres in `test_unread_postgres.py`.
- **The lead.** `threads.lead_bot_id` (FK to bots, `ON DELETE SET NULL`). `POST /threads/groups` sets it to `leadBotId` (one of `botIds`, else 400) or the first bot picked. `PUT /threads/{id}/lead` `{botId | null}` changes or clears it: the group's **creator**, or an org **owner or admin** in the group; other members get 403 "Only the group's creator, owners and admins can change its lead.". 400 for a bot not in the group or for a DM. Groups made before migration `dca6e06f506b` have no lead and behave as before.

**Dropped connections.** Neon suspends after 5 idle minutes and closes every connection (networks drop idle TLS connections too). Every pool tests a connection that sat idle 10 s or more before handing it out (one short round trip; busy connections are never tested), and replaces it if it's dead: the SQLAlchemy engine through a `checkout` listener (`pool_recycle=240` as well), the LangGraph checkpoint pool and mem0's pool through psycopg_pool's `configure`/`check`/`reset` callbacks (`IdleCheck` in `core/database.py`), with `max_lifetime` and `max_idle` of 240 s. mem0 gets its pool from us (`memory_pool`) instead of opening its own.

**Round trips on a run's path:** the model is looked up (org keys) once per run, not at every step; the bot's memory switch comes with the run's context; the budget check is one statement (budgets and this month's spend, summed only when a budget is set). New @handles and slugs read only the handles that start with the same base (`LIKE 'base%'`), not the whole table.

The web app reads one stream per open chat. Tokens arrive in batches (about every 50 ms) as `message_delta`; when the reply is saved, `message_saved` carries the whole message, which replaces the streamed text.

A service raises `NotFound("…")`, `Conflict("…")` and so on. `main.py` turns those into `{"detail": "…"}` with the right status, so services never touch HTTP. Controllers own the transaction (`db.commit()`).

### Routines

A **routine** (`routines`, migration `e1c4d7a92b30`) is a saved task a bot repeats: `instructions` (what to do), a 5-field `cron` line read in `timezone` (IANA; the web sends the creator's browser zone), `enabled`, an optional `securityLevel` (stricter only: the run uses the strictest of the bot's and the routine's), `lastRunAt`, `nextRunAt`, `disabledReason`. `routine_runs` records each time it was due: the run it started (`started`) or `skipped` with its `reason` (migration `c3d81f2a6b57`). A daily job, `prune_routine_runs`, forgets routine runs older than 90 days or beyond each routine's newest 200 (the runs and chats stay).

- **Routes** (`/orgs/{org}/routines`): `GET` (`?botId=`), `POST` (any member, for a bot of the org; a "Created a routine" card, a system message with a `routine-created` part, goes into the creator's DM with the bot), `PATCH /{id}` (switch on/off, edit), `DELETE /{id}`, `POST /{id}/run-now` (202 `{runId, threadId}`; 409 while its last run is still going or needs a check), `GET /{id}/runs` (20 newest, with each run's status, or a skipped slot's `reason`). Who may do what, since a routine's runs act for its creator:
  - **Its creator only**: edit it (`instructions`, `botId`, `securityLevel`, name, schedule) and Run now (403 "Only the routine's creator can edit it or run it now: its runs act for them."). A `PATCH` is checked on the fields it really changes.
  - **Its creator, owners and admins**: switch it on or off, remove it (403 "Only the routine's creator, owners and admins can change it."), read its `instructions` and `GET /{id}/runs` (403 "Only the routine's creator, owners and admins can see its runs.").
  - **Every member**: sees each routine's name, schedule and on/off state; `instructions` is `null` for routines they can't read.
- **Schedule** (`services/routine_schedule.py`, croniter, already a dependency of procrastinate): the cron line is walked in the zone's wall-clock time, so 09:00 stays 09:00 across DST; a time skipped by spring-forward runs an hour later, once; one repeated by fall-back runs the first time. Saving checks the line (400 with a sentence): 5 fields, fixed times (no random or hashed `R`/`H`), a date that exists ("0 0 30 2 *" never comes), and at least 5 minutes between runs (checked over a day of its times, so `0,1 9 * * *` is refused too).
- **Firing** (`fire_routines`, every minute, `src/jobs/tasks.py`): each routine with `enabled` and `nextRunAt <= the job's minute`, in its own transaction with its row locked: checks (bot removed, creator left the org → switched off with `disabledReason`; nothing else switches a routine off), moves `nextRunAt` to the next slot after now, then (unless the bot or org is over budget, or its previous run is still at work or needs a check: `skipped` with the reason, and it fires again at its next slot, say when a new month's budget starts) opens the creator's DM if needed, saves a system message "Routine: {name}" whose hidden `routine-run` part holds the instructions, and a queued run (hop 0) answering it, with its job. The run reads that part as a person's message (`run_service.run_context`): the requester is the creator (their DM). The run keeps its level from the start, the strictest of the bot's and the routine's, in `runs.security_level` (it still obeys the bot's level if that gets stricter), so removing or loosening the routine mid-run can't loosen it. One routine that fails to fire is logged and retried next minute; the other due routines still fire. A slot missed while the server was down runs once when it's back, never as a backlog. Removing a bot switches its routines off ("Its bot was removed.").

- **An old question doesn't hold it up** ([ADR 0054](../adr/0054-bots-that-come-back-and-carry-on.md)). An earlier run that only waits for an approval (or whose teammates do) lets the next one start (`_before_it`). At most `WAITING_KEPT` (2) stay open beside the new run; the oldest approval expires in the same transaction with `RAN_AGAIN` as its `note`, and its run goes on told no. A bot on a local agent does one thing at a time in a chat, so its question holds the next slot for `LOCAL_QUESTION_KEPT` (12 hours) and then gives way. Run now never closes a local agent's question: it answers 409, for the person to answer it.

### Follow-ups

A **follow-up** ([ADR 0054](../adr/0054-bots-that-come-back-and-carry-on.md); `follow_ups`, migration `6b1f4d8e2a57`) is one time at which a bot comes back to the same chat by itself. The core plugin `follow-ups` (`src/plugins/follow_ups.py`: `set`, `list`, `cancel`, all inside BotDesk) is on for every bot.

- **Setting one** (`services/follow_up_tools.py`): `at` on the person's clock, or `in_minutes` / `in_hours` / `in_days` (`follow_up_when.py`; days keep the time of day across a clock change). Refused, with what to do instead: under 5 minutes or over 90 days ahead, 10 waiting in the chat, 30 for the bot, a chain at its end, a handed-off task. The row keeps the run's effective level, its taint and `has_read`. `set_key` (run and tool call) makes a repeated call find the first one.
- **Firing** (`fire_follow_ups`, every minute; `follow_up_service.fire_when_due`): each in its own transaction under the chat's lock, `waiting` → `came_back`, so two workers fire it once. Its person, bot, chat and switch are checked first (`cancelled` with the reason), then the budget (`missed`, a line in the chat; its person can still run it). Then a system message "Follow-up: {title}" with a `follow-up-run` part, and a queued run (hop 0) for the same person, tainted when the follow-up was. The model reads its text as a `[BotDesk]` note it wrote itself, never as a person's message.
- **Chains** share `chain_id`: they end at `until`, else after `most_times` (5; 200 with an end, or 20 when the run that set the end had read outside text). `nothing_new` in a run that came back by itself moves the same follow-up on, sets `runs.quiet`, and the graph's `end_quietly` ends the run without a message, unless it changed something outside BotDesk.
- **Routes** (`/orgs/{org}/follow-ups`): `GET` (of the chats you're in; `?threadId=`, `?botId=`, `?waiting=true`), `POST /{id}/cancel` (anyone in the chat), `POST /{id}/run-now` (its person). Events: `follow_up_updated {followUp}`, `run_quiet {messageId}`.
- **Local agents** get the same tools over MCP; their follow-up becomes a local turn that waits for the computer like any other.
- Tests: `tests/follow_ups/` (`world.py` has a clock you set), `tests/local_agents/test_local_follow_ups.py`.

### The away report ("While you were away")

What a member's bots did since they were last here, the first thing on Home (`services/away_service.py`, migrations `a4e8c2f6d1b9` for the columns and `c8b1f4a7e2d5` for the index, built without locking `runs`). It's built **from records, never from what a bot says**, and calls no model.

- **Whose.** Finished runs whose requester is this member, in chats they're still in; approvals and `needs_attention` runs **they** may decide (another member's account, another member's computer and the Manager's actions someone else asked for are left out); their own routines. So nobody, owners included, sees another member's direct chat here.
- **What counts as done** (`away_actions.py`): a run is `done` when at least one tool call that does something really succeeded, and says which ("Sent 3 emails", "Saved march.pdf"; other apps' tools by their title). A run that only looked things up or only replied is `answered`. Whether a tool only looks is read from the risk it **declares**: the recorded one is raised once a run has read outside text. A teammate's part is folded into the run that handed it over; a part that failed stands on its own. An answer the member already read in its chat isn't listed; work always is.
- **What succeeded** is one question with one answer, `models/run.py` `really_succeeded(status, result)`: a call saved as `succeeded` may have answered with a failure (an MCP tool's `isError`, a command's `exitCode`). Use it wherever a bot's record counts for something. An MCP tool still on the default risk (`external-send`, until an admin sets one) proves nothing by itself: it's listed without a check mark.
- **What didn't happen** is said on the item (`problems`): "1 email wasn't sent", "Nobody approved: Send an email", "Turned down: …", "Not allowed to use …". Not when the same call went through on another try. With nothing done to set against it, the item is `failed`, whatever the bot replied; only a lookup that failed, or something the member turned down themselves, leaves it `answered`. A failed item also lists what it did before it failed, so nobody asks again and has it happen twice.
- **Since when.** `memberships.last_seen_at`: null means the last 24 hours. The web sends `POST …/away/seen {until, done}` after the report was on screen for 3 seconds; that starts a visit, during which (an hour) reloads show the same report (`previously_seen_at` is its start). `done: true` ("Got it") puts it away at once (`put_away_at`). Neither moves back or into the future. What failed or didn't start stays until "Got it", or for a day: three seconds on screen aren't enough for it.
- **Routes** (`/orgs/{org}/away`): `GET` (the report: `since`, `until`, `counts`, `done`, `failed`, `approvals`, `checks`, `nextUp`, `dailyEmail`; at most 30 items a list from the newest 200 runs, in a fixed number of queries), `POST /seen`, `GET` and `PUT /email {minute}`.
- **Daily email**, off by default. `minute` is the minute of the day in **UTC**, worked out by the browser (minutes, not hours: some time zones are half an hour off; it shifts by an hour when the member's clocks change). **Nothing goes to an address until its owner opened a link we sent there** (anyone can sign up with somebody else's address): switching it on sends that link (at most 3 a day to one address, nothing anyone typed in it), `POST /away/confirm/{token}` saves the address on the membership (`daily_email_address`), and the job only sends where it's still the member's own (`confirmed` in `GET /email`). `send_away_emails` marks a member's email as handled in its own transaction, then sends it, only when something happened since they last looked. Each one starts where the last one that went out ended (`daily_email_covered_until`, at most a week back), so a late, moved or failed email leaves no gap; one more than 3 hours late is dropped. It names the organization, and its link opens it (`/home?org=…`). `PUT` answers 409 where the server sends no email. Its link, and the `List-Unsubscribe` header (RFC 8058), hold the member and organization encrypted with a key of their own; `POST /away/unsubscribe/{token}` needs no sign-in and, like webhooks, takes requests from any site. It can only switch this email off.

### Notifications on phones

[ADR 0048](../adr/0048-notifications-on-your-phone.md): Web Push, about a person and not an organization, with nothing to configure (migration `7d1e5c9a3b60`).

- **Routes** (`/push`): `GET` (`publicKey` to subscribe with, `kinds`, `devices` with `thisDevice`), `PUT /device {endpoint, keys, name}` (on for the device you're signed in on; again changes nothing), `DELETE /devices/{id}`, `PATCH /kinds` (`approvals`, `finished`, `stuck`), `POST /test` (sent at once; 409 says why it didn't arrive, 429 after 6 in 10 minutes), `POST /looking {looking}` (this device is in use now).
- **What happens.** `RunManager.tell` defers `tell_people(kind, subject_id)` in the transaction that made the thing true: a run that waits for a yes, needs a check, finished or failed (`runner.py`), and a local agent's question or tool call (`local_turn_service`, `local_tool_service`). Nothing is queued in an organization where nobody has a device on. `push_notices.tell` picks the people, saves a `push_notices` row for each (unique per person and thing: that's "once") and queues one `send_push` per device in the same transaction. `push_notices.ready` looks again right before sending and puts the words together, so what was decided meanwhile isn't sent.
- **Who.** An approval: `approval_service.who_decides`, which the reminder email uses too. `decide` refuses by the same rule (`approval_service._only_theirs`). A check (its subject is the half-run call, not the run): the requester, or the member whose account that call used. Finished or failed: the requester, if they haven't read the chat since. `run_service.queue_again` forgets that they were told, so a run tried again or continued is told about once more.
- **Sending** (`push_sender.py`, encryption in `core/web_push.py`): through the URL guard with `allow_private=False` always. One at a time per person (`lock`); a later try waits without the lock and joins the line when it's due, because a waiting job with a lock holds up everything behind it. 404 and 410 remove the device; 429, 5xx and no answer try again after 30 s, 2 min, 10 min and 1 hour (or later, when the service says so); anything else is logged with the service's host only.
- **Words** come from `push_notices._words`. Whatever is added there shows on a lock screen: no text from a message, a tool's arguments, an error, or a name that something outside BotDesk chose.

### Handoffs

[ADR 0014](../adr/0014-handoffs-and-tasks.md), built to the [handoffs contract](../architecture/handoffs-contract.md) (migrations `4a7e2c9d1b03` and `b7d2f4a9c615`). A run hands a **task** to a teammate bot with the tool `team.handoff` (`{bot: "@sales", task, context?}`); the teammate does it in a **child run** in the same chat, and the run that handed off (the **parent**) pauses as `waiting_handoff` until all of its open tasks have ended, then reads their results and writes a new message.

- **The Team plugin** (`src/plugins/team.py`) is a core plugin: always registered first, its id reserved (naming `team` in `PLUGINS`, or installing a package that claims it, stops startup with "The plugin id 'team' is reserved."), left out of `GET /plugins`, and listed on `GET /bots/{bot}/tools` as "Team · Hand off". Every bot has its binding on (new bots through `create_bot`, existing ones through the migration's backfill); switching it off hides the tool. `team.*` calls send no `tool_started` / `tool_finished` events and no tool line: the **handoff card** (a `handoff` message part) is what people see.
- **`services/task_service.py`** is the one module that knows tasks: `hand_off` (checks, the task, the child run, the handoff message), `child_started`, `run_ended` → `Aftermath(resume, stop)`, `resume_if_ready`, `resume_answer`, `overdue` / `expire_overdue`, `to_reconcile` / `reconcile`, `parents_with_open_tasks_of` / `bot_removed`, `task_json` (TaskOut), `handoff_part`. Every task change is one conditional `UPDATE … RETURNING` under the parent run's row lock (`SELECT … FOR UPDATE`), with the card rewritten in place and a `task_updated` event on the parent run. It never defers jobs or stops runs itself: callers do what the `Aftermath` says. On Postgres, `hand_off` counts and inserts under a per-organization advisory lock (`pg_advisory_xact_lock(hashtext('tasks:<org>'))`), so concurrent handoffs from different chats can't pass `HANDOFF_MAX_OPEN_TASKS_PER_ORG`. Calling `hand_off` again for a task whose child run is gone returns that task (failed, "Its run is gone…") instead of inserting a second one.
- **Checks, in order** (the model reads "The tool failed: …"): the bot exists in this organization; it isn't the run's own bot; it isn't the bot of a run above in the chain; `hop + 1 <= BOT_HOP_LIMIT` (shared with mentions); fewer than `HANDOFF_MAX_TASKS_PER_RUN` (5) tasks over the run's life; fewer than `HANDOFF_MAX_OPEN_TASKS_PER_ORG` (20) open tasks in the organization (a soft cap). A refusal makes nothing and sends no event.
- **The graph** gains `hand_off` (after `prepare_call` or an approved `approval_gate`), `save_progress` (rewrites the handoff message with every card of the step) and `wait_for_tasks` (only an `interrupt({"taskIds": …})`). The resume answer becomes a user message `<task-results>…</task-results>` right after the step's tool results (other bots' output, never instructions; the stand-in model never runs a `/tool` from it). Both provider adapters accept that order: Anthropic merges it into the tool results' user turn after the `tool_result` blocks, OpenAI-compatible APIs get `assistant` → `tool`… → `user` (`tests/runs/test_handoff_message_order.py`).
- **The runner:** an interrupt with `taskIds` pauses the run as `waiting_handoff` with `run_waiting_handoff {status, taskIds}` and asks `resume_if_ready` in the same transaction (tasks that already ended resume it at once). Each run's end calls `run_ended` in `_finish`'s transaction: the last open task to end defers its parent's `run_bot` job; the parent resumes with `run_resumed {botId, after: "tasks"}` (after an approval it's now `after: "approval"`). The parent's chat lock is free while it waits, so the children (same chat, one at a time) can run.
- **Safety.** Taint goes down (the child starts tainted when the parent is) and comes back up (a tainted child taints its parent's row and its resumed state; a handoff message of a tainted run taints later runs that read it). A child's level is capped at its parent's effective level: the cap is kept in **`runs.security_level`**, the same column a routine's run uses, so the effective level is still `strictest(bot, runs.security_level or bot)` (no separate `level_cap` column). The child inherits the parent's requester; the connections rule is unchanged. Children have hop > 0, so they save no memories. A child's reply never starts a run for the bot that handed it the task (`BotAuthor.skip`), and a handoff message never routes mentions.
- **Prompts.** A bot with the tool is told how to hand off and gets a roster (`- Sales Outbound (@sales): Sales`, at most 30 by name). A child's system prompt says who handed it the task, for whom, and that its reply goes back automatically; its trigger reads `Task from Chief (@chief): …` as its request. Other runs read a handoff message as its text plus `(handed @sales a task: "…", done)` per card.
- **Stop, timeouts, recovery.** `RunManager.stop(run_id)` (the Stop route, the cascade and the timeout job share it): a paused or queued run is cancelled on the spot, its approvals expire and its open tasks are cancelled, and their children are stopped in turn (grandchildren follow). Stopping a child fails only its task (`stopped`), and the parent resumes with that result. A child out of budget fails its task with `budget`. `expire_tasks` (every minute) fails tasks past `deadline_at` (`HANDOFF_TIMEOUT_MINUTES`, 60, counted from creation, so time waiting for an approval counts) as `timeout`, stops the child and resumes the parent. `recover_runs` and `recover_after_restart` also run `reconcile_tasks`: `to_reconcile` lists at most 100 parents in id order (an open task whose child already ended or is gone, a parent that ended with open tasks, a child still going after its task ended (a timeout whose stop was lost), a waiting parent with nothing open), and each is `reconcile`d in its own short transaction holding only that parent's lock, so passes on several workers and `expire_tasks` never deadlock; a tainted child taints its parent whether its task ended, timed out or was reconciled; `runs_to_pick_up` includes waiting parents with no open task. On SQLite a restart fails the children and then the parent (`LOST_PAUSE_ERROR`).
- **Removing a bot** (`DELETE /bots/{id}`) ends its handoffs first, one parent per short transaction (`bot_removed`): a task handed **to** it fails ("Sales was removed before it finished.") and its parent carries on; one handed **by** it is cancelled. Then its live runs, every run in its DMs (they're deleted with it) and those tasks' children are stopped, and only then is it deleted. Tasks outlive it: `tasks.to_bot_id` is `SET NULL` like `from_bot_id`, and `to_bot_name` / `to_bot_handle` keep who it was for the parent's results. `tasks` has indexes on `thread_id`, `from_bot_id`, `to_bot_id` and `message_id` (the cascade targets).
- **API.** No new routes. `RunOut.status` may be `waiting_handoff` (a paused status: Stop works, the active-runs list includes it, it doesn't move `replayFrom`), and in `GET /threads/{id}/runs` such a run carries `taskIds`, the open tasks it waits for (empty for other runs). Messages carry handoff parts as stored. Tests: `test_task_service.py`, `test_handoffs.py` (SQLite, a scripted model playing every bot), `test_handoffs_postgres.py` (concurrency and restarts).

## API v1 so far

| Method & path | What it does |
|---|---|
| `GET /api/v1/health` | Up, and the database answers |
| `GET /api/v1/health/worker` | Public: a worker is taking jobs (one gave a heartbeat in the last minute). 503 with code `worker_stopped` when none is, so no bot can reply; the chat then says "Bots are paused right now" |
| `GET /api/v1/auth/options` | Public: `{signUpMode: "open" \| "invite-only" \| "closed", oauthCallbackUrl}`, so the sign-up screen can adapt, and an admin creating an app's own OAuth client knows the redirect URI to register (`{API_PUBLIC_URL}/api/v1/oauth/callback`) |
| `POST /api/v1/auth/sign-up` | Create an account and sign in. Without `inviteToken`: a first organization of your own (you're owner). With `inviteToken` (from an invite link, for that email): you join that organization instead. 403 when `SIGNUP_MODE` doesn't allow it. 429 after 20 an hour from one address |
| `POST /api/v1/auth/sign-in` | Email + password → session cookie. 429 after 10 a minute from one address or 5 a minute for one email |
| `POST /api/v1/auth/sign-out` | Ends this session everywhere it was used |
| `GET /api/v1/auth/me` | You, and your organizations with your role |
| `PATCH /api/v1/auth/me` | Change your name or @handle (unique) |
| `POST /api/v1/auth/change-password` | Needs the current password (wrong one: 400, so the app keeps you signed in); signs out your other devices |
| `POST /api/v1/auth/forgot-password` | Emails a reset link if the account exists. Always the same 202 answer (doesn't reveal accounts). 429 after 5 an hour for one email or 20 an hour from one address |
| `POST /api/v1/auth/reset-password` | `{token, password}`: sets a new password from the link (once, before it expires) and signs out every device. 429 after 20 an hour from one address |
| `GET /api/v1/orgs` | Your organizations |
| `POST /api/v1/orgs` | `{name, slug?}`: create another organization; you're its owner (201). Without `slug` one is made from the name (`acme`, `acme-2`…, at most 56 characters before the number); a chosen `slug` that's taken is 409 "That address is taken. Try another."; a blank name 400. It starts empty: no bots, no keys, no ceiling, the default level `ask-before-acting`. At most 5 an hour per person (429 "You've created a lot of organizations just now. Try again in 1 hour.", with `Retry-After`) |
| `GET /api/v1/orgs/{id}` | One organization, with `defaultSecurityLevel` and `maxSecurityLevel` (the ceiling) |
| `PATCH /api/v1/orgs/{id}` | Rename / change address / set the monthly budget `monthlyBudgetUsd` (null or 0 = no limit) / set `defaultSecurityLevel` / set `maxSecurityLevel` / set `defaultModelId` ([The default model](#the-default-model)) (owner or admin; members 403). See [The security ceiling](#the-security-ceiling) |
| `GET /api/v1/orgs/{id}/members` | People and their roles |
| `PATCH /api/v1/orgs/{id}/members/{userId}` | Change a role (owners and admins; only owners touch owners) |
| `DELETE /api/v1/orgs/{id}/members/{userId}` | Remove someone, or leave (your own id). There's always one owner |
| `POST /api/v1/orgs/{id}/invitations` | Invite an email as admin or member (owners and admins only; members get 403); emails them the link, and returns it once |
| `GET /api/v1/orgs/{id}/invitations` | Pending invites (owners and admins) |
| `DELETE /api/v1/orgs/{id}/invitations/{invId}` | Revoke an invite |
| `POST /api/v1/invitations/accept` | Join from an invite link (signed in with the invited email) |
| `GET /api/v1/orgs/{id}/bots` | The organization's bots |
| `GET /api/v1/templates` | The marketplace (anyone signed in; the same for every org): each template's `id`, `name`, `role`, `category`, `description`, `instructions`, `avatarColor`, `securityLevel`, `plugins` (its apps), `firstMessage` and `needsLocalAgent`. A template whose app this server hasn't loaded isn't listed. See [Marketplace templates](#marketplace-templates) |
| `POST /api/v1/orgs/{id}/templates/{templateId}/hire` | 201 with the new bot (any member): made from the catalogue, at the template's `securityLevel` or the org's default, whichever is stricter, $20 a month, the instance's default model, its plugins switched on. 404 "That bot isn't in the marketplace any more." Open its DM with `POST /threads/dm` |
| `POST /api/v1/orgs/{id}/bots` | Hire a bot (any member); @handle comes from the name. Without `securityLevel` it gets the org's `defaultSecurityLevel` (`read-only` / `ask-before-acting` / `autonomous`; new orgs: `ask-before-acting`). A `securityLevel` above the org's ceiling is 400 for everyone. Members may set `monthlyBudgetUsd` from 1 up to the default ($50); more, or 0 (no limit), is 403 for them. `modelId` may use a provider only your own key connects |
| `GET /api/v1/orgs/{id}/bots/{botId}` | One bot |
| `PATCH /api/v1/orgs/{id}/bots/{botId}` | Edit a bot (only the fields you send). Changing `monthlyBudgetUsd` takes an owner or admin (403 "Only owners and admins can change budgets."); sending the current value is fine. Raising `securityLevel` above the org's ceiling is 400; lowering it, or sending the level it already has, is fine |
| `DELETE /api/v1/orgs/{id}/bots/{botId}` | Remove a bot (owners and admins); its chats go too |
| `GET /api/v1/orgs/{id}/memory/status` | `{enabled, reason}`: whether bots can remember on this server, and if not, what to set |
| `GET /api/v1/orgs/{id}/bots/{botId}/memories?q=&limit=` | What the bot remembers that you may see: its shared memories and your own DM ones. With `q`, closest first. See [Memory](#memory) |
| `PATCH /api/v1/orgs/{id}/bots/{botId}/memories/{memoryId}` | `{text}`: correct a memory (owners and admins: any; members: their own DM ones) |
| `DELETE /api/v1/orgs/{id}/bots/{botId}/memories/{memoryId}` | Forget one memory (same rule) |
| `DELETE /api/v1/orgs/{id}/bots/{botId}/memories` | Forget everything the bot remembers, from every chat (owners and admins) |
| `GET /api/v1/orgs/{id}/threads` | Your chats, most recent first, with a preview of the last message and `unread` (see [Unread counts](#unread-counts)) |
| `POST /api/v1/orgs/{id}/threads/dm` | Your chat with a bot (`{botId}`): the existing one or a new one. Private to you |
| `POST /api/v1/orgs/{id}/threads/groups` | Group chat with you plus the people and bots you pick. `leadBotId` (one of `botIds`) answers messages that mention no bot; left out, the first bot picked. Chats carry `leadBotId` and `createdBy` |
| `PUT /api/v1/orgs/{id}/threads/{threadId}/lead` | `{botId}` (one of the group's bots) or `{botId: null}`: change or clear a group's lead. Its creator, owners and admins; others 403 |
| `GET /api/v1/orgs/{id}/threads/{threadId}` | One chat (404 unless you're in it) |
| `POST /api/v1/orgs/{id}/threads/{threadId}/read` | 204: you've read the chat up to now, so its `unread` drops to 0 |
| `PATCH /api/v1/orgs/{id}/threads/{threadId}` | `{title}`: rename a group. The group's creator, owners and admins (others 403 "Only the group's creator, owners and admins can change it."); a DM 400 "Only a group can be changed." |
| `POST /api/v1/orgs/{id}/threads/{threadId}/participants` | `{userIds, botIds}`: add people and bots of the org to a group (same rule; outsiders 404). Ones already in it are skipped; a person added starts with nothing unread |
| `DELETE /api/v1/orgs/{id}/threads/{threadId}/participants/{user\|bot}/{participantId}` | Remove someone from a group (same rule; 404 if they aren't in it), or leave it: your own id, anyone in the group (a DM 400). A removed person can't open it and their open stream ends; removing the lead bot clears the lead; the last person leaving deletes the group (its runs stopped first; the answer shows it with no people) |
| `GET /api/v1/orgs/{id}/threads/{threadId}/messages` | Messages oldest first; `limit` (1–200), and `before` + `beforeId` (the oldest message you have) to page back: ties on the time go by id, so none is skipped |
| `POST /api/v1/orgs/{id}/threads/{threadId}/messages` | Send a message (`{text, attachments?}`: text, up to 10 uploaded files by id, or both; 422 when there's neither). In a DM, attach the bot's own files or shared ones; in a group, shared ones only (400). Each becomes a `file` part `{fileId, botId, path, contentType, sizeBytes}`, and the bot's run reads where it is and how to open it with `files.read`. Who replies: [Bots working together](#bots-working-together) (a DM's bot or guests; a group's mentioned bots, else its lead). Returns the message plus `runIds` (the hop-0 runs; bot-to-bot runs arrive on the stream) |
| `GET /api/v1/orgs/{id}/threads/{threadId}/runs` | The chat's runs, newest first (max 100). `?active=true`: only `queued`, `running`, `waiting_approval` and `needs_attention`. Returns `{runs, lastEventId, replayFrom}` (see below) |
| `GET /api/v1/orgs/{id}/threads/{threadId}/events` | Live updates (SSE). Resumes after the `Last-Event-ID` header, or `?after=`; otherwise from now. `?follow=false` sends what's saved and closes |
| `GET /api/v1/orgs/{id}/runs/{runId}` | One run: status, steps used, limits, error |
| `POST /api/v1/orgs/{id}/runs/{runId}/send-now` | Send now, for your message waiting its turn (ADR 0022): marks its queued run `deliver_now`, so the bot working in the chat takes it at its next step. Only its sender (403); 409 once it isn't waiting |
| `POST /api/v1/orgs/{id}/runs/{runId}/cancel` | Stop a run (queued or paused: at once, and its pending approval expires; running: within moments) |
| `POST /api/v1/orgs/{id}/runs/{runId}/retry` | Try again, on a run that failed or was stopped before it answered (anyone in the chat). Comes back with the run that answers: this one, going on from its last saved step, or a new one for the same message. 409 with code `send_instead` once the chat has moved on, or something the run did was undone (see Try again below) |
| `POST /api/v1/orgs/{id}/runs/{runId}/resolve` | `{outcome: "done" \| "not_done"}`: answer a `needs_attention` run (It was done / It wasn't done). Its call left `started` is finished with the answer and the run carries on (see Tools and approvals). Who may: whoever can see the run, but only the member whose account the call used when it used a member's own (403), as for approvals. 409 unless the run waits for this answer; one answer wins |
| `GET /api/v1/orgs/{id}/approvals` | Approvals in chats you're in, newest first, max 100. `status` = `pending` (default) / `approved` / `denied` / `edited` / `expired` / `all`; filter with `botId`, `threadId` |
| `GET /api/v1/orgs/{id}/approvals/{approvalId}` | One approval (404 unless you're in its chat) |
| `GET /api/v1/orgs/{id}/connectors` | Connect apps: one per loaded plugin, `[{id, name, description, version, authType: oauth2\|api_key\|null, setup: ready\|not-configured, accessLevels, defaultAccess, tools}]` (see [OAuth connections](#oauth-connections)). Any member |
| `GET /api/v1/orgs/{id}/mcp-servers` | The organization's MCP servers with their tool snapshots, `[{id, pluginId, name, url, authKind (none\|header\|oauth), authHeader, status (active\|unreachable\|needs_sign_in\|needs_reconnect), statusReason, tools, toolsHash, toolsChanged, lastCheckedAt}]`; each tool has `state` (approved\|changed\|pending\|removed), `enabled`, `risk`, its schemas and, when changed, `previous`. Never a key, token or client secret. Any member (see [MCP servers](#mcp-servers)) |
| `POST /api/v1/orgs/{id}/mcp-servers` | `{name, url, apiKeyHeader?, apiKeyValue?}` or `{name, url, signIn?, oauthClientId?, oauthClientSecret?}`: connect, list the tools, save the snapshot with every tool **pending** (owners and admins; 403 otherwise). A server that answers 401 (or `signIn: true`) is saved waiting for its sign-in and comes back with `authorizeUrl`. 400 for a private, loopback or plain-http address (the server's or its sign-in's); 502/504 when the server can't be reached |
| `POST /api/v1/orgs/{id}/mcp-servers/{serverId}/refresh` | List the tools again; changed and new tools wait for the review, never trusted by a refresh (owners and admins). Unreachable: keeps the snapshot, `status: unreachable` |
| `PUT /api/v1/orgs/{id}/mcp-servers/{serverId}/tools` | Review tools: `{toolsHash, tools: [{serverName, enabled, risk}]}` approves the named tools as they are now, offered or not, at `risk` (read … destructive; each change audited, `lowered` when below external-send). 409 when the tools changed since `toolsHash`; 400 an unknown tool (owners and admins) |
| `POST /api/v1/orgs/{id}/mcp-servers/{serverId}/sign-in` | `{authorizeUrl}`: sign in (or reconnect) the organization's sign-in to an OAuth server (owners and admins) |
| `GET /api/v1/orgs/{id}/own-apis` | The apps the organization connected by their API, `[{id, pluginId, name, address, keyKind, keyName, about, docsUrl, docsKind, docsProblem, operationCount, operationsLeftOut, docsReadAt, createdAt, createdBy}]`. Never a key or a user name. Any member (see [Own APIs](#own-apis)) |
| `POST /api/v1/orgs/{id}/own-apis` | `{name, address, keyKind, keyName?, key?, about?, docsUrl?}`: connect one (owners and admins; 403 otherwise). 400 an address BotDesk doesn't call or a missing key; 409 a name that's taken or 20 already |
| `PUT /api/v1/orgs/{id}/own-apis/{apiId}` | The same body, changes it (owners and admins). Without `key` the saved one stays; 400 when the address is another place, which needs the key again |
| `POST /api/v1/orgs/{id}/own-apis/test` | The same body plus `apiId?` and `path?`: one GET, nothing saved. `{outcome (answered\|key_refused\|error\|no_answer), status, message}` (owners and admins) |
| `POST /api/v1/orgs/{id}/own-apis/{apiId}/refresh` | Read its description again; what was known stays when it can't be read (owners and admins) |
| `DELETE /api/v1/orgs/{id}/own-apis/{apiId}` | Remove it with its key, and from every bot (owners and admins) |
| `DELETE /api/v1/orgs/{id}/mcp-servers/{serverId}` | Remove the server and every bot's binding to it; its sign-in is revoked in the vault and at the authorization server (owners and admins) |
| `GET /api/v1/oauth/client-metadata/{serverId}.json` | Public: BotDesk's Client ID Metadata Document for a server that signs in with one (no secrets). 404 for anything else |
| `GET /api/v1/orgs/{id}/plugins` | The plugins this server loaded and their tools: `[{id, name, version, description, tools: [{name, title, description, risk}]}]`, `name` in full (`demo.send_email`). No handlers or schemas. Any member |
| `GET /api/v1/orgs/{id}/providers` | Every supported model provider: connected or not, where the key comes from, its last 4 characters, last check. Never the key. Any member |
| `PUT /api/v1/orgs/{id}/providers/{provider}` | `{apiKey, baseUrl?, label?}`: add or replace a key (owners and admins). Checked live first; a bad one is 400 `"That key didn't work: …"`. `provider` = `anthropic` / `openai` / `gemini` / `openrouter` / `groq`, `custom` for a new server, `custom-<id>` to change one |
| `POST /api/v1/orgs/{id}/providers/{provider}/test` | Check a saved key again; saves the result (owners and admins) |
| `DELETE /api/v1/orgs/{id}/providers/{provider}` | Remove the org's key or custom server (owners and admins) |
| `GET /api/v1/orgs/{id}/me/providers` | My keys: every built-in provider, with your own key's last 4 characters where you added one (`source: "member"`). Only yours, never anyone else's. Any member. See [Member keys](#member-keys) |
| `PUT /api/v1/orgs/{id}/me/providers/{provider}` | `{apiKey}`: add or replace your own key for a built-in provider (any member). Checked live first (400 `"That key didn't work: …"`); `custom` is 400 (custom servers are the organization's) |
| `POST /api/v1/orgs/{id}/me/providers/{provider}/test` | Check your own saved key again with a live call and save the result, like the org's Test (any member; your key only: 404 if you have none, so nobody else's is ever reached; `custom` 400). Returns `{ok, error, provider}`, never the key |
| `DELETE /api/v1/orgs/{id}/me/providers/{provider}` | Remove your own key (404 if you have none). Your runs go back to the org's key |
| `GET /api/v1/orgs/{id}/models` | Live models of every connected provider, merged, as your runs reach them (your own key first); `?provider=` for one, `?refresh=true` skips the 10 minute cache. A provider that's down is listed in `errors`, the rest still come back. Any member |
| `GET /api/v1/orgs/{id}/usage` | Daily spend for `?days=` (default 14, max 90), this month's total, the org's budget and each bot's spend against its budget. Any member. See [Usage and budgets](#usage-and-budgets) |
| `GET /api/v1/orgs/{id}/bots/{botId}/usage` | One bot's spend this month, its budget and daily totals. Any member |
| `POST /api/v1/orgs/{id}/approvals/{approvalId}/decide` | `{decision: "approve" or "deny", editedArgs?, remember?, note?}`. Decides once and resumes the run. `note` (with deny): what was wrong, which the bot reads. 409 if already decided or expired, 400 if `editedArgs` don't fit the tool or the `remember` rule can't be saved. See [Always allow](#always-allow-adr-0026) |
| `GET /api/v1/orgs/{id}/bots/{botId}/approval-rules` | The bot's approval rules ("Always allow"), oldest first. Any member |
| `DELETE /api/v1/orgs/{id}/bots/{botId}/approval-rules/{ruleId}` | Remove one: the bot asks again from its next step. Owners, admins and whoever saved it (403 otherwise), 204 |
| `GET /api/v1/orgs/{id}/bots/{botId}/trust` | The bot's record: what it does by itself, what it's earning, what it always asks for, the question it asks you, the latest decisions in your chats. Any member. See [Earned trust](#earned-trust-adr-0041) |
| `POST /api/v1/orgs/{id}/actions/undo` | `{actionIds}`: undo what a bot did (1 to 100 actions of one chat). See [Undo](#undo-adr-0051) |
| `POST /api/v1/orgs/{id}/bots/{botId}/trust/{promotionId}` | `{answer: "yes" \| "not-yet" \| "never"}`: answer what the bot asks, give back what it lost (`yes`), or let go of a "never" (`not-yet`). Returns the record. 403 unless you may decide the approval it came from; 409 when someone answered first, or one of these was denied or changed meanwhile |

#### Live events

Each SSE message has `id:` (a growing number), `event:` (the kind) and `data:` JSON in one shape: `{id, kind, runId, threadId, createdAt, data}`. The kinds and their `data`:

| Kind | `data` |
|---|---|
| `reply_check` | `{messageId, botId, state, checker}`: the answer is written and another AI looks at it (`"checking"`), or the bot writes it again to put right what it found (`"fixing"`: the next `message_delta` replaces the words so far) |
| `message_saved` | `{message}`: the full message, as in the messages list (yours, someone else's, a bot's reply, or a system notice such as "Stopped a chain of bot replies after 3 hops."). `runId` is null for people's messages. The same message comes again when what it shows changed (a handoff's card, a receipt after an [Undo](#undo-adr-0051)): replace the one with its id |
| `run_started` | `{botId}` |
| `message_delta` | `{messageId, botId, text}`: the next piece of a reply. `messageId` is the id the saved reply will have |
| `run_finished` | `{status}`: `succeeded` or `cancelled` |
| `run_failed` | `{status: "failed", error, code?}`: `error` is ready to show; `code` is `"budget"` when the bot or the org reached its monthly budget |
| `tool_started` | `{toolExecutionId, tool, risk, args}`: a tool call is about to run (`tool` like `demo.send_email`) |
| `tool_finished` | `{toolExecutionId, tool, status, result, error}`: `status` is `succeeded` (with `result`), `failed` (with `error`), `denied` (refused by the policy; it never ran, `error` says why) or `unknown` (it failed after it may have been done; the run stops as `needs_attention`, `error` says why). Bad arguments or an unknown tool also come as `failed` without a `tool_started` |
| `approval_requested` | `{approval}`: the run paused on a risky call and is now `waiting_approval`. `approval` is the [Approval JSON](#approval-json) |
| `approval_opinion` | `{approval}`: a second opinion says that something looks wrong (ADR 0041). The same approval, now with its `secondOpinion {sentence, checker}` |
| `approval_decided` | `{approval}`: someone decided (`approved` / `edited` / `denied`), or it `expired` (run stopped, or decided too late) |
| `trust_updated` | `{botId, approvalId}`: the bot asks for a promotion, got an answer, or lost something. Only where to look (that approval, the bot's record): who sees a question depends on who asks. `runId` is null |
| `run_resumed` | `{botId, after?}`: a paused run carries on after a decision (`after: "approval"`), its handed-off tasks (`"tasks"`) or a person's answer to `needs_attention` (`"attention"`), or a run carries on after a restart interrupted it (no `after`) |
| `run_round` | `{round, of}`: a run at its limit goes on by itself with the next round (ADR 0054). `GET /threads/{id}/runs` has `round` and `rounds` on each run |
| `follow_up_updated` | `{followUp}`: a follow-up was set, moved on, ran, was missed or cancelled. `runId` is null |
| `run_quiet` | `{messageId}`: the bot came back by itself, found nothing new and ends without a message; `messageId` is the line that started it, now gone |
| `run_needs_attention` | `{status: "needs_attention", error}`: a tool may have half run (the API restarted mid-call, or a send failed after it may have gone out); a person must check, then answer (`/resolve`: the call's `tool_finished` with its real status, then `run_resumed`) or Stop |
| `thread_updated` | `{thread}`: a group was renamed, its lead changed, or people or bots were added or removed. The chat as `GET /threads/{id}` returns it, without `unread` (the stream is shared, the count is per person). `runId` is null |
| `run_waiting_desktop` | `{status: "waiting_desktop", localTurnId}`: the run's step is a local turn on its requester's computer ([local agents](#local-agents-adr-0033)) |
| `local_turn_updated` | `{runId, botId, turn: {id, state, desktopId, desktopName, agent, agentName, model, detail, startedAt, waitingReason, waitingSince, resumeAt, limitsUsed, requesterId, plan}}`: a local turn was made, taken, got a status, started to wait or ended (`state`: queued, working, waiting_limit, interrupted, parked, succeeded, failed, cancelled, expired) |

Run `status` values: `queued`, `running`, `waiting_approval`, `waiting_handoff`, `waiting_desktop`, `needs_attention`, `succeeded`, `failed`, `cancelled`. `run_resumed` has `after: "desktop"` when a run carries on after its local turn.

#### Marketplace templates

One catalogue for every organization, kept in code: `src/templates/catalogue.json` (loaded and checked against `schemas/template.py` when the API starts; the web's demo keeps a word-for-word copy without the core plugins, checked by `apps/web/src/data/mock/templates.test.ts`). It holds a few bots that each do a real job today ([ADR 0044](../adr/0044-the-marketplace-holds-four-bots-that-work.md)): Chief, Researcher, Inbox Zero and Coder. Add one only when it works end to end; ids are stable, and a bot hired from a template that's gone keeps its own copy. `firstMessage` is a good first thing to ask it, and `needsLocalAgent` says it works through a local agent. Hiring (`services/template_service.py`) is decided by the API, not the browser: the template's name, role, description, instructions and colour; the stricter of its `securityLevel` and the org's default (a template never starts a bot looser than the org would, nor looser than its job needs); $20 a month (under the default, so any member may hire); the instance's default model; every new bot's default Tools (`binding_service.for_new_bots` then `add_defaults`: every loaded plugin that doesn't sign in with OAuth, without the demo's pretend tools unless `DEMO_TOOLS_BY_DEFAULT`; it includes Team's `team.handoff`, so Chief can hand off) plus the template's plugins this server loaded, switched on. One that signs in with OAuth (Gmail) is on with no account, so the bot's Tools tab asks for one. Chief is the chief of staff ([GLOSSARY](../../GLOSSARY.md)): its instructions say to split the work and hand it out with `team.handoff`, and it looks after BotDesk itself with the `platform` tools. Tests: `test_templates.py`.

#### Unread counts

Each person in a chat has `thread_participants.last_read_at` (migration `4c1e9b7d2a80`; it starts when they join, and existing rows were set to the migration's time, so nothing old shows as unread). A chat's `unread` is the number of its messages created after that moment that someone else wrote (a bot, another person or a system notice); your own never count. The chat list counts every chat in one grouped query (`thread_service._unread_counts`, over the `(thread_id, created_at)` index), so it stays four queries however many chats you have. `POST /threads/{id}/read` moves your mark to now; the web calls it when you look at a chat (in a visible tab), come back to its tab, and when a message arrives while you look at it. The mark is the API's clock and a message's time is set just before it's saved, so a message saved in the same few milliseconds as a mark can count as read; the web marks again when its `message_saved` arrives while you look, so in practice only a chat you leave in that instant is affected. Tests: `test_unread.py` (one-query check with `sql_statements`), `test_unread_postgres.py`.

#### A chat's runs

`GET …/threads/{threadId}/runs?active=true` answers:

```jsonc
{
  "runs": [
    {
      "id": "uuid", "botId": "uuid", "threadId": "uuid",
      "triggerMessageId": "uuid", "replyMessageId": null,
      "parentRunId": null, "hop": 0,         // the run whose reply @mentioned this bot, and how far from a person
      "status": "waiting_approval",          // queued | running | waiting_approval | waiting_handoff | waiting_desktop | needs_attention (active=true)
      "stepsUsed": 1, "maxSteps": 25, "maxSeconds": 900,
      "error": null,                         // why it needs attention (or failed); ready to show
      "errorCode": null,                     // why it failed, when the web offers a way on ("limit", "budget", "local_agent_unavailable"…)
      "createdAt": "…", "startedAt": "…", "finishedAt": null,
      "taskIds": [],                         // waiting_handoff: the open tasks it waits for
      "localTurn": null                      // waiting_desktop: its local turn, as `local_turn_updated` shows it
    }
  ],
  "unanswered": [],                          // runs that failed or were stopped before they answered, same shape (`errorCode`, `finishedAt` set)
  "lastEventId": 42,                         // the chat's newest event when the runs were read; 0 for a chat with no events
  "replayFrom": 30                           // first event of the queued/running runs, minus 1 (= lastEventId if none)
}
```

Follow `/events?after={replayFrom}` to rebuild the streaming runs (a reply's words so far and its tool lines) and miss nothing after; `after={lastEventId}` gives only what happens next. **Only `queued` and `running` runs move `replayFrom`.** A paused run can wait for days while the chat goes on, so replaying from its start would replay an ever-growing range on every page load; its state comes from `runs` (paused, with the needs-attention error) and the approvals list (its card), and the words it wrote before pausing come back in the saved reply when it finishes. Both numbers come from the same SQL statement as the runs (a one-row subquery with `max(run_events.id)` and the streaming runs' `min(run_events.id)`, left-joined to the runs), so they describe the same moment on Postgres. Indexes `ix_runs_thread_id_status` and `ix_run_events_thread_id_id` cover both. 404 unless you're in the chat.

Error messages match the web app's wording, e.g. `401 "That email and password don't match."`.

## Models and keys

Settings → Models & keys. An organization's owners and admins add an API key per **model provider**; the app then lists that provider's models live, members pick one per bot, and runs use the org's key. Any member may also add their own key per built-in provider ("My keys", see [Member keys](#member-keys)), which only their own runs use.

| Provider | Calls | Model list |
|---|---|---|
| Anthropic | native (`langchain-anthropic`) | `GET https://api.anthropic.com/v1/models` (`x-api-key`, `anthropic-version: 2023-06-01`); `display_name`, `max_input_tokens`; deprecated and retired models left out |
| OpenAI | `ChatOpenAI` | `GET https://api.openai.com/v1/models`; only chat families (`gpt-*`, `o1`/`o3`/`o4…`, `chatgpt-*`), no embeddings, tts, whisper, dall-e, moderation, audio, realtime, image |
| Google Gemini | `ChatOpenAI` on Google's OpenAI-compatible endpoint `https://generativelanguage.googleapis.com/v1beta/openai` | `GET …/v1beta/openai/models` (Bearer key). Ids come as `models/gemini-…`; the prefix is dropped. Only `gemini*`/`gemma*` chat models (no embedding, tts, image, live, imagen, veo, aqa). No context sizes on this endpoint |
| OpenRouter | `ChatOpenAI`, base `https://openrouter.ai/api/v1` | `GET …/models`; keeps `name`, `context_length` and prices (dollars per token → per million) |
| Groq | `ChatOpenAI`, base `https://api.groq.com/openai/v1` | `GET …/models`; keeps `context_window`; drops whisper, tts, orpheus, guard models and inactive ones. Has a free tier |
| Custom | `ChatOpenAI` with the server's base URL (e.g. Ollama `http://localhost:11434/v1`, LM Studio, vLLM); the key is optional | `GET {base}/models`, everything it lists |

The code: `src/model_providers/` holds one small adapter per provider behind one interface (`list_models(http, key, base_url)`, which is also the key test, and `chat_model(model, key, base_url, transport=…)`); `services/provider_service.py` stores keys and finds the one a run uses; `services/model_catalog.py` lists models live with an in-memory cache; `core/secrets.py` encrypts; `core/url_guard.py` checks custom addresses and pins their connections.

**How hard a model thinks** is left at each provider's own default (checked 2026-12-22): OpenAI, Anthropic, Google and Groq each pick one per model, and a level a model doesn't know is a 400, so one fixed value would only add failures. GPT-6 calls tools only on OpenAI's Responses API, and `langchain-openai` moves it there by itself.

```jsonc
// GET …/providers → a list of
{"id": "openai", "kind": "openai", "name": "OpenAI", "hint": "GPT and o-series models. …",
 "connected": true, "source": "org",          // "org" (saved here), "env" (server's key) or null
 "keyHint": "abcd", "status": "ok",           // last 4 characters; "ok" | "invalid" from the last check
 "lastVerifiedAt": "2026-11-13T10:00:00Z", "baseUrl": null,   // baseUrl: custom servers only
 "keysPage": "platform.openai.com/api-keys",   // where to make a key
 "searchesWeb": true}                         // bots can search the web with this key alone (ADR 0038)

// PUT …/providers/{provider} body: {"apiKey": "…", "baseUrl": "http://…/v1", "label": "Ollama", "noKey": false}  → the provider, as above
// POST …/providers/{provider}/test → {"ok": false, "error": "That key didn't work: OpenAI doesn't accept it. …", "provider": {…}}

// GET …/models
{"models": [{"id": "openrouter:x-ai/grok-4.5", "provider": "openrouter", "name": "xAI: Grok 4.5",
             "contextWindow": 256000, "pricing": {"inputPerMtok": 3.0, "outputPerMtok": 15.0},   // null when unknown
             "vision": true}],   // reads images; null when nobody says (custom servers, local agents)
 "errors": [{"provider": "groq", "message": "Groq: 503: Service unavailable"}]}
```

- **Model ids** are `provider:model`; a custom server's are `custom-<id>:<model>`. Only the first colon splits, so Ollama tags (`llama3.2:latest`) and OpenRouter slashes work.
- **Which key a run uses:** its requester's own key for that provider (built-in providers only), else the org's key, else the server's own when it lends it (`LEND_SERVER_KEYS`). With none, the run fails at once with `no_model` (or the stand-in model answers, with `STAND_IN_MODEL=true`). The key is decrypted inside the run, right before the model is built (`runtime/chat_model.py`, `ModelResolver`).
- **Bots:** a bot's `modelId` must name a connected provider (org key, env key, or the editor's own key), or the bot isn't saved (400 `"OpenAI isn't connected. Add a key in Settings → Models & keys first."`). The model itself isn't checked against the live list, since lists change; a model that's gone fails its run with "The provider doesn't offer this model any more…".
- **Checking a key** (on save, and with Test) lists the provider's models, then asks the one BotDesk would pick (`model_providers/preferred.py`) for a few words, because a key without credit still lists models and OpenRouter lists them to anyone. Only a refused key or an empty account fails the check, in plain words with the page to go to (`services/key_check.py`); a busy model says nothing about the key. Custom servers are only listed. An OpenRouter account that never bought credit is offered only the free models; the full list is still cached (`needs_credit`), since prices are read from it. Test saves `invalid` only when the key or its account is refused, or can't be read: during an outage the key stays what it was.
- **Reasoning kept between tool calls** (`model_providers/openai_chat.py`): Gemini's thought signatures and OpenRouter's `reasoning_details` go back with the tool call they came with, through checkpoints too. Gemini 3 and later refuse the next step without them. Claude refuses its own when the tools or messages before it changed, so through OpenRouter it goes back only while they are the same (ADR 0050, point 5). Tested with hand-made responses, not the live API.
- **Run errors** are rewritten into something to act on (`runtime/chat_model.py`, `describe_model_error`) and carry a code in `runs.error_code` and the `run_failed` event's `code`, so the web can offer the button that fixes it. `model_providers/problems.py` decides the code from the status and the provider's own words, since they agree on little (Gemini says 400 for a wrong key, Anthropic 400 for no credit):

  | Code | When | What helps |
  |---|---|---|
  | `provider_key_invalid` | the key is wrong or revoked (401, or a phrase that says so), or can't be read | Replace the key |
  | `provider_no_credit` | the account or the key's own limit has nothing left | Add credit, or another key |
  | `provider_rate_limited` | too many requests or tokens at once | Wait (the sentence says how long), then Retry |
  | `model_unavailable` | the model is gone, not on this plan, takes no tools or not this many | Change model |
  | `context_too_long` | the chat and the bot's tools are more than the model takes | Change model, fewer tools |
  | `no_model` | nothing to ask: no key, no local agent | Add a key, or use your own plan |

  Anything else has no code and shows the provider's own sentence, scrubbed (any other 403 too: a country, an API that's switched off, a restricted key): the exact key the failed request carried (read from the error's request headers) and anything key-shaped become `[key]`. All but `context_too_long` also let the bot's backup model answer.
- **Editing a custom server:** an empty `apiKey` keeps the saved key while the base URL stays the same. A saved key is never sent to a new address, so a changed `baseUrl` needs the key again or `"noKey": true` (400 otherwise). Two admins saving the first key for the same provider at once end with one key (the second insert hits the unique index and becomes an update), not a 500.
- **Timeouts:** chat calls connect within 10 s and fail if the provider sends nothing for 60 s (httpx's read timeout is per chunk, so a long streamed answer is fine).
- **Speed:** the providers list is one query. Saving, testing and listing end the database transaction before calling a provider (calls time out after 8 s) and open a short new one to save the result. Model lists are cached per organization and provider for 10 minutes, keyed by a hash of the key and base URL, so a replaced key never serves the old list; saving a key fills the cache.

### The default model

[ADR 0046](../adr/0046-the-default-model.md). A bot with an empty `modelId` uses the default model, decided when each run starts, for the person who asked (`services/default_model.py`): the organization's choice if they can use it, else `DEFAULT_MODEL_ID`, else the best model of a provider the organization has a key for (Anthropic, OpenAI, Gemini, OpenRouter, Groq, custom), else of one they have their own key for, else their own local agent. With none of these: the bot's backup model, or the run fails with `no_model` (with `provider_key_invalid` when there is a saved key but it can't be read).

- **Their own local agent by itself** only when it's on a plan, there's no key at all, a person's message started the run (not a webhook, an event, a routine or another bot) and the run hasn't read outside text, its chat's included. One that somebody chose runs for all of these, also when it bills an API key.

- **Choosing it:** `PATCH /orgs/{id}` `{defaultModelId}` (owners and admins; null lets BotDesk pick; leaving it out keeps it). Its provider must be connected for everyone: a key only you have is 400. Column `organizations.default_model_id`, migration `b4d7f0a92c31`.
- **Seeing it:** `GET /orgs/{id}/models` has `"default": {"id": "gemini:gemini-helium", "name": "Gemini Helium", "source": "picked"}`, for whoever asks. `source` is `organization` (chosen), `picked` or `your_plan` (your own local agent, since there's no key); null = nothing to use.
- **In a run** the resolved model is saved in the run's state, so it stays the same to the end unless the bot is changed. A local agent only ever takes the first step.

### Voice input

`GET /orgs/{id}/voice` says whether voice input works for you and with which model; `POST /orgs/{id}/voice/transcriptions`
(multipart `audio`, at most 25 MB, and an optional `hint` with names in the chat) returns `{text, provider, model}`
(ADR 0021). The model is the best speech-to-text model your keys reach: OpenAI's (`…transcribe`, then `whisper-1`) before
Groq's (`whisper-large-v3`, then `-turbo`), each provider's key found as a run's is (your own, the org's, the server's).
Each key's choice comes from the provider's live model list and is cached 10 minutes (`services/voice_service.py`,
`app.state.voice`). The audio is never stored or logged; the request's database session is closed before the provider
call. 400 without a speech-capable key or for something that isn't audio; 503 with the provider's reason (key removed)
when it fails.

### LangSmith tracing

`GET/PUT/DELETE /orgs/{id}/tracing` (ADR 0023): the organization's own LangSmith key (owners and admins change it),
checked live with `GET /api/v1/sessions?limit=1` before it's saved and sealed by the vault; the region (US or EU, the
only two addresses BotDesk calls), the project, an optional workspace ID, on/off, and Hide message contents. A new
region needs the key again. While it's on, every stretch of a run is one trace: `RunManager._execute` adds the org's
`LangChainTracer` (from `services/tracing_service.Tracers`, one cached LangSmith client per key and settings) to the
graph's config, named "<bot> (BotDesk)", tagged `botdesk`, with the chat's id as `thread_id` in its metadata. Hide
message contents sends traces with inputs and outputs hidden. Tracing never fails a run: settings that can't be read
mean no tracer, and a trace that can't be sent is dropped by the client (logged without the key). Clients flush at
shutdown.

### Member keys

A member's own API key for a built-in provider, in one organization (`provider_credentials.user_id` set; the organization's keys have it empty). Settings → Models & keys → **My keys**. The rules:

- **When it's used:** for a run whose **requester** is that member, and only in that organization: their own message's runs (and the bot-to-bot and handoff runs that chain starts, which keep its requester), the routines they set up, and the triggers they switched on (their subscriber runs). For those runs their key comes **before** the organization's, so their usage goes on their own provider bill (ADR 0008). It's looked up when the run looks up its model (`RunTicket.requester_id` → `ModelResolver(org, model, requester)` → `provider_service.connection_for(…, requester_id=…)`).
- **When it's never used:** for anyone else's run, whatever their role (owners and admins included), for a run with no requester, for a custom server (custom servers are organization keys only), and in another organization (the same person in two organizations has separate keys). Removing a member, or leaving, deletes their keys in that organization and drops their cached model lists; deleting the account deletes them all (foreign key, `ON DELETE CASCADE`). Saving a key checks the membership again in the saving transaction, holding the row (`SELECT … FOR UPDATE` on Postgres), so someone removed while the provider checked their key gets a 404 and no key is kept.
- **Who sees what:** only the member, through `GET /me/providers`: the last 4 characters, the last check and nothing else. `POST /me/providers/{provider}/test` checks it again for them alone (the org's Test shares its code, `provider_controller._test`, with `member_id` set). No route returns the key itself. Owners and admins don't see whether a member has keys; the organization's list (`GET /providers`) and its Test / Replace / Remove never touch them (404).
- **Model lists:** `GET /models` lists each provider through the key that member's runs would use (their own first), so they see what their key reaches. A member's list is cached apart from the organization's (`model_catalog._slot`, by the saved key's id), so neither replaces the other.
- **Bots on a provider only your key connects:** you may pick its models for a bot (as with the org's keys, it must be connected for whoever saves the bot). Runs other people request then fail with `no_model` ("This bot's model needs a key for OpenAI, and there's none for you to use…"), unless the bot has a backup model they can use, until they or the organization add a key.
- **Prices:** prices are the same for every key, so OpenRouter's list comes from the organization's key (or the server's); only when neither exists does a run fetch it with its requester's own key, so budgets still have a price. A failed fetch waits a minute before asking again for that key only (`(org, member)`), so one member's revoked key never holds up anyone else's prices. Usage and budgets count every run the same, whoever's key paid.
- **At rest and in logs:** exactly like the organization's keys (below): Fernet with the app's `SECRET_KEY`, hint only for keys of 12+ characters, never logged.
- **Not yet:** a Test button for your own key, your own key for memory (mem0 uses the server's settings), per-bot keys.

### How keys are protected

- **At rest:** Fernet (AES-128-CBC + HMAC-SHA256, `cryptography`), with a key derived from `SECRET_KEY` by HKDF-SHA256. The database holds the token and `key_hint` (last 4 characters, only for keys of 12+ characters).
- **In answers:** no route returns a key; only `keyHint`. Provider error messages are scrubbed: the key itself and anything key-shaped (`sk-…`, `gsk_…`, `AIza…`, long tokens) become `[key]`, and they're cut to 200 characters.
- **In logs:** keys are never logged; a `ProviderAccess` (a decrypted key in memory) prints without it. A test checks the key appears in no response and no log line.
- **Who:** owners and admins add, replace, test and remove the organization's keys; every member can see providers (without keys) and models, and manage their own keys (My keys), which nobody else sees.
- **Fails closed:** without an explicit `ENVIRONMENT=development` or `test`, the API refuses to start without a `SECRET_KEY` of at least 32 characters, so a forgotten setting never puts a real server on the public development key.
- **Rotation:** set the new `SECRET_KEY` and move the old one to `SECRET_KEY_OLD` (comma-separate several). `MultiFernet` encrypts with the new key and decrypts with any of them; each key is re-encrypted with the new one the next time it's saved. Once every key has been saved again (or re-added), drop `SECRET_KEY_OLD`.
- **Environment keys** (`ANTHROPIC_API_KEY` …) are `SecretStr` in the settings, so they never show up in a repr or a log line.

### Custom servers and SSRF

A custom base URL is an address the API itself will call, so it goes through an SSRF guard (`core/url_guard.py`), on in every environment:

- only `http` and `https`, and no user name or password in the URL;
- the host must resolve only to public addresses: private (10/8, 172.16/12, 192.168/16), loopback, link-local (169.254/16, where cloud metadata lives), shared (100.64/10) and reserved ones are refused, unless `ALLOW_PRIVATE_MODEL_URLS=true`. One private address among public ones is enough to refuse;
- **redirects are never followed**, on model lists and on chat calls. The OpenAI and Anthropic SDKs follow redirects by default, so every chat model gets BotDesk's own HTTP client (`follow_redirects=False`, `model_providers/base.py`); otherwise a server could answer with a 307 to `169.254.169.254` and the SDK would re-send the conversation there. Sync calls to a custom server are refused, since only the async client is pinned (runs are async);
- **DNS rebinding is closed:** checking a name and then letting httpx resolve it again leaves a gap (a short-TTL name can answer "public" to the check and `127.0.0.1` to the connection). Every call to a custom server (model lists and chat) goes through `GuardedTransport`: httpx's normal transport with a network backend that resolves the name once, checks every address, and opens the TCP connection to the checked IP. The Host header and TLS (SNI and the certificate check) still use the original name, because httpcore takes those from the URL. Environment proxies are ignored for these calls, since a proxy would choose the destination instead.

`check_base_url` also runs when a key is saved and before a run starts, to turn a bad address into a message people can act on; the transport is what enforces it. Built-in providers have fixed public addresses and use httpx's own transport (still without redirects). Turn on `ALLOW_PRIVATE_MODEL_URLS` only on a machine whose network you trust.

## Tools and approvals

Build step 2 ([ADR 0004](../adr/0004-agent-runtime-and-safety.md)). Every tool call goes through one pipeline, as separate graph nodes:

```
call_model ──(tool calls, one at a time)──→ prepare_call: validate args → risk class → policy → save the decision
   ↑                                           ├ auto → execute_tool ──────────────────────────┐
   │                                           ├ ask  → approval_gate: interrupt() (run pauses)│
   │                                           │        … decide → Command(resume) ────────────┤
   │                                           └ deny / bad args ──────────────────────────────┤
   └────────── finish_call: the model gets the result, or why it didn't run ←──────────────────┘
```

- **Policy** (`runtime/policy.py`, pure): the ADR 0004 table, 3 levels × 7 risk classes (`read`, `write-internal`, `write-external`, `external-send`, `spend`, `destructive`, `credential`). The level is the strictest of the organization's ceiling (`organizations.max_security_level`), the bot's `securityLevel` and the run's own (`runs.security_level`: a routine's, or a handoff parent's); see [The security ceiling](#the-security-ceiling). The org's `defaultSecurityLevel` is only where new bots start.
- **Taint** (strict, run-level): a tool that returns outside text (`untrusted_output`) sets `runs.tainted`, and so does a history holding a reply that a tainted run wrote (see How a reply flows). After that, anything above `write-internal` asks, even for Autonomous bots, and the run saves memories only from what the person wrote ([ADR 0045](../adr/0045-learning-after-outside-text.md)). Outside text reaches the model wrapped in `<untrusted-content>`. An `open`-egress read in a tainted run counts as `external-send`, unless it opens an address the bot was given ([ADR 0037](../adr/0037-opening-addresses-a-bot-was-given.md)): word for word, by a person in this chat or by a result of the open web (`ToolSpec.gives_addresses`), at most `GIVEN_ADDRESS_LIMIT` (20) of the latter per run. `runtime/addresses.py` (pure) compares addresses and keeps the bot's own words from coming back as "given"; `graph/context.py` `_openings` collects them from the run's state. Tests: `test_addresses.py`, `test_given_addresses.py`.
- **`tool_executions`** records every call; run id + the model's tool call id is the idempotency key. Status: `ready` → `started` → `succeeded` / `failed`; `waiting_approval` → `ready` (approved) / `denied`; refused calls are saved as `denied` / `failed`. It also stores `risk`, `decision`, `decision_trace`, `args` and `args_hash`. Running a call that already `succeeded` reuses its result; one left `started` stops the run as `needs_attention` unless the tool is idempotent: that one is made again, but `attempts` counts how often it was started, and after 2 it ends `failed` and the bot is told not to repeat it (it may be what the worker dies of). A tool also gets `ctx.idempotency_key` (`"{runId}:{toolCallId}"`) to pass to services that accept one.
- **A failed call says whether another try can help** (2026-12-23). After why it failed, the model reads one sentence of BotDesk's own, starting with `[BotDesk]` (`runtime/tool_errors.py`): busy, over a limit or no answer (try once more later, or not in this job when the other side asks for more than 5 minutes); refused for good; other arguments (which ones); look at how things stand first; or that it isn't clear. The kind travels with the failure as the plugin SDK's `Retry` (`NotDone(..., retry=Retry.later(60))`, `HttpResponse.retry` from the status and `Retry-After`, `services/tool_failures.py` for the services' errors); the words never come from outside. BotDesk never tries again by itself. The sentence stands outside `<untrusted-content>`, and outside text can't imitate it: `[BotDesk]` in it is written `\u005bBotDesk]`. It isn't saved with the call: after a restart the model reads why, without it. A call an MCP server turned down before running it (unknown tool, wrong arguments) counts as failed.
- **A failed call that may still have happened** (ADR 0004 §2, 2026-11-18). A tool that isn't idempotent, with a risk above `write-internal`, that times out, raises, or returns something unusable is not reported to the model as failed when it may already have acted (an email out before Gmail's answer was lost): the model would try again, and under Autonomous a second email would go out with nobody asked. Instead the row stays `started` (with why in `error`), a `tool_finished` event says `status: "unknown"`, and the run stops as `needs_attention` (`OutcomeUnknown`, a `NeedsAttention`); coming back to that call later never runs it again. It ends `failed` as before when it certainly didn't happen: the tool never ran (unknown tool, `ACCOUNT_CHANGED`, the time ran out while its account was opened), or its plugin declares `egress` (so `ctx.http` saw every request) and no request that can change something (anything but GET, HEAD, OPTIONS) may have been acted on, which `AuthorisedHttp.may_have_changed_something` tracks: a request counts from the moment it is sent and stops counting only on a 4xx refusal or when no connection could be made (a 5xx, a dropped connection, a read timeout or a redirect keep it counted). A plugin without `egress` (and an MCP tool, whose requests BotDesk doesn't see) says it changed nothing by raising the SDK's `NotDone`; `HostNotAllowed` and `NotConnected` are `NotDone`, and an MCP call raises it for anything that fails before the tool is called (a changed tool, signing in, the re-check). Idempotent tools, and `read` / `write-internal` ones, fail as they always did. A call cancelled midway (Stop, the run's time limit, a worker shutting down) that may have happened gets the same note and `unknown` line on the way out (shielded from a second cancellation), and a run that ran out of time with such a call ends `needs_attention` instead of `failed`. `ctx.http` counts each request that may have changed something on its own, so requests sent at once can't clear each other. Coming back to a noted call repeats its reason without another event. Arguments that no longer fit the tool fail before it runs, and failing to record a connection's use never fails a call that worked.
- **Answering a run that needs attention** (2026-11-19). A person checks (the Sent folder, say) and answers with `POST /runs/{runId}/resolve`: `done` finishes the `started` row `succeeded` with `{"note": "A person checked: it was done."}`, `not_done` finishes it `failed` with "A person checked: it wasn't done." It is one conditional `UPDATE … WHERE status = 'started'` (and the run still `needs_attention`), saved with a `tool_finished` event and the run's `run_bot` job, so two answers can't both win. The job claims the run from `needs_attention` (clearing its error), says `run_resumed` (`after: "attention"`) and carries on from the last checkpoint: `execute_tool` runs again and reads the finished row (the note, or "Not done: …"), never the tool. After "not done" the model may try again; that is a new call, so the policy decides again (Ask before acting asks again). A run whose checkpoint is gone (SQLite after a restart) fails with the lost-progress message instead.
- **Pausing:** `approval_gate` only calls `interrupt({"approvalId"})`. The run task ends, the run becomes `waiting_approval`, and the checkpoint waits in Postgres (it survives restarts; SQLite's in-memory checkpoints don't, and resuming then fails the run with a clear message).
- **Deciding** is one conditional `UPDATE … WHERE status = 'pending'`, together with the tool call's update and the run's `run_bot` job in one transaction, so a double click or two people can only decide once; the other gets 409. The job resumes the same checkpoint (thread id = run id) with `Command(resume={"approved", "message"})`, the answer read from the approval's status. The tool runs with the arguments saved on the `tool_executions` row (the edited ones after an edit), never with arguments from the resume value.
- **Who:** members of the organization who are in the approval's chat (the same people who can see the run; a DM stays private). Any role can decide.
- **Expiry:** approvals expire after `APPROVAL_EXPIRY_HOURS`: the `expire_approvals` job (every minute) expires them and resumes their runs told "no". Deciding one that is overdue but not swept yet also expires it (409, and the run is told "no"); stopping the run expires its pending approvals.
- **Short transactions:** none is open during a model call, a tool call, or the wait for a person.
- **Results must be JSON objects.** A handler that returns something else (a list, None, a dict holding a `datetime` or `UUID`) fails that call with a clear message: the row ends `failed`, not `started`, and the run goes on. For a tool that may have changed something outside BotDesk (above) it ran to the end, so it may have been done: that call stops the run as `needs_attention` instead.

### The security ceiling

`organizations.max_security_level` (`maxSecurityLevel`, default `autonomous`; `full-access` = no ceiling, owner-only, see below): the highest level any bot in the organization acts at (ADR 0004 §4, "effective level"). Owners and admins set it in Settings → Security (`PATCH /orgs/{id}`); members get 403.

- **Bots under it:** hiring a bot with a level above it, or raising a bot above it, is 400 "This organization's highest security level is Ask before acting. Owners and admins can raise it in Settings → Security." for every role (an admin raises the ceiling first). Lowering a bot, or sending back the level it already has (the editor sends every field), is always fine, so a bot that was above a ceiling lowered later can still be edited. Its own level is kept; what applies is the ceiling.
- **The default stays under it:** a `defaultSecurityLevel` above the ceiling (the new one, when both are sent) is 400; lowering the ceiling below the default lowers the default with it. A bot hired without a level gets the default.
- **Runs:** `run_context` takes the strictest of the ceiling, the bot's level and the run's own when the run loads its context, and `prepare_call` reads the ceiling again before every tool call (`run_service.org_ceiling`, one query), so lowering it reaches a run already going from its next tool call. Re-reading only ever makes a run stricter: raising the ceiling applies to runs that load their context after it. Routines, the Gmail new-email trigger and handoff children all go through `run_context`, so they're capped too (a child also keeps its parent's level as its own).
- **Approved after the ceiling dropped:** an approved call meets the policy again before it runs (`recheck_call`, between `approval_gate` and `execute_tool` / `hand_off`). Still `ask`: the approval stands. `deny`: the call is saved `denied` and never runs; its tool line ("Didn't use Send email · not allowed") and the model get "Not done: your organization's highest security level was lowered to Read only after this was approved…", the approval stays Approved (the person's decision), and the trace gets the second decision.
- **Who set it:** a refusal says "your organization's highest security level (…)" when the ceiling is below the bot's and the run's own level (`RunContext.own_security_level`), else "this bot's security level (…)".

### Full access (ADR 0030)

A fourth level, `full-access`, above `autonomous`: every risk class is `auto`, and taint asks nothing (`decide` skips the taint rule for it; the run is still marked tainted and the trace says so: `level=Full access · risk=external-send · tainted=yes → auto`).

- **Off until an owner allows it:** every organization's ceiling starts at `autonomous`. Raising it to `full-access` is owner-only (403 "Only owners can allow Full access." for admins); admins may lower it, and sending back the ceiling it already has is fine. A bot above an `autonomous` ceiling gets "…Only owners can allow Full access, in Settings → Security."
- **Bots:** owners and admins give a bot Full access (hiring or editing); a member gets 403 "Only owners and admins can give a bot Full access." Keeping it (the editor sends the level back) or lowering it is any editor's.
- **Never without a person:** `defaultSecurityLevel: "full-access"` is 400 ("New bots never start at Full access…"), so template hires (stricter of the template's level and the default) never get it, and the platform tools only take the three other levels. `policy.HIGHEST_WITHOUT_A_PERSON` names that line.
- **Still holds:** the ceiling, routine and handoff caps, test sets at Read only, budgets, steps and time per task, loop guard rails, and the stop for a call that may have half run.

### Plugins

Build step 3 ([ADR 0006](../adr/0006-repo-structure-plugins-and-project.md)). The plugin contract is its own package, [`packages/plugin-sdk`](../../packages/plugin-sdk/README.md) (`botdesk-plugin-sdk`, import `botdesk_plugin_sdk`): `PluginManifest`, `ToolSpec`, `RiskClass`, `Egress`, `ToolContext`, `ToolResult`, `NoArgs`, `validate_manifest`, and test helpers. Manifest version 2 adds `auth`, `egress` hosts, per-tool `scopes`, settings models, `triggers`, `ctx.http` and `ctx.connection` (see [Connections](#connections)); version-1 plugins load unchanged. It depends only on Pydantic. The API imports the SDK; plugins import only the SDK; the API never imports a plugin by name.

- **Layout:** one uv workspace at the repo root (`pyproject.toml`, `uv.lock`, `.venv`), members `apps/api`, `packages/plugin-sdk` and `plugins/*`. Built-in plugins live in `plugins/<name>/`, each its own package (`plugins/demo` = `botdesk-plugin-demo`, import `botdesk_demo`). The API lists them as workspace dependencies in `apps/api/pyproject.toml`.
- **Finding:** a plugin package declares `[project.entry-points."botdesk.plugins"] <id> = "module:function"`; the function returns its `PluginManifest`, fresh each call so every app and test gets its own state.
- **Allowlist first:** `src/plugins/loader.py` reads the entry points without importing anything, and imports only the ids in `PLUGINS`. Installed never means trusted.
- **Checks at load** (`validate_manifest`, the same function plugin authors run in their tests): id is lowercase letters, digits and dashes and matches the entry-point name; tool names are lowercase with underscores and unique; title and description set; risk is one of the 7 classes and egress `fixed` / `open`; `args_model` is a Pydantic `BaseModel` class; the handler is `async`. A plugin that fails, or fails to import, or raises while building its manifest, or is provided by two packages, is **skipped with one `ERROR` log line** (`Plugin 'x' skipped: …`) and the API starts without it. An allowlisted id that no package provides is a settings typo and stops startup.
- **Adding one:** see the SDK README's five-minute guide and [CONTRIBUTING.md](../../CONTRIBUTING.md#write-a-plugin).

### Connections

Slice 5.1 of [ADR 0010](../adr/0010-connections-and-credentials.md) ([build plan](../architecture/connections-gmail-mcp.md)). A **connection** is one authorised account on one connector (a plugin with `auth`), owned by a member, a bot or the organization.

- **Table** `connections` (`models/connection.py`): owner kind and id (check constraint), `auth_type`, `account_label`, `account_ref`, `encrypted_secret`, granted `scopes`, `status` (`active` / `needs_reconnect` / `revoked`). One row per account per owner (unique index), so connecting the same account again replaces its credential. `tool_executions.connection_id` and `approvals.connection_id` record the account each call works on (saved when the call is recorded). `audit_log` gets a row on create, reconnect and disconnect (append-only, no secrets).
- **Routes** (API keys here; OAuth apps in [OAuth connections](#oauth-connections)): `GET /orgs/{id}/connections`, `GET …/{connectionId}`, `POST` `{connectorId, ownerKind: member|bot|org, botId?, accountLabel?, apiKey}` (201), `DELETE …/{connectionId}` (204, idempotent). A member creates and sees their own; owners and admins create org-owned ones and see that members' exist; owners, admins and a bot's creator create bot-owned ones. Another org's connection, or another member's to a non-admin, is 404. No response ever holds a credential; the key is a `SecretStr`, one line, at most 4 KB.
- **Credential vault** (`services/credential_vault.py`): `save(connection, secret)`, `open(connection) → Credential`, `revoke(connection, reason)`. `SecretBox` with its own HKDF purpose (`botdesk:connections:v1`), so a model key's ciphertext can't decrypt as a connection's; rotation as for model keys. `open` refuses a connection that isn't active. A `Credential` prints as `<hidden>` and only gives out the request headers that carry it.
- **Which connection a run uses:** the one chosen in the bot's binding (see [Bindings](#bindings-a-bots-tools)). With none, the tool fails with "Demo isn't connected for this bot…" and the run goes on. Disconnecting sets `bot_tools.connection_id` to NULL on every binding that used it (the plugin stays on).
- **`ctx.http`** (`plugins/authorised_http.py`, built per tool call by `runtime/tool_access.py`): the SDK's `HttpClient`. It allows only `https` URLs whose host is in the manifest's `egress` (checked with httpx's parser before anything is sent), adds the credential after the tool's headers (a tool can't set or replace that header), decrypts it only on the first request, never follows redirects (a 3xx fails the call), connects through `GuardedTransport` with private addresses always refused, reads at most 10 MB (counted unpacked; it asks for gzip and opens nothing else; `HttpError` `Unread` still has the status), times out with the tool timeout, and logs only method, host, path and status. Refusals are SDK `HttpError`s (`HostNotAllowed`, `ResponseTooLarge`, `NotConnected`) with messages safe to show. A plugin without `egress` gets an `http` that refuses everything.
- **Settings:** `API_PUBLIC_URL` (the API's public address, for OAuth callbacks).

### OAuth connections

Slice 5.3 ([contract](../architecture/connections-api-contract.md), ADR 0010 §5-§6, ADR 0011 §6-§7). Connectors whose plugin declares `OAuth2Auth` connect by signing in with the provider. Google is the first: the built-in **`plugins/gmail`** declares provider `google`, access levels `read` (`gmail.readonly`) and `full` (`gmail.modify`, the default), and an `account` handler that reads the mailbox address from `users.getProfile`. Since slice 6.1 it has the read tools `search`, `read_thread` and `list_labels` (see [its README](../../plugins/gmail/README.md)); `implied_scopes` lets a `gmail.modify` connection use tools that need `gmail.readonly`.

- **Module** `services/oauth_flow.py`, class `OAuth` (`app.state.oauth`, and one inside the run manager's `ToolAccessProvider`): `start(db, actor, connector, body) → authorize URL`, `finish(db, state=, code=, error=, iss=, session_user=) → Connection`, `refresh(sessionmaker, connection, connector)`, `revoke(connector, token)`. Its HTTP client takes an injectable transport (`create_app(outbound=…)`, `tool_access.transport`); otherwise it goes through the SSRF guard with no redirects.
- **Table** `oauth_flows` (`models/oauth_flow.py`): one row per sign-in in progress: the state's sha256 (never the state), the PKCE verifier encrypted with the vault's key, owner, access level, scopes asked for, 10-minute expiry. Start also deletes expired rows.
- **`POST /orgs/{id}/connections/oauth/start`** `{connectorId, ownerKind, botId?, access?}` → `{authorizeUrl}`. 404 unknown connector; 400 not an OAuth app, not set up ("Gmail isn't set up on this server yet."), unknown `access`, or a bot owner without `botId`; 403 by the same owner rules as API keys. The URL carries `response_type=code`, `client_id`, `redirect_uri`, `scope`, `state` (`token_urlsafe(32)`), PKCE S256 (`token_urlsafe(48)` verifier) and the manifest's `extra_authorize_params` (Google: `access_type=offline`, `prompt=consent`, `include_granted_scopes=true`).
- **`GET /api/v1/oauth/callback`** (not org-scoped; reads the session cookie) always answers **303** to `{WEB_APP_URL}/apps/callback?result=connected&connector=<id>` or `?result=error&code=<code>`, with `Cache-Control: no-store` and `Referrer-Policy: no-referrer`. Codes: `denied` (the provider sent `error`), `expired` (unknown, used, older than 10 minutes, or started by another user), `not-configured` (the client was removed meanwhile), `signed-out`, `forbidden` (left the organization or lost the role the owner needs), `failed` (anything else). It first deletes the flow (`DELETE … WHERE state_hash AND user_id RETURNING`), so a state works once and only for its member; it requires Google's `iss` (RFC 9207: Google's discovery document advertises `authorization_response_iss_parameter_supported`, so a callback without `iss`, or with another one, is `failed`; providers listed in `oauth_flow.ISSUERS`); then, with no transaction open, exchanges the code (form POST with the verifier and client secret) and calls the plugin's `account` handler through an `AuthorisedHttp` holding the new token and limited to the plugin's egress (no handler: label = the plugin's name, ref = `default`). Granted scopes come from the token response (falling back to those asked for), so a scope unticked on Google's consent screen isn't granted and the toolset drops the tools that need it. Saved by `connection_service.save_account`, the same upsert by `account_ref` as API keys: connecting the same account again is a **reconnect** of the same row (`connection.reconnected`), and a reconnect that brings no refresh token keeps the old one.
- **Refresh** (in `ToolAccessProvider.open`, before the `AuthorisedHttp` is built): a token with under 60 s left is refreshed. The caller that wins `UPDATE connections SET refresh_lease_until = now()+15s WHERE id = ? AND (lease IS NULL OR lease < now())` (committed at once) calls the token endpoint with no transaction open, the whole call bounded to 10 s (`TOKEN_CALL_BUDGET`) so the lease always outlives it, and saves the new token through the vault (keeping the refresh token when none comes back) with one guarded `UPDATE … WHERE id = ? AND status = 'active' AND encrypted_secret = <the one refreshed from>`: if the connection was disconnected (or reconnected) meanwhile, the new token is thrown away and the tool fails with "<label> was disconnected. Connect it again in Connect apps." The others re-read the row every 0.2 s for up to 15 s. `expires_in` may be a number or a numeric string (3599, 3599.0, "3599"); missing or unreadable means 3600 s. Two concurrent refreshes make one token request (`test_oauth_postgres.py`). `invalid_grant` (or no refresh token) sets `needs_reconnect` with a `status_reason`, clears the lease and writes `connection.needs_reconnect`; the tool fails with "<label> needs reconnecting (Connect apps)." A failure that may pass (network, timeout, 5xx, other OAuth errors, the SSRF guard refusing, an answer with no token) **backs off**: the lease is kept for 4 s (`BACKOFF`) so concurrent calls don't all retry, and every caller goes on with the old token (a lease with 4 s or less left is never waited for). Anything else raised during the refresh (a bug, the database, a cancellation) gives the lease back at once and is re-raised. A worker that dies holding the lease loses it after 15 s.
- **Disconnect** decrypts the token to revoke (the refresh token, else the access token), revokes in the vault and unbinds, commits, and only then POSTs the provider's `revoke_url` with `token=…`, best effort (a failure, including the SSRF guard refusing the address, is logged, and the disconnect still answers 204).
- **Secrets:** tokens, codes, verifiers and the client secret never reach a response, a log line, an audit line, a run event or a redirect URL; the provider's error text never reaches the browser (logs keep only an OAuth error code such as `invalid_grant`). `test_oauth.py` checks this over a whole flow. uvicorn's access log shows `/api/v1/oauth/callback?<redacted>` instead of the code and state (`core/access_log.py`, installed by `create_app`).
- **Tests without Google:** `tests/apps/test_oauth.py` answers Google's token and revoke endpoints and Gmail's profile with `httpx.MockTransport` (`FakeGoogle`). `GOOGLE_OAUTH_BASE_URL` / `GMAIL_API_BASE_URL` point a test server at a fake Google (only with `ENVIRONMENT=test`); the Gmail one applies to the account lookup and to tool calls (`ToolAccessProvider(rebase=…)`); `tests/apps/test_gmail_tools.py` runs `gmail.search` through the tool pipeline on a connected mailbox.

### Gmail tools and the new-email trigger

Slices 6.1-6.3 ([ADR 0011](../adr/0011-gmail-plugin.md), [plugin README](../../plugins/gmail/README.md), [owner's guide](../self-hosting/google-oauth.md)). All Gmail calls go through `ctx.http` (the connection's token added by BotDesk).

- **Tools.** Read (`gmail.readonly`): `search`, `read_thread`, `read_attachment`, `list_drafts` (all taint the run), `list_labels`. Write (`gmail.modify`): `add_labels`, `remove_labels`, `archive`, `create_draft` (`write-external`), `send`, `send_draft` (`external-send`), `trash` (`destructive`). So on "Ask before acting" every change asks; "Autonomous" asks only for `trash`; and once a run is tainted every change asks. `add_labels` takes only the user's own labels, `STARRED`, `IMPORTANT` and `UNREAD`, never one that moves mail (`INBOX`, a `CATEGORY_` tab). `send` and `create_draft` take bare addresses (at most 20) and a one-line subject, refused by the args model before an approval card exists; the mail is built with `email` (plain text) and sent as base64url `raw`; a reply (`reply_to_thread_id`) is threaded with `threadId`, `In-Reply-To` and `References`. A send makes one request and never retries (the pipeline's `tool_executions` record stops a started, non-idempotent call from running again). `format: "markdown"` adds an HTML alternative we generate (the model's HTML is escaped). `send_draft` carries the draft's recipients, subject, whole text and attachments' names (as `list_drafts` showed them) for the card, and sends nothing unless the fetched draft still matches them and the card can show it honestly (its HTML says the same as its plain text and hides nothing, no other kind of part, no characters that don't show). Details: [plugins/gmail/README.md](../../plugins/gmail/README.md).
- **Trigger subscriptions.** Table `trigger_subscriptions` (`models/trigger_subscription.py`, migration `e5a9c3f71d20`): one row per (binding, trigger) while it's on, with the **subscriber** (who switched it on), the account its `cursor` is for (`connection_id`), `seen` (newest 200 handled event ids), `problem` and `last_polled_at`. Removing the bot, the binding or the subscriber removes it.
- **`PUT /orgs/{id}/bots/{bot}/tools/{plugin}/triggers/{trigger}`** `{enabled}` → the bot's tools (`BotToolsOut`, whose plugins now carry `triggers: [{name, title, description, enabled, subscriberId, problem}]`). On: needs the plugin on for the bot with an active account (409 otherwise), and the right to choose that account (`binding_service.check_can_bind`: a member's own only them, 404 to others; the organization's, owners and admins; the bot's, also its creator). Off: anyone who can change the bot's Tools. Repeating either changes nothing.
- **Polling** (`trigger_service`, job `poll_triggers` every minute): per subscription, (1) `prepare`: still usable? (plugin loaded, binding on, account active, subscriber still a member and allowed that account; otherwise `problem` says why, e.g. "Paused: … needs reconnecting"); a binding moved to another account clears the cursor. (2) `poll_plugin`: the plugin's `TriggerSpec.poll(ctx, cursor)` through `ToolAccessProvider.open_plugin` (token refreshed as for tools), no transaction open. (3) `record`: under `SELECT … FOR UPDATE` and only if the cursor is still the one polled (so two polls racing post once), each new event becomes a system message in the subscriber's DM (a text line plus a `trigger-event` part) and a queued run (hop 0, requester the subscriber, `tainted` from the start); a poll `notice` is a system message with no run; then the cursor and `seen` are saved. A failing poll saves its `problem` and keeps its cursor; the others carry on.
- **Gmail's poll** (`plugins/gmail/src/botdesk_gmail/trigger.py`): no cursor → `users.getProfile` `historyId`, nothing else (no backfill). Then `users.history.list(startHistoryId, historyTypes=messageAdded, labelId=INBOX)`: new inbox mail except `SENT`, drafts, spam, Promotions and Social, and mail from the mailbox's own address; at most 10 per poll (a notice counts the rest). 404 (history expired) → back to the current `historyId` with one "missed some new mail" notice.
- **What the run reads.** A trigger message's `trigger-event` part becomes the run's request (`run_service.trigger_prompt`): the event as JSON inside `<untrusted-content>` (with `<` escaped), and "read it with your tools (gmail.read_thread), then do what your instructions say". People see only the text line.
- **Tests:** `plugins/gmail/tests/test_write_tools.py` and `test_trigger.py` (FakeHttp), `tests/apps/test_gmail_tools.py` (policy per tool through the pipeline, an approved send), `tests/apps/test_gmail_trigger.py` (routes, polling on SQLite), `tests/apps/test_gmail_trigger_postgres.py` (two polls racing).

### The web (ADR 0038)

A core plugin, `web` (`plugins/web.py`, `services/web_tools.py`), on for every bot (migration `c4e8b1d7f36a` gave it to existing ones) and switched off in the bot's Tools like any app. It needs no browser, and no key beyond the AI provider's.

- **`web.read`** (`read`, `open`, untrusted) fetches a public page, PDF, Office or text file and returns `{title, url, date?, text, next_start?, note?}`: the main text as Markdown (trafilatura) with every link whole, then the links the text left out, about 9,000 characters at a time. `services/web_page.py` does the work: GET only, no cookies or sign-in, every hop through `GuardedTransport` (never `ALLOW_PRIVATE_MODEL_URLS`), at most 5 redirects, 3 MB (a longer page is read up to there) or 20 MB for a PDF. A page that needs JavaScript or a sign-in says so, and names `browser.open` only when the bot has a browser.
- **`web.search`** (`read`, `fixed`, untrusted) returns `{query, answer?, results: [{title, url, summary?, age?}], searched_with, note}`. It asks the organization's Brave Search connection first, then the search built into the provider of the bot's model, of its backup model, then of any other key the organization added (never for a bot on a custom server); the next one answers when one fails. `model_providers/web_search.py` has one entry per provider (Anthropic, OpenAI, OpenRouter through Exa) with its cheapest model that can search, its price per search, and how to ask and read the answer; Gemini and Groq have none (the ADR says why). Each search is a usage row (kind `model`) with its tokens and price, and stops at the bot's budget. With `web` on, `brave-search.search` isn't offered as well.
- **`web.helpers`** sends out readers for a big question: see [Helpers](#helpers-adr-0047).
- `GET …/providers` says `searchesWeb` per provider: when no connected one can, bots need Brave Search.
- Tests: `tests/tools/test_web_read.py`, `tests/tools/test_web_search.py` (`runs.web.transport` is the app's `outbound` network; provider answers are hand-made in `tests/support/web_search_fake.py`). Never tried against a live provider.

### Make files (ADR 0053)

A core plugin, `workshop` (`plugins/workshop.py`, `services/workshop_tools.py`), on for every bot (migration `9e4b7f2c6d13` gave it to existing ones). Nothing in it was tried with a live AI key.

- **`workshop.write`** (`write-internal`) makes a file on this server from what the bot wrote; the path's ending decides: `.docx` and `.pdf` from Markdown in `text`, `.xlsx` from `sheets` (rows, formulas, a chart), `.pptx` from `slides` or Markdown. The makers are pure and know nothing of BotDesk: `src/office/` (`docx`, `pdf`, `xlsx`, `pptx`, with `figures` and `formulas` for tables). They raise `CantMake` with the argument to correct. The same words are the same bytes, so a call run again changes nothing.
- **`workshop.run`** (`write-internal`, outside text) has a task worked out with code at Anthropic or OpenAI: `{task, files, make, shared}` → `{answer, files, worked_out_by, note?}`. `services/code_work.py` picks the key as `web.search` does, checks the budget, keeps the files, records the usage and deletes what's left at the company; `model_providers/sandboxes.py` has one class per company. Only offered when a key can do it (`toolset.load`). At most 10 minutes.
- Files are kept by `FileTools.save_made`, like `files.save`; a call that makes several has one result per file in `files`, and is undone whole.
- **Cards:** `services/made_files.py` adds a `file` part to the reply for each file the run made: always for this plugin, for `files.save` only when the file is new.
- Tests: `tests/files/test_making_*.py`, `tests/files/test_reading_office.py`, `tests/tools/test_workshop.py`, `tests/tools/test_workshop_run.py` (`runs.code.transport` is the app's `outbound` network; the companies' answers are hand-made in `tests/support/sandbox_fake.py`).

### Brave Search

`plugins/brave-search` lets bots search the web (`brave-search.search`, `read`, untrusted results) with the organization's own Brave Search API key, connected in Connect apps like any API-key app (`X-Subscription-Token`, only to `api.search.brave.com`). Add `brave-search` to `PLUGINS` to load it. Bots use it through `web.search` (above); without Web they get its own tool. Bots never try to search through a browser: search sites challenge automated ones, and bots never try to get past a challenge.

### Bindings (a bot's Tools)

Slice 5.2 ([contract](../architecture/connections-api-contract.md#bot-tools-bindings)). A **binding** lets a bot use one plugin, through one connection when the plugin needs an account. A bot has only the tools of its enabled bindings.

- **Table** `bot_tools` (`models/bot_tool.py`): `bot_id` (cascade), `plugin_id`, `connection_id` (`SET NULL`), `enabled`; one row per bot and plugin. New bots get a binding, on and with no account, for every loaded plugin that doesn't sign in with OAuth (`binding_service.add_defaults`, also used by the seed), except the demo's pretend tools unless `DEMO_TOOLS_BY_DEFAULT` (`binding_service.for_new_bots`; the seed binds them itself). The migration gave existing bots every plugin in `PLUGINS`, through the connection 5.1 chose automatically, so nothing changed for them.
- **Routes:** `GET /orgs/{id}/bots/{botId}/tools` → `{plugins: [{pluginId, name, description, authType, enabled, connectionId, tools}]}`, one per loaded plugin (no binding: off, no account). `PUT` the same path with `{plugins: [{pluginId, enabled, connectionId}]}` changes only the plugins sent. Any member may switch plugins (like editing a bot). Choosing a connection: a member's own only by that member, a bot's own (of this bot) by owners, admins and the bot's creator, the organization's by owners and admins (403 otherwise); leaving it unchanged is never refused. Unknown plugin or a connection you can't see: 404; another app's account, another bot's own, or a disconnected one: 400. Changes write `connection.bound` / `connection.unbound` audit lines.
- **Requester:** `runs.requester_id` is the member a run acts for: the author of the message that started the chain (copied to the runs a bot's @mentions start), or the member who set up a routine.
- **Toolset** (`runtime/toolset.py`): `resolve(registry, bindings, scope)` is a pure function; `load(db, registry, run_id)` reads the run, its chat and the bot's bindings with their connections (two queries). `call_model`, `prepare_call` and `execute_tool` each load it again, so a plugin switched off while a run waited is refused on resume ("This tool isn't available any more."). For each enabled binding: no connection keeps the plugin (tools needing an account fail with "connect it first"); a connection this run may not use drops the plugin; a tool whose `scopes` weren't all granted is dropped. A connection is usable when active and member-owned by the requester in the requester's own DM with this bot, bot-owned by this bot, or org-owned.
- **Pipeline:** `prepare(toolset, …, connections=toolset.connections)` adds ` · via=<plugin>:<label> (<ownerKind>)` to the decision trace and `record` saves `connection_id` on the call and its approval. `ExecuteDeps(tools=toolset, connection_ids=…)`; `ToolAccessProvider.open(run, tool, call_id, connection_id=…, timeout_seconds=…)` opens that connection. A call whose binding now points at another account than the one it was decided with fails instead of running.
- **Approvals:** a call through a member's own connection can be decided only by that member (403 for anyone else in the chat); bot- and org-owned ones keep the chat's rule.

### On-demand tools (ADR 0024, 0049)

A bot with more than 50 tools switched on, or whose apps' tools take more than a tenth of what its model reads (at most 20,000 tokens; `app_tokens_limit`), doesn't send them all with every model call ([ADR 0024](../adr/0024-on-demand-tools.md), [ADR 0049](../adr/0049-on-demand-tools-by-size.md)). `runtime/tool_search.py` decides, per call, and the run's graph applies it:

- **Each call gets** `find_tools`, the core plugins' tools (Team, Files, Browser, Computer), the 8 other tools the bot used most in the last 30 days (`tool_execution_service.most_used` with `exclude_plugins`, read once in `load_context`), and the tools found for this run, in that order, at most 60 in all (`tools_for_call`); when found tools don't all fit, the oldest make room. The apps' tools in it stay within the same limit, half of it for the most used. Otherwise (`is_on_demand`) all of them go. The limit is set at the run's first step (`app_tokens_limit` in its state) by what the model reads (`ModelPrice.context_window`, from its provider's model list; 128,000 when nobody says).
- **Found tools:** before the first call, the 8 that best match the message that started the run (whoever wrote it); then whatever the bot looks up with `find_tools(query)` (5 per search). They stay for the rest of the run, pauses included (`found_tools` in the run's state; a checkpoint from before this change preselects again).
- **Search** is BM25 keyword ranking over each tool's name, title, description and plugin name, in-process: no key, no index to keep.
- **`find_tools`** is answered by its own graph node, not the tool pipeline: it changes nothing, so there is no approval, no `tool_executions` row and no tool line. It only lists tools the bot has; every tool it finds meets the policy when called. A call to a tool the bot has but wasn't offered runs as before.
- **The prompt** lists every plugin that isn't core, one line each with how many tools it has in all (the same every step, so it stays cached; `PluginTools` in `prompt.py`); an MCP server by the name an admin gave it (its own description came from outside and stays out of the system prompt).
- **The Tools tab** (`GET /bots/{id}/tools`) marks those plugins `onDemand` (the same `is_on_demand`, by the bot's chosen model if its list was fetched, counting the tools of switched-on plugins: a run that can't use some, for want of an account or a scope, may get all its tools while the tab says on demand).
- Tests: `test_tool_search.py` (search, the choice, the cap and the size) and `test_on_demand_tools.py` (real runs on SQLite: preselection, `find_tools`, found tools staying, a found risky tool still asking and staying after the pause, most-used tools without core ones, an MCP description kept out of the prompt, a bot with few tools unchanged).

### Backup model and Continue

- **Backup model.** A bot's `backupModelId` (Edit bot; "" for none, checked like `modelId`: its provider must be connected) answers when a model call fails because its provider or model can't serve us now (`provider_unavailable` in `runtime/chat_model.py`: 401, 403, 404, 408, 429, 500 to 504, 529, connection errors and timeouts, a model with no key) **and nothing reached the chat yet**, so a reply is never written twice. It then becomes the run's `model_id` for the rest of the run (`backup_model_id` in the state is emptied): each step would otherwise wait out the provider's retries again. A 400 or 413 is about the request, so the run fails as before. Each model's usage is recorded at its own price.
- **A refused tool call.** Some providers check every tool call against the tool's schema and refuse a bad one (Groq: code `tool_use_failed`, "Tool call validation failed", often mid-stream). That is the model's mistake, not the request's, so `ask_model` (`runtime/graph/model_call.py`) tells the model the provider's reason in a `[BotDesk]` note and asks again, at most `REFUSED_TOOL_CALL_RETRIES` (2) times per model call, checking the budget before each retry. Only while none of the reply's text reached the chat; the note goes with that call only, never into the chat or the run's turns. After the last retry the run fails saying "The model called a tool the wrong way…" with the reason (`refused_tool_call` in `runtime/chat_model.py`). The backup model gets the same retries.
- **At its limit a run answers with what it has.** When its steps are used up, or only the last tenth of its time is left (at most a minute), `call_model` makes one more call (so a limit of 50 means at most 51) with a `[BotDesk]` note: its tools are off, say what's done and what isn't (`graph/limit_stop.py`). The tools stay in the request, for the provider's cache, but no call is carried out; a model that calls one anyway is asked once more for words. The reply is saved with a `{"type": "limit-stop", "runId", "text"}` part and the run ends `succeeded` with `error_code` "limit" (`run_finished` carries `code`). A model that gives no words, or a single call that outlasts the time, still ends it `failed` with "limit". A handoff's task ends `done`, its result starting with a line that says it stopped early.
- **It goes on by itself first** ([ADR 0054](../adr/0054-bots-that-come-back-and-carry-on.md); `services/round_service.py`, `graph/rounds.py`). At its limit, before that last answer, `may_go_on` asks: `bots.carries_on`, no limit of the bot's own, open steps in its plan, more done than when the round began (`runs.round_progress`: ticked steps plus succeeded calls whose tool isn't `read`), fewer than 3 failures in a row, under `ROUNDS` (4) and under four times `max_seconds` worked in all (`runs.worked_seconds`). Then the graph pauses in `next_round` and the runner, in the same job, gives it `RUN_MAX_STEPS` more and a new clock (`RunManager._begin_round`, guarded by the Stop flag). A run cut off by the clock in the middle of a step does that step again, as after a restart. Tests: `tests/runs/test_carrying_on.py`.
- **Continue.** `POST /orgs/{id}/runs/{runId}/continue` (anyone in the chat), for a run with `error_code` "limit", queues it again with `max_steps` = steps used + `RUN_MAX_STEPS`, only while it is the newest run of its chat, isn't a handoff's task and didn't break off after an earlier Continue (409 `send_instead` otherwise: the web then sends "Continue where you left off." instead). The runner sees a queued run that has used steps, sends `run_resumed` (`after: "limit"`) and resumes its checkpoint (the node `stopped_at_limit`, or the step that was cut off), so the bot goes on with every tool step it took; the reply streams on into the same message, which loses its `limit-stop` part when it's saved. One run keeps one reply, so its taint covers all of it. When the continued run hands work off, that message becomes the handoff's (`task_service.hand_off`) and the final answer is a new message, as in any run that hands off. Without a checkpoint (in-memory ones don't survive a restart) it starts over.
- **Try again** (`services/run_retry_service.py`). `POST /orgs/{id}/runs/{runId}/retry` answers the message of a run that failed or was stopped. A failed run that had taken steps is queued again like Continue, so it goes on from its checkpoint and no tool call runs twice (a changed model is picked up at its next step). A stopped run, one that never took a step and one that worked through a local agent (a run has one local turn) get a new run for the same message. Pressed twice, it answers with the run already going. 409 `send_instead` when something else was asked in the chat since (another bot answering the same message doesn't count); a handoff's task can't be tried again. `GET /threads/{id}/runs` lists these runs as `unanswered` (at most 20, newest first, not the ones tried again since), so a chat opened later still shows what wasn't answered.
- **Rate limits.** The provider SDKs wait out a short rate limit themselves (2 retries, as long as `retry-after` asks, at most 2 minutes: the OpenAI SDK's own cap, and `SafeChatAnthropic`'s for Claude, whose SDK would otherwise wait hours with the run silent). A 429 that still ends the call goes to the backup model like any `provider_unavailable` error; without one, the run fails saying when to try again: the `retry-after-ms` / `retry-after` header, else the provider's words (Groq and OpenAI "try again in 1m12.5s", Gemini "retry in 25.4s"), as "Try again in 15 minutes". OpenAI's `insufficient_quota` (no credit left) says to add credit instead (`describe_model_error` in `runtime/chat_model.py`).
- Tests: `test_backup_model.py`, `test_refused_tool_call.py`, `test_continue_run.py` (real runs on SQLite).

### Plans, self-check and compaction

- **Visible plans.** Every bot is offered `update_plan(steps: [{step, status}])` (`runtime/plans.py`; status `pending`, `in_progress` or `done`, 12 steps at most), answered by its own graph node like `find_tools`: no approval and no `tool_executions` row. Each update saves a `plan_updated` event (`{messageId, botId, part}`, the web's `work-log` card titled Plan) and keeps the plan in the run's state (`plan`); `save_reply` puts the latest plan first in the reply's parts. A plan that can't be shown (no steps, a wrong status) is the bot's to fix: it's told why.
- **Working method.** `WORKING_METHOD` in `prompt.py`, kept short: say what you're about to do, look things up instead of guessing, show the plan of a longer job and tick it off, check every part of the request and every claim before saying it's done, answer with the outcome first, ask at most one question. Its tests check what it asks for, not its words.
- **Compaction.** A model call whose tool results add up to more than 100,000 characters sends its older results cut to their first 600 characters with a note saying what was cut (`runtime/compaction.py`); the latest three stay whole, and the run's state keeps everything. They are cut in one go, and then nothing changes until what is sent passes the budget again, so most steps of a long run still find their prompt in the provider's cache. A cut result from outside stays inside its `<untrusted-content>` label (the closing tag is put back), and every tool call keeps its answer, as providers require.
- **Too big for the model.** When the provider refuses a call for its size (longer than the model reads: LangChain's `ContextOverflowError` or the providers' words; or bigger than it takes at once: 413, like Groq's free tier past its per-minute token limit; `request_too_big` in `runtime/chat_model.py`), `ask_model` sends it once more with `compact(tight=True)`: every tool result but the latest cut to 600 characters, the latest to 4,000, with a note saying so. Only that call is lighter; the state keeps everything. Still too big: the run fails with the size message as before. Waiting wouldn't help, so this happens at once. Each later step that is too big is cut again the same way.
- Tests: `test_plans_and_compaction.py`, `test_request_too_big.py`.

### Helpers (ADR 0047)

`web.helpers(helpers: [{looking_for, task}])`, 2 to 4 of them, sends out readers that work at the same time and each bring back one finding. It is an ordinary recorded call, but the graph answers it: `prepare_call → start_helpers → helper (a LangGraph Send for each) → helpers_done → finish_call`.

- **A helper** (`runtime/graph/helpers.py`) is a small loop of the bot's own model calls (`ask_model`: budget, usage, refusals) and tool calls (`tool_pipeline`), with a clean context: its task and `helpers.SYSTEM`. `helpers.for_helpers` gives it the bot's `read` tools, without Team, Browser, Computer, Platform and `web.helpers`. A call the policy wouldn't run by itself is refused.
- **Limits** (`runtime/helpers.py`): `HELPERS_PER_RUN` 8, `HELPER_STEPS` 6 model calls, `HELPER_SECONDS` 180 with the last quarter for its report (a lookup that isn't back by then is closed as failed, and the helper told), `CALLS_AT_ONCE` 3, `FINDING_CHARS` 2,500. Not sent out when the run has under 45 seconds left. They use none of the bot's steps.
- **Its model** is `model_providers/smaller.smaller_model(bot's model)` when there is one, and the bot's own once that one can't answer. After a brief trouble (`chat_model.passes_by_itself`) the small one is asked once more first.
- **Its lookups** are `tool_executions` with `helper_of` set to the `web.helpers` call. They count for the receipt's sources, and are left out of the reply's tool lines and the chat's work digest. The answer to the call taints the run.
- **The chat** gets `helpers_updated` events: `{messageId, botId, id, helpers: [{n, lookingFor, status: working|done|failed, pages: [{title, url}], now?: {tool, args}, error?}]}`, with only the helpers that changed (the first event has all). The saved reply has the part `{"type": "helpers", id, helpers, pagesRead}`: how many pages they read together, since the record lists only those that fit.
- **After a restart** the finished ones keep their findings (LangGraph saved them) and the others start again; a lookup cut off in the middle is closed as failed.
- Not offered to local agents. Tests: `test_helpers.py` (`tests/support/helping.py` plays the bot, its helpers and the web), `test_helper_rules.py`, `test_helpers_postgres.py` (the restart).

### Receipts and the checker (ADR 0041)

Between a run's last answer and `save_reply` stands one graph node, `check_answer` (`runtime/graph/check_step.py`), with its logic in `runtime/checking/`:

- **Confirming.** After a tool call succeeds, the pipeline runs its `ToolSpec.confirm` when it has one (`runtime/confirming.py`): it reads the thing back, with its own short time limit, and the answer is kept in `tool_executions.confirmation`. It never changes the call's outcome and never makes it run again. A plugin without `confirm` shows "This app has no way to check it".
- **Sources.** `sources.check_sources` says for each link in the reply whether BotDesk's own page tools opened it in this run (by the address they went to and the one they ended up at, never by what a page or an app calls itself), or it only stood in an outside answer: then it isn't called invented, nor a source; and for each number and quote next to a link whether it's on the page behind **that** link. Only for a page a tool opened and gave to its end (`web.read` and the browser say where a page goes on, `next_start` / `more_text_from`, and a `note` when it may not be all): about any other it says nothing, for or against. What the bot wrote, saved or was told is never proof. Where a local agent did a part, it says nothing: BotDesk doesn't see what it read.
- **Worth checking** (`record.worth_checking`): the run acted outside BotDesk (or failed to, or nobody knows: `started`, or `unknown` once a local agent's turn ended), saved a file, read several sources, or was started by a routine or trigger. Only then is a model asked.
- **The checker** (`choose.choose_checkers`): a different model of the company that did the work. Another company's model only when `organizations.checker_companies` names it (null: nobody answered; `GET`/`POST /orgs/{id}/checkers` `{reader, allowed}`, owners and admins, one company at a time; a receipt's `offer` asks until then). The list is by the organization's and the server's keys, plus `onMembersKeys: true` for companies only members' own keys reach, without a model and never whose. Who read the work already needs no yes (`Chosen.already`); a model through OpenRouter counts only when its maker serves it (`_SERVED_BY_THEIR_MAKER`), never one with open weights. Both kinds of check go through `who_may_check.py`: once a run in this chat since the latest `/new` has read a member's computer (`runs.has_read`), only who has read the work already is asked, and after a backup took over from a local agent (`LocalTurn` of the run), nobody has. It gets the request, the answer and the records, and no tools. What came from outside is marked line by line, and what teammates handed back stands apart from the person's request. One check, and one more after a correction (45 seconds each, whoever looks); if its provider is down, slow or out of budget, the reply is saved with a note that nobody checked it.
- **A problem** goes back to the bot once (state `check.state = "sent_back"`, with the first answer kept), to correct its words and nothing else (`graph/correcting.py`): that model call has no tools and reads its tools' answers as text, a call it makes anyway is dropped, no route leads to a tool in that state, a call already on its way in an older version's checkpoint is refused (also once approved), and messages sent meanwhile are left to their own runs. An answer that comes with a call, or empty, isn't used: the first one stands, with its receipt. An answer it left as it was isn't checked again. If the run then fails, runs out of time or is stopped, the first answer is saved with what was found. A local agent's work isn't sent back; its receipt carries the message that asks for it.
- **When the check breaks or is cut off** (a bug, Stop, out of time), the reply is saved with a receipt all the same: what BotDesk looked up itself, and a note that no other AI got to look.
- **The receipt** is the reply's last part (`{"type": "receipt", …}`, shape in `checking/receipt.py`) and `runs.receipt`. Checks are usage records of kind `check`.
- **A second opinion** (`checking/second_opinion.py`): once an approval for an outside action is asked, in the background, the checker holds the exact action against what a person wrote (`request_behind`), never against what the run read, nor what stands before the latest `/new`. The model answers with two quotes (`asked`, `does`), never a sentence: BotDesk finds both word for word in the person's messages and in the action, and writes the sentence itself; without both, or with a web address in one, there's no warning. Only a finding is shown (`approvals.second_opinion` → `secondOpinion {sentence, checker}`, event `approval_opinion {approval}`). It gets the person's messages before the request too, those the run itself reads; a quote from one of them is called "an earlier message", not "the request". Usage kind `second_opinion`: at most 3 per run, and 5 calls together with the checks (`connected.MOST_CALLS`). One still `looking` a minute after it was asked was cut off by a restart: it's `unavailable` from the run's next question on, and doesn't count. Tests: `test_second_opinion.py`, `test_who_may_check.py`.
- `bots.checks_enabled` (`checksEnabled`) switches the model off, not BotDesk's own look-ups.

### Undo (ADR 0051)

A person takes back what a bot did, where they read about it. A tool says how it's undone (`ToolSpec.undo`, next to `confirm`); no `undo`, no button. Shipped: Gmail's `add_labels`, `remove_labels`, `archive`, `trash` and `create_draft`, the Files tools `save`, `edit` and `delete`, and the demo's draft.

**Request:** `POST /api/v1/orgs/{org}/actions/undo` with `{"actionIds": ["…"]}`: the `undo.actionIds` of one row, 1 to 100, all of one chat. **Answer (200):**

```json
{"results": [{"actionId": "…", "state": "undone", "detail": "The draft is in Gmail's Trash."}],
 "by": {"id": "…", "name": "Ali"}, "at": "2026-12-23T12:05:00Z"}
```

- `undone`: it's back the way it was. `kept`: it changed since, or can't be put back any more, so nothing was touched; it isn't offered again. `failed`: not now (the app didn't answer, the account needs reconnecting, someone else is at it, the bot still works on it, no time left, the bot that asked it for help still works, a later change of the bot has to be undone first, what a file holds now can't be kept or isn't what BotDesk saved there); it stays offered.
- `detail` is one plain sentence, or null. `by` and `at` say who really undid it last and when, so a second click, or a second person's, gets the first one's; both are null when nothing was settled, and `by.id` is null once that account is gone.
- 404 when an action isn't in a chat you're in, 400 for more than one chat, 403 with a sentence when only someone else may decide it.

**A receipt row** about what the bot did (not one with a finding) carries, next to the fields it had:

```json
{"state": "confirmed", "title": "Archive an email thread · 14 times", "count": 14, "actionId": null,
 "actionIds": ["oldest", "…", "newest"],
 "undo": {"actionIds": ["…"], "removes": ["report.md"]},
 "undone": {"count": 12, "by": {"id": "…", "name": "Ali"}, "at": "2026-12-23T12:05:00Z",
            "detail": "2 of 14 stay as they are: they changed since, or can't be put back any more."}}
```

- `undo`: what can still be undone, newest first, at most 100 at once; null or missing: no button. It's offered only while the record has something to go by (`undo_marks.mark`): not when the call changed nothing, when what was there couldn't be kept or was never noted (from before this), or when the account it used is gone. It doesn't look whether a file's kept version is still there: after 30 days, or when it made room, pressing says it can't come back.
- `undo.removes`: the paths of the files that would go away because the bot made them, each once; empty when none. The web asks before it removes one. A list, because one row can stand for several.
- `undone`: null or missing: nobody tried. `state` stays what it was, because a row can be undone in part: both can be there.
- `count` 0 with a `detail` and `undo: null`: nothing was undone, because it changed since. For one action `detail` is the tool's own sentence.
- Every row has `actionIds` (empty when it isn't about an action). Receipts saved before this have none of the three and offer nothing.

**An away action** (`done[].actions[]` and `failed[].actions[]`) has the same `undo` and `undone`. It offers nothing done on another member's own account.

**Continue and Try again** don't take a run up again once something it did, or a teammate it asked, was undone: its saved step still says that was done. Both answer 409 with code `send_instead` and "Something this bot did was undone, so it can't just go on. Tell it what to do now." (`undo_marks.CANT_GO_ON`), and the new message's run reads in the chat what was undone. An undo that `failed` counts too, as only its answer may have got lost; the sentence is then `run_retry_service.MAYBE_UNDONE`. A reply that stopped at its limit says so beforehand: its `limit-stop` part gets `"cantContinue": "<that sentence>"` when something of its own run is undone (missing otherwise), so the web can leave Continue out. A run without a reply has nothing to say it in. An undo and one of these two at the same moment wait for each other at the run's row.

**Live:** two `message_saved` events, no new kind. The chat's line, a system message with one `text` part whose `author` is `{"type": "system", "id": "<who undid it>"}`: "Ali undid: Draft saved for sara@acme.dev", "Ali undid 12 × Email thread archived". And the reply again, under its own id, with its receipt as it is now. Then `trust_updated` and the bot's own line when it lost something.

How it works (`controllers/undo_controller.py`, `services/undo_service.py`, `runtime/undoing.py`):

- **Who:** members of the chat who may decide this action's approval (`approval_service.refuses`, the one rule `decide` uses): the owner of a member's own account, the person whose computer was read. No bot tool, event or link starts an undo.
- **Through which account:** the connection saved on the action (`tool_executions.connection_id`), whatever the bot uses now. Removed since: `kept`, never another account.
- **Once:** `tool_executions.undo_state` goes empty → `started` → `undone`, `kept` or `failed`, and the move to `started` is one conditional UPDATE. A crash leaves `started`; after a minute anyone who may can press again, and every tool's `undo` is safe to repeat. 15 seconds each, 50 for one click; no database connection is held meanwhile.
- **The last change first** (`undo_service.not_yet`): while a later call of the same run at the same place (`ToolSpec.changed`), or around or inside it, can still be undone, the answer is `failed` with "The bot changed this again after that. Undo that first.", and it stays offered. Asked for together they go newest first, by when each call ended. For files the same goes for later calls of other runs and, in the shared folder, other bots (`file_undo`, with the file's row locked), also while such a run has saved the file and not yet recorded it. While the run, or one above it (`parent_run_id`), isn't over, the answer is `failed` with "The bot is still working on this. Undo it when it's done."
- **Telling** is one transaction under the chat's lock: the line (`undo_message_id`, so never twice), the bot's trust (`lost_trust(reason="undone")`, once per kind of action), the receipt in the reply and in `runs.receipt`. A crash before it is made good by the next click, in the name of who undid it.
- **Words from outside** (a subject, a file's name, an app's error) are one line, cut, with hidden characters shown (`undo_marks.plain_line`).
- **Tests:** `tests/undo/` (and `test_undo_postgres.py`: people clicking together), `tests/files/test_undo_files.py` (every storage), `test_undo_interrupted.py` (lost answers, crashes, words the list doesn't know), `test_undo_files_postgres.py` (people and bots at one file at once), `plugins/gmail/tests/test_undo.py`. Not yet tried with a real Gmail account: Google's docs name no limit on moving a draft's message to Trash, but don't show it either.

### The loop's guard rails

- **Tool answers are cut for the model.** `tool_pipeline.fit` keeps the start and the last 2,000 characters of an answer over `RESULT_CHARS` (12,000), with a note of how much was cut, never more than the limit in all; an outside answer is cut inside its `<untrusted-content>` label, so the label always closes. Only the model's copy is cut: the saved result and the tool line keep it whole.
- **Reading on.** The note in a cut answer names the call and where the cut is, and `read_result(result, start | find)` (`runtime/read_result.py`) gives the next part, or the places where some words are, from the answer saved in `tool_executions`: the tool doesn't run again. Only results of the same run. Outside text is labelled again. A local agent has it too. What compaction cut from an older result names it as well.
- **Free steps.** A step whose calls are all `update_plan`, `find_tools`, `read_skill` or `read_result` doesn't count toward the step limit, up to `FREE_STEPS` (10) a run (`free_steps` in the run's state): it raises the run's own `max_steps` by one (`run_service.give_free_step`), so `steps_used` still counts every model call and Continue's "as many steps again" stays right. LangGraph's own recursion limit follows the run's step limit (`runner.recursion_limit`), and hitting it anyway fails the run with code "limit", so Continue works.
- **One reminder.** A step that answers with no text and no calls gets `ANSWER_REMINDER` added to the run's turns (never to the chat) and one more, free, model call. Once a run.
- **Loop guard** (`runtime/loop_guard.py`): the same call (tool and arguments) three times in a row, or three calls in a row that failed or were refused, adds a note to that call's answer telling the bot to change approach. The run carries on; the step limit still ends it.
- **Edits apply mid-run.** Before every step the run reads its bot again (`run_service.bot_now`, one query): name, instructions and models for that step's prompt, and before every tool call the level (the strictest of the bot's, the run's own and the organization's ceiling), so making a bot stricter reaches a run already going. A backup that took over keeps the run unless the bot's models change (`configured_models`).
- **Reads together (multitasking).** When a step asks for two or more tool calls in a row, `run_reads` prepares them with the same pipeline (validated, decided, recorded); every call that runs without asking and only reads (risk `read`) runs at the same time (`asyncio.gather`), and the answers reach the model in the order it asked, with the loop guard applied to each. A call that asks, writes, sends or hands off stops the batch and goes one at a time (`prepare_call`).
- **Unknown tools** get the closest of the run's own tools (`difflib`, never a tool the bot doesn't have).
- Tests: `test_agent_loop.py` (real runs on SQLite).

### The Manager's BotDesk tools (ADR 0029)

- **`platform`**, a core plugin shown as "BotDesk": off for every new bot (`OPT_IN_PLUGIN_IDS`); the Marketplace's **Chief** template has it on ([ADR 0044](../adr/0044-the-marketplace-holds-four-bots-that-work.md)), and anyone who may edit a bot can switch it on.
- **As the person who asked.** `api/platform_tools.py` (`PlatformTools`, the plugin's `PlatformAccess`) finds the run's requester and their role, and calls the same controllers as the web's routes, so the bot can do for someone what they could do in the app, and no more. A run with no requester is refused.
- **Reading (`read`):** `platform.list_bots`, `platform.get_bot` (settings, instructions, tools on and off, routines), `platform.list_approvals` (what waits, never decided by a bot), `platform.usage` (spend over the last days and per bot this month).
- **Changing the team (`write-external`: asks under Ask before acting):** `platform.create_bot` (never freer than Ask before acting, or the organization's stricter default), `platform.switch_tool_off`, `platform.pause_routine`, `platform.resume_routine` (a routine is found by its name).
- **Steering or giving power (`credential`: always asks):** `platform.edit_bot` (name, role, instructions, model), `platform.create_routine`, `platform.switch_tool_on`, `platform.set_security_level`; **spending (`spend`):** `platform.set_budget`.
- **Removing (`destructive`: always asks):** `platform.delete_routine`, `platform.delete_bot` (through the web's own delete: its handoffs end, its runs stop, its files and computer go).
- **Who decides:** only the person who asked (`approval_service._require_asker_for_platform`), and never by an *Always allow* rule (`approval_rules`, `ACTS_FOR_SOMEONE`). **Never itself:** a change to the bot that's asking is refused (`CANT_CHANGE_ITSELF`), even once approved. Refusals are `NotDone` (the call failed, nothing changed); anything unexpected asks a person to check.
- Tests: `tests/tools/test_platform_tools.py`.

### Webhook triggers (ADR 0027)

A bot's webhooks: secret URLs any app can post events to ([ADR 0027](../adr/0027-webhook-triggers.md)). Owners and admins add, change and remove them; everyone in the organization sees them, never their secrets (only a SHA-256 and the last 4 characters are kept).

| Method | Path | Does |
|---|---|---|
| GET | `/orgs/{id}/bots/{botId}/webhooks` | The bot's webhooks: name, instructions, `secretHint`, `enabled`, `received`, `lastReceivedAt` |
| POST | same | `{name, instructions}`: a new webhook; its `url` is in this answer only (admins) |
| PATCH | `…/webhooks/{webhookId}` | `name`, `instructions`, `enabled` (admins) |
| POST | `…/webhooks/{webhookId}/new-url` | A new URL; the old one stops working at once (admins) |
| DELETE | `…/webhooks/{webhookId}` | Remove it (admins) |
| POST | `/hooks/{secret}` | **The door apps post to**: no session; a JSON or text body of at most 64 KB; 202 once its task is queued, 404 for an unknown or switched-off webhook (or one whose adder left), 413 too big, 429 past 30 events a minute |

An event works like a Gmail trigger's (`trigger_service.record`): in the bot's DM with whoever added the webhook, a system message ("Stripe payments received an event") with a `trigger-event` part, and a queued run that acts for them and **starts tainted**. `trigger_prompt` puts the body inside `<untrusted-content>` and the webhook's own instructions after it. The hooks path is exempt from the origin check (no cookie is used there). Tests: `test_webhooks.py`.

### Local agents (ADR 0033)

A bot whose model is `desktop:<agent>/<model>` (`claude-code`, `codex`, `opencode`, `antigravity`, `copilot`) has its model step done by that AI tool on the **requester's own computer**, through the BotDesk desktop app and the member's own plan. The full contract: [local-agents-contract.md](../architecture/local-agents-contract.md).

People (session cookie); a desktop belongs to a person, not an organization, and anyone else's answers 404:

| Method | Path | What |
|---|---|---|
| POST | `/desktops` | `{name, platform, appVersion}` → 201 `{desktop, token}`: the token (`bdd_…`) is in this answer only; at most 10 per person (409) |
| GET | `/desktops` | `{desktops}`, newest first: `online` (seen in the last 90 s), `lastSeenAt`, `tokenHint`, `agents` (the app's last report) |
| PATCH | `/desktops/{id}` | `{name}` |
| DELETE | `/desktops/{id}` | 204: the token stops working; the turn it works on fails ("Ali's PC was unlinked."), turns waiting for it are cancelled |
| POST | `/desktops/link-code` | → 201 `{code, expiresAt}`: links a computer that's always on ([ADR 0052](../adr/0052-bots-that-work-while-your-laptop-is-closed.md)). Works once, for 10 minutes; a new one, or a new password, ends it. Only its hash is kept (`desktop_link_codes`, one row per person). 409 with 10 computers |

**Linking with a code** has no session and no token: `POST /desktop/link` with `{code, name, platform, appVersion}` answers as `POST /desktops` does, with `alwaysOn: true`. One `DELETE … RETURNING` finds the code and uses it up, so two callers never both get a token. A wrong, a used and an expired code get the same 400. 10 tries a minute per address (`auth_limits.use_link_code`).

**Which computer takes a turn** is `desktop_service.ready_desktop`, for the hand-over, for "Use another model" and for the default model: the one this bot's last turn for this member in this chat ran on, while it's online; else an always-on one that's online, then any other that is (the one linked last, so it doesn't change with every poll); else the one seen last, which the turn waits for. Only computers whose last report names the bot's model count, unless none does. A turn nobody has begun moves when its computer goes off: the computer that would get it now takes it at its next call (`local_turn_waits.take_next`), with the whole chat.

The desktop app and the `botdesk` command (`Authorization: Bearer <desktop token>`; never a session, and a session cookie doesn't work here; 401 for a wrong or unlinked token; 600 calls a minute per desktop; every call moves `lastSeenAt`):

| Method | Path | What |
|---|---|---|
| GET | `/desktop` | The desktop (checks the link) |
| DELETE | `/desktop` | 204: unlinks itself, as `DELETE /desktops/{id}` does (`botdesk unlink`) |
| PUT | `/desktop/agents` | `{appVersion, agents}` (≤ 10): unknown agents are dropped, names are BotDesk's, an agent that isn't ready keeps no models |
| GET | `/desktop/turns/next?wait=0..25&running=a,b` | Takes the oldest turn to work on (`LocalTurnOut`, now `working`), or waits for one: 204. `running`: the turns the app has an agent for, so one that lost its agent is handed out again; without it (0.2.1 and older) each turn comes once |
| POST | `/desktop/turns/{id}/events` | `{events}` (≤ 200; `[]` is a heartbeat) → `{stop}`. Words become `message_delta` on the run's reply message; steps become tool executions (`local.<agent>.<tool>`, the first 200 kept) with `tool_started`/`tool_finished`; a status sets the turn's `detail`; a `plan` is kept on the turn, sent as `plan_updated` and saved with the reply |
| POST | `/desktop/turns/{id}/permissions?wait=0..25` | `PermissionAsk` → `{decision: allow \| deny \| pending, approvalId, message}`: the policy decides from the kind (read/search/think → `read`; fetch → `read`, egress open; edit/move → `write-external`; the rest → `destructive`), or an approval only the desktop's owner decides, yes or no |
| GET | `/desktop/turns/{id}/tools` | `{tools, instructions}`: BotDesk's tools for this turn ([below](#botdesks-tools-in-a-local-turn-adr-0036)) |
| POST | `/desktop/turns/{id}/tool-calls?wait=0..25` | `{callId, name, arguments}` (≤ 200 KB) → `{status: done \| pending, text, isError, waitingFor}`: makes the call, or says how it's going; the same `callId` is the same call |
| POST | `/desktop/turns/{id}/tool-calls/{callId}/withdraw` | 204: the agent stopped waiting, so an unanswered approval expires |
| POST | `/desktop/turns/{id}/finish` | `TurnFinish` → 204 (safe to repeat): the reply, the agent's session id (the next turn in the chat continues it), usage (provider `desktop`, cost 0, estimated) |

Another desktop's turn answers 404, a turn that isn't working 409. The run (`runtime/graph/desktop_turn.py`) makes the turn on one of the requester's desktops that has the agent ready, then pauses as `waiting_desktop`; whatever ends the turn resumes it: a reply goes on to `save_reply`; a failed or expired turn goes to the bot's backup model (a `desktop:` backup is refused, 422) or fails the run; a cancelled one cancels it. No such desktop (or no requester): the backup answers, or the run fails with `code` `local_agent_unavailable`. `expire_local_turns` (every minute) fails turns that worked for longer than `LOCAL_TURN_MAX_SECONDS` (3600, sent to the app) plus `LOCAL_TURN_LOST_SECONDS`; only working time counts, and a local agent's question stays open as long as any other approval (ADR 0040). `GET /orgs/{id}/models` lists the caller's own ready local models (provider `desktop`, name `Claude Code · Sonnet`), and `/providers` adds "On your computer" for a member with a linked desktop. Tests: `tests/local_agents/`.

A bot works on one request per chat at a time: while its run there is `waiting_desktop`, `claim_run` doesn't start another run of the same bot in that chat (ADR 0040). Such a run isn't retried every second either: the run ahead of it starts it when its turn ended or it was stopped (`RunManager._start_queued_behind`). What a person wrote meanwhile gets one answer: their newest run reads it all, the others end `cancelled` as read (`run_service.read_together`). The chat's other bots, and teammates the turn hands tasks to, don't wait for it.

#### Local turns wait and carry on (ADR 0040)

The rules, with every number: ["Waiting and resuming" in the contract](../architecture/local-agents-tools-contract.md#waiting-and-resuming-adr-0040). In short, a turn whose plan is used up, whose computer is away, or whose agent only waits for a person or a teammate stays open, and goes on in its agent's own session. A waiting turn is one row: no worker, connection or job.

- `services/local_turn_waits.py` decides when a turn starts to wait, goes on or gives up; `local_turn_record.py` knows what was done and what the agent hasn't heard; `local_turn_core.py` has the locks (the run first, then the turn), the clock and the waits; `local_turn_service.py` is what the desktop app and the run call.
- A turn goes on only when that repeats nothing: in the agent's session, with BotDesk's record in the prompt, and a call made before is answered from the record. Tests for each point where something can stop: `tests/local_agents/test_waiting_for_a_limit.py`, `test_waiting_for_a_computer.py`, `test_parking.py`.
- `POST /orgs/{id}/runs/{runId}/local-turn/carry-on` and `…/local-turn/switch {modelId}`: the requester lets it use another window of their plan, or gives it to another model.
- Settings: `LOCAL_TURN_WAIT_SECONDS` (300, then the backup model, or it waits), `LOCAL_TURN_LOST_SECONDS` (120), `LOCAL_TURN_OFFLINE_HOURS` (24), `LOCAL_TURN_PARK_SECONDS` (300).
- The desktop app 0.2.1 and older gets each turn once: only the plan's and the computer's waits before a turn begins work with it.

#### BotDesk's tools in a local turn (ADR 0036)

The agent gets the bot's own tools (`services/local_tool_service.py`, the [tools contract](../architecture/local-agents-tools-contract.md)): connected apps, files, skills and teammates. The desktop app shows them to it as an MCP server.

- A call goes through the same `tool_pipeline` as any bot's, with the run's level and taint now. It runs in the API process, in the request that asks first after it may run, at most once however often the app asks.
- Each ask first checks, under the run's and the turn's row locks, that this desktop's turn is still `working`, isn't stopped, and that its requester is still a member. So nothing starts after the turn ended.
- A risky call makes an ordinary Approval: the usual people decide it, **Edit** and **Always allow** work, and deciding wakes the waiting request instead of resuming the run.
- Once the agent has read something on the computer, a call that could take it out (`external-send`, or egress `open`) asks, here and wherever its work goes: teammates it hands tasks to (and back with their answer), bots its reply mentions, the backup model (`local_turns.has_read`, `runs.has_read`, ADR 0042). When only that made the agent's own call ask, only the computer's owner decides.
- A bot with more than 50 tools gets the core and most used ones plus `find_tools` and `use_tool`. `team__handoff` answers with the teammate's result, `pending` until then.
- The turn's instructions hold what any bot is told: its name, the memories recalled, the chat's summary, the task it was handed and the date (`runtime/local_prompt.py`).

### Skills (ADR 0025)

The organization's **Skills library** ([ADR 0025](../adr/0025-skills.md)): know-how in the [Agent Skills](https://agentskills.io) folder format, `SKILL.md` (YAML frontmatter `name` and `description`, then the instructions) plus reference files, kept as text in the `skills` table (`files` JSON, `SKILL.md` first; 512 KB and 100 files per skill). `bot_skills` says which bots have each one.

| Method | Path | Who | Does |
|---|---|---|---|
| GET | `/orgs/{id}/skills` | members | The library, by name, with `botIds` |
| POST | `/orgs/{id}/skills` | admins | Write one: `name` (lowercase words with hyphens), `description` (when to use it), `instructions` |
| GET | `/orgs/{id}/skills/{skillId}` | members | One skill with its `instructions` (SKILL.md without the frontmatter) |
| PATCH | `/orgs/{id}/skills/{skillId}` | admins: `description`, `instructions`; members: `botIds` | Change it; its other frontmatter keys and files stay |
| DELETE | `/orgs/{id}/skills/{skillId}` | admins | Out of the library and off every bot |
| GET | `/orgs/{id}/skills/search?q=` | admins | skills.sh's search: `ref` ("owner/repo/skill"), `name`, `source`, `installs` |
| POST | `/orgs/{id}/skills/preview` | admins | `{ref}` → the instructions, every other file with its text (`otherFiles`), the download's `hash`; `taken` when the name is in use |
| POST | `/orgs/{id}/skills/import` | admins | `{ref, hash}`: downloads it again; 409 if the hash changed since the preview or the name is taken |
| GET / PUT | `/orgs/{id}/bots/{botId}/skills` | members | The skill ids switched on for a bot / exactly these |

- **skills.sh** is called with the `Outbound` transport (`GET https://skills.sh/api/search?q=`, `GET /api/download/{owner}/{repo}/{skill}`), user agent `BotDesk`, no redirects, an answer read no further than 4 MB. Paths that leave the skill's folder are dropped; a download without `SKILL.md`, over 512 KB or over 100 files is refused. The imported copy is the organization's: nothing updates it.
- **In a run:** `load_context` reads the bot's skills (name, description) into `skills` in the run's state; the system prompt lists them (`runtime/skills.py`, `skill_lines`). `read_skill(name, file?)` is offered first, before `find_tools`, only to a bot with skills, and answered by its own graph node like `find_tools`: no approval, no `tool_executions` row. It reads the skill now (`skill_service.read`), so one switched off mid-run isn't read; with no file it answers the instructions and lists the skill's other files. One read is cut at 40,000 characters.
- Frontmatter is read as plain YAML: no aliases (a few lines can expand into gigabytes) and at most 8 KB; anything else reads as no frontmatter. Saving a bot's skills locks the bot's row (a skill's bots, the skill's), and a clash with a change made at the same moment is a 409 to try again.
- Skill text is trusted like a bot's instructions (an owner or admin chose it); what it asks for still goes through the tools and the policy. Scripts in a skill are kept as text and never run.
- Tests: `test_skills.py` (the library, bots, roles, skills.sh search, preview, import, a changed hash, bad downloads) and `test_skills_in_runs.py` (real runs on SQLite: the prompt, `read_skill` and its files, a bot without skills, one switched off).

### MCP servers

Slices 7.2-7.4 ([ADR 0012](../adr/0012-mcp-servers.md); what changed while building 7.3/7.4: [ADR 0016](../adr/0016-mcp-sign-in-and-review-as-built.md), proposed). An owner or admin adds a remote MCP server (Streamable HTTP over https); it becomes the organization's plugin `mcp-<8 hex>`, and its tools are offered to bots only after an admin reviews them and the server is on in a bot's Tools. Manual test: [docs/testing/mcp.md](../testing/mcp.md).

- **Table** `mcp_servers` (`models/mcp_server.py`, migrations `73107c948749` and `d4b8e1f0a372`): org, `short_id`, name, URL, `auth_kind` (`none` | `header` | `oauth`), `auth_header` (the name), `encrypted_auth` (the header and value, or an OAuth client secret, sealed with the credential vault's key; never returned), `oauth` (what discovery found, the client id and how it was got; no secret), `status` (`active` | `unreachable` | `needs_sign_in`) + reason, `own_app_only` (an admin's word that the server opens no address outside its own app: its tools then have egress `fixed`, [ADR 0055](../adr/0055-a-connected-server-that-only-works-in-its-own-app.md); migration `5a9d3c7e1f42`), `tools` (the **tool snapshot**: per tool the server's name, the local name, title, description, schemas, annotations, a SHA-256 hash of name, title, description and schemas, and the review fields `state`, `enabled`, `risk`, `approvedHash`, `previous`), `tools_hash`, `last_checked_at`, `created_by`. Adding, refreshing, reviewing and removing write `mcp_server.*` audit lines; a risk change writes `mcp_tool.risk_changed`. Adding and refreshing call the server (listing, sign-in discovery and registration) with the request's transaction closed, then read the server again and save; a review, a refresh, a call that found the tools changed and the sign-in callback change the snapshot under `SELECT … FOR UPDATE` on the server's row, so none undoes another. `statusReason` is BotDesk's own sentence, never the server's words (an MCP error becomes "The server answered with an MCP error…"). Each sign-in request (discovery, registration, the code exchange, refresh, revocation) has 15 s in all, not only per read.
- **Module** `services/mcp_server_service.py`: `add`, `refresh`, `review`, `start_sign_in`, `finish_sign_in`, `remove`, `list_servers`, `tools_tab`, and `org_registry(db, registry, org_id, runtime)`, the loaded plugins plus this organization's servers built from their snapshots (only tools offered now). The Tools tab (`GET/PUT /bots/{id}/tools`), the approvals routes and the run's toolset use it. `McpRuntime` (vault, network, the shared `OAuth`, a sessionmaker) lives on the run manager (`runs.mcp`); `ALLOW_PRIVATE_MCP_URLS` sets its network. Pure parts: `mcp/snapshot.py` (snapshot, naming, the review diff) and `mcp/oauth.py` (discovery, registration, token and revocation requests).
- **Names:** tools are `mcp-<id>.<local>`: the server's name lowered to `[a-z0-9]` words joined by `_`, starting with a letter, at most 48 characters, with a 6-hex hash suffix when cut or taken, so `mcp-<id>__<local>` fits the providers' 64. A local name never changes across refreshes. Tools whose schemas are over 64 KB are left out.
- **Review (7.4).** A new server's tools (and a signed-in server's first listing) are `pending`: nothing is offered to a bot until an admin approves it on Review tools (`PUT …/tools`), choosing which are offered and each one's risk (never below `read`; lowering below `external-send` is audited with `lowered: true`). `toolsHash` must be the one the admin looked at (409 otherwise). Servers saved before 7.4 read as approved, offered, `external-send`.
- **Drift.** Every call first lists the server's tools again and compares the tool's hash with the approved one: a changed or vanished tool fails with "This tool changed on the server; an admin must review it in Connect apps before bots use it again.", and the new listing is recorded at once, so Connect apps shows the badge without a Refresh. Refresh records the same. `review_diff`: unchanged tools keep the admin's choices; a **changed** one is not offered and keeps `previous` (title, description, input and output schema as approved) for the diff; a **new** one is `pending`, off; a **removed** approved one shows as `removed` until the next review (and is approved again if it comes back unchanged). `toolsChanged` counts what waits for the review.
- **Bot Tools.** Each MCP server's entry has `mcp: {toolsWaiting, problem, orgAccount}`; a server with nothing offered now is still listed (no tools). Switching a server that uses the organization's key or sign-in (`orgAccount`) on or off takes an owner or admin (403 "Only owners and admins can switch … it uses the organization's sign-in."): that binds an org-owned account (ADR 0010 §3). Keyless servers, as before: any member.
- **OAuth sign-in (7.3).** `mcp/oauth.py` + the shared 5.3 flow, not the SDK's `OAuthClientProvider` (ADR 0016). Discovery: the 401's `resource_metadata` (else the well-known Protected Resource Metadata addresses, path first; none at all means the server's origin is its own authorization server), whose `resource` must be the server's origin and a prefix of its path, then the authorization server's RFC 8414 / OpenID metadata (its `issuer` must match; PKCE S256 required). Client, in the spec's order: a pasted client ID (and secret, sealed); a **Client ID Metadata Document** (`{API_PUBLIC_URL}/api/v1/oauth/client-metadata/<server id>.json`, when the authorization server advertises `client_id_metadata_document_supported` and `API_PUBLIC_URL` is public https); else dynamic registration (RFC 7591, public client, `token_endpoint_auth_method: none`). The authorize URL carries `state` and the PKCE challenge from `oauth_flows`, `resource` (RFC 8707) and the scopes (the challenge's, else the metadata's `scopes_supported`). The callback (`/api/v1/oauth/callback`, shared with Google) consumes the flow, re-checks that the user is still an owner or admin, checks `iss` (RFC 9207: required when the authorization server says it sends one), exchanges the code with the verifier and `resource`, lists the tools with the new token and saves the organization's connection (`connector_id` = the plugin id, `owner_kind` org, sealed by the vault); signing in again reconnects the same row.
- **Tokens in use.** Before each call the access token is refreshed when it has under a minute left, with the same lease, backoff and `needs_reconnect` as Google (`OAuth.refresh_with`), sending `resource` too. A refused refresh or a 401 with a token leaves the sign-in `needs_reconnect` (the server shows Reconnect). A **403 `insufficient_scope`** fails the call with "<name> needs more access than it was given (<scopes>)…", marks the sign-in `needs_reconnect` with that reason (shown as the server's `statusReason`) and adds the scopes to the server's, so Reconnect asks for them; nothing is retried inside the run. Removing the server or disconnecting the sign-in (Your connections) revokes the refresh token at the authorization server's `revocation_endpoint` (RFC 7009) after the commit, best effort.
- **Safety:** every MCP tool starts as `external-send`, egress `open`, untrusted output, not idempotent; annotations are kept to show and never set risk. So under *Ask before acting* every call asks unless an admin lowered it, and its result (including an `isError` one, which reaches the model as `{"text", "isError": true}`) taints the run. A call is limited to 60 s in all (re-check + call), results are cut at 256 KB of text, and the 7.1 client's rules apply: SSRF guard with the checked IP pinned, https only, one origin, 8 MB response cap, sampling/elicitation/roots refused. Every sign-in address (metadata, registration, token, revocation, and the authorize page) is checked the same way (https, no user info, public unless `ALLOW_PRIVATE_MCP_URLS`), connected to through the guard with no redirects, and read with a 256 KB cap; scopes from a server are kept only when they are RFC 6749 scope tokens (at most 30). Tokens, codes, verifiers and client secrets never reach a response, a log line or an audit line (`tests/apps/test_mcp_oauth.py` checks with a marker). Arguments go through as sent (the server checks them against its schema; the model is shown that schema). Of the MCP errors a call can get, only a refusal before the tool ran (JSON-RPC method not found or invalid params, `McpRefused`) reaches the model, as tainting `isError` output; any other MCP error, an answer that isn't MCP, or a tool asking for input may come after the tool ran, so the call's outcome is unknown and the run stops for a person (see Tools and approvals). The URL is shown to every member: keys belong in the header, never in the query string.
- **Icons.** A server's own icon, named in its handshake's `serverInfo.icons` (MCP 2025-11-25), is kept as a data: URI in `mcp_servers.icon` (migration `e5b9d3a7c214`) and returned as `iconUrl`, so the web shows it without any browser calling the server's site. `mcp/icons.py` picks one (any background or light first, a vector, then the raster closest to 128 px) and takes it only from the server's own site (its host, its parent domain or www. of it, never a sibling, which on shared hosting is someone else's), through the same guard as calls (no redirects, private addresses refused), uncompressed (`Accept-Encoding: identity`; a compressed answer is refused on its headers), at most 64 KB, and only PNG, JPEG, WebP, GIF or SVG by the answer's type; an inline data: icon (base64 or percent-encoded) is checked the same way. Taken when the server is added, refreshed or signed in to; a refresh whose icon doesn't load keeps the old one, and a server that names none any more has none.
- **Tests:** `tests/apps/test_mcp_servers.py` and `tests/apps/test_mcp_review.py` against a real MCP server (the SDK's server side under uvicorn, reached as `mcp.test` through the guard with the test network); `tests/apps/test_mcp_oauth.py` adds one behind a bearer check (401 challenge, 403 step-up) and a fake authorization server (`httpx.MockTransport`: PRM, RFC 8414 metadata, registration, token, revocation).
- **Later:** member- and bot-owned MCP sign-ins (ADR 0012 §3 allows them; v1 has the organization's only); a drift check when nobody calls the tool or presses Refresh (a scheduled re-list); per-server call timeouts; `x-mcp-header` checks.

### Own APIs

[ADR 0060](../adr/0060-connect-any-app-that-has-an-api.md). An owner or admin connects an app by the address of its API and a key ("Connect any API"); it becomes the organization's plugin `api-<8 hex>` with the tools `look_up`, `read`, `change` and `delete`.

- **Table** `own_apis` (`models/own_api.py`, migration `2c7d9e5a1b68`): org, `short_id`, name (unique in the org), `address`, `key_kind` (`none` | `bearer` | `header` | `query` | `basic`), `key_name` (the header's or parameter's name; never a user name), `encrypted_key` (sealed with the credential vault's key, never returned), `about` (an admin's words for the bots), `docs_url`, `docs_kind` (`description` | `page` | `none`), `docs_problem`, and `operations`: what its OpenAPI 3 or Swagger 2 description says it can do, kept short (at most 1,500; `operation_count`, `operations_left_out`), read only when a bot looks something up. `tool_executions.tied_to` (migration `3f8a6c1d7b42`) keeps which address and key a call was decided for (a hash, also the plugin's `version`); with others it isn't done. Audit lines: `own_api.added`, `.changed`, `.key_replaced`, `.refreshed`, `.removed`.
- **Pure parts** in `src/own_apis/`: `address.py` (what a path may be, headers a bot may set, names that turn a request into another one), `wording.py` (what a request's words say it does: addresses a `read` won't open, unless the description lists them as reading, and which changes delete or move money), `key.py` (where the key goes, and blanking it in every form it can come back in), `description.py` (the reader, with limits for descriptions made to never end; it stops by itself when its time is up, since nobody can stop a thread, and two are read at once at most) over `plain_yaml.py` (YAML that can't stop the server), `calls.py` (one request; what its answer means).
- **Services.** `own_api_service.py` (add, change, refresh, try, remove), `own_api_tools.py` (the plugin's manifest, made from the row). `org_plugins.py` is what the rest of the API asks: `org_registry` (the loaded plugins plus this organization's MCP servers and own APIs) and `tools_tab`.
- **Requests** go through the same guard as MCP servers (`McpRuntime.http`: https, public addresses, the checked IP pinned; `ALLOW_PRIVATE_MCP_URLS` opens private ones), without following redirects, 60 s and 512 KB each. A finished change whose answer can't be read (packed another way than gzip, or too large) is still reported as done. Their paths aren't logged: an address can hold a key. The plugin declares `egress` `fixed`, so `ctx.http` keeps count of what may have changed something: a lost connection, a 5xx or a 303 after a `change` ends as `needs_attention`, never as a failure the model would try again.
- **Risk per call.** `change` is `external-send`, and its `risk_of` makes a call `destructive` or `spend` when its words say so. `tool_pipeline.prepare` takes the stricter of the two for the policy, the card and the record; an edit on the card can raise it, never lower it.
- **Locks.** Switching tools on takes the own APIs' rows `FOR SHARE`, in id order, before it reads who may; changing or removing one takes its row `FOR UPDATE`, then the bots' `bot_tools`.
- **Its description** is looked for at `/openapi.json`, `/swagger.json`, `/v3/api-docs` and `/swagger/v1/swagger.json` when no link is given. A link to an ordinary page is kept as a page: the tools name it, and the bot reads it with `web.read`.
- **Tests:** `tests/own_apis/`: tables of tricks for addresses and keys, descriptions made to hurt, and whole calls against a pretend shop.

### Approval JSON

`GET …/approvals`, `GET …/approvals/{id}`, the `decide` response, and the `approval_requested` / `approval_decided` events all use this shape:

```jsonc
{
  "id": "uuid",
  "runId": "uuid", "threadId": "uuid", "botId": "uuid", "toolExecutionId": "uuid",
  "tool": "demo.send_email",               // plugin id + tool name
  "title": "Send an email",                // the tool's human name
  "summary": "Send an email to sara@acme.dev: Launch",
  "riskClass": "external-send",
  "reason": "level=Ask before acting · risk=external-send · tainted=no → ask",  // the policy's trace
  "tainted": false,                        // the run had read outside text: say so on the card
  "args": {"to": "sara@acme.dev", "subject": "Launch", "body": ""},          // what the bot asked for
  "finalArgs": null,                       // what was approved (edited args after an edit); null unless approved
  "argsSchema": {"type": "object", "properties": {}, "required": ["to", "subject"]},  // JSON Schema, for an edit form
  "preview": [{"label": "To", "value": "sara@acme.dev"}, {"label": "Subject", "value": "Launch"}, {"label": "Body", "value": ""}],
  "status": "pending",                     // pending | approved | edited | denied | expired
  "requestedAt": "2026-11-12T12:00:00Z",
  "expiresAt": "2026-11-15T12:00:00Z",
  "decidedAt": null,
  "decidedBy": null,                       // {"id", "name"} once a person decided
  "note": null,                            // what they said was wrong, when they denied it
  "record": null,                          // while it waits: {"approvedInARow", "approvedByYou", "last"}. Yours to see: never in events
  "promotion": null,                       // once decided: what the bot asks you, the answer, or what was taken back. Never in events
  "desktop": null                          // a local agent's question: {"id", "name", "agent", "agentName"}
}
```

A local agent's own question (`tool` like `local.claude-code.Bash`; its calls to BotDesk's tools are ordinary approvals, though `desktop` is set on them too) has no `argsSchema`, only the desktop's owner may decide it (403 `"Only the member whose computer this runs on can decide it."`), never with `editedArgs` (400 `"What a local agent asks can't be changed: approve or deny it."`), and deciding it doesn't resume the run: the desktop app reads the decision.

`decide` body: `{"decision": "approve"}`, `{"decision": "deny"}`, or `{"decision": "approve", "editedArgs": {…all args…}}` (checked against `argsSchema`; 400 `"Those changes don't fit this action: …"`). An edit also rebuilds `summary` from the edited arguments (the tool's own summary function, as when it asked), so the card describes what runs; `preview` follows `finalArgs` too. In `title`, `summary` and `preview`, a character that doesn't show or reorders the text around it (a zero-width space, a right-to-left override, the invisible "tag" letters; the SDK's `show_hidden`) is written as `[U+202E]`, for every tool, so a card never reads differently from what runs; emoji and scripts keep the joiners they need, `args` stay as they are. Errors: 409 `"This approval was already decided."`, 409 `"This approval expired, so the bot didn't do it."`, 404 `"This approval doesn't exist."`.

### Always allow (ADR 0026)

`ApprovalOut.alwaysAllow` says what approving with "Always allow" would save: `{"commandPrefix": "npm test" | null, "stillAsksWhenTainted": bool}`, or null when no rule may cover the call (a click on a website never has one, ADR 0041). For a command of a local agent (ADR 0056, `runtime/local_rules.py`) `commandPrefix` is a project script, or with `"exact": true` the whole command; `remember` saves just that, for that computer (`approval_rules.desktop_id`), and any other `commandPrefix` is a 400. `decide` with `"remember": {}` (a whole tool) or `"remember": {"commandPrefix": "npm test"}` (a command tool: `computer.run`, `computer.start_app`) saves an approval rule for the bot, the tool and the approval's account, in the same transaction as the decision; it is checked first, and a 400 leaves the approval waiting (`"Actions that need a login can't be always allowed. Approve each one."`, `"This command doesn't start with “npm run”."`, ``"Commands with ; & | < > $ ` ( ) or a line break can't be always allowed."``, `"Always allow goes with Approve."`…). `tool_pipeline.prepare` turns *ask* into *auto* when a rule covers the call (`runtime/approval_rules.py`): command words split as the shell does, whole words only, never a command with a shell control character; never `credential`, `destructive` or `spend`; a tainted call that counts as `external-send` still asks (so `open` tools like `computer.run` and MCP tools only until the run reads outside content). The trace ends `→ auto · rule=<id>`. Rules ride on the run's toolset (`Toolset.approval_rules`, one more query per step).

The bot's final reply starts with its cards, in the order the calls were made, then the text part, so a reloaded chat shows what showed live. Per call: its `{"type": "approval", "approvalId"}` card if it asked, then `{"type": "tool-call", "toolExecutionId", "tool", "status", "error"?}` (the same fields as `tool_finished`; `status` is `succeeded`, `failed` or `denied`, `error` only when it didn't succeed). Its `args` keep only what the call was about (`query`, `url` without its query string, `path`, `title`, `name`, 120 characters each: `telling_args`), so the chat can say "Searched the web for “…”"; a `computer.*` or `local.*` call keeps all of them, with its `result`. A call a person denied (or that expired) has only its card, which already says so. They are built from `tool_executions` (one query) when the reply is saved. There is no org-wide approvals stream yet: the inbox polls the list, chats get the events.

### Earned trust (ADR 0041)

A bot asks to do one **kind of action** by itself once people approved enough of them in a row without a change; a person's yes saves an ordinary approval rule. The approvals are the record: `trust_service.histories` reads them and works everything out each time. `promotions` holds only what they don't say (the question, its answer, why something was taken back), one row per chapter.

- **Kind:** exactly what one approval rule can say (`approval_rules.Kind`): the tool, the account, and for commands their first words. So nothing can be earned that a rule couldn't allow, and approvals through one person's account never count for another's.
- **What can be earned** (`trust.earnable`): only tools that say so (`ToolSpec.earnable`, off by default, `write-external` only): Gmail's `add_labels` and `create_draft`, and `computer.run` for the project's own test, check and build scripts (`trust.SAFE_COMMANDS`). An earned rule also works after the run read outside text, so nothing that can hide, lose or send something is earnable, and an earned command rule (`RuleRow.earned`) covers only commands whose options are all harmless (`approval_rules.plain`). `tests/tools/test_trust.py` lists every shipped one, so a new one is a decision. The rest never shows a count or a question; its row says why (`"not-earned"`, `"outside"`), and people can still tick Always allow. Clicks on websites can't have a rule at all (`approval_rules.NO_RULES`): they're in `limits` as `"websites"`.
- **What counts** (`runtime/trust.py`, pure): an unchanged approval that a rule could have covered, checked with `approval_rules.may_allow` on that approval's own risk and taint. A command after outside text never counts. An edit or a denial starts the streak over, tainted or not, and also when a local agent asked through BotDesk's tools; its own steps (`local.*`) and expired approvals say nothing.
- **The question** (`trust_service.decided`, in the decision's transaction): right after the approval that reached the goal, at most one open per bot (a partial unique index). Only people who could have ticked Always allow there see it or may answer. After two weeks without an answer it makes room for the next one.
- **Losing it:** a denial or an edit removes every rule that covers the call, hand-ticked ones too, unless the same decision ticked Always allow. Anything else that finds a call wrong calls `trust_service.lost_trust(db, bot_id, tool_execution_id=…, reason="found-wrong" | "undone", detail=…)` in its own transaction, then announces the chat: it does the same and the bot says so in one line. `detail` shows on the bot's page only, since it may quote outside text and the bot reads its chat. Removing a rule by hand also starts the streak over.
- **At the same moment:** an answer is one conditional UPDATE. A yes locks the question's row and looks for a denial or edit since it was asked; a denial locks the bot's questions about that tool before it reads its rules. Whichever is first, nothing is allowed after a denial (`tests/tools/test_promotions_postgres.py`).

### Try it without an API key

The stand-in model (`STAND_IN_MODEL=true`, and no key for the bot's provider) calls a tool when your message contains `/tool <name> key=value …` (quote values with spaces, or pass one JSON object). With a real key the model gets the same tools through `bind_tools` and decides for itself.

| Message to a bot at *Ask before acting* (the default) | What happens |
|---|---|
| `/tool demo.current_time` | `read`: runs at once |
| `/tool demo.create_note title="Q3 plan" body="Ship it"` | `write-internal`: runs at once |
| `/tool demo.draft_email to=sara@acme.dev subject=Hi` | `write-external`: approval card |
| `/tool demo.send_email to=sara@acme.dev subject=Launch body="See you Thursday"` | `external-send`: approval card; approve, edit or deny |
| `/tool demo.read_inbox` | a `read` that returns outside text (with a prompt injection in it): taints the run |

Set the bot to *Autonomous* and `send_email` runs without asking; to *Read only* and it is refused. Demo notes and "sent" emails live in memory only; their results are in `tool_executions`.

## Files

Bots keep files ([ADR 0017](../adr/0017-bot-browsers-and-file-storage.md)). Each bot has a folder named after its @handle, and the organization has a shared one: `botdesk/inbox-manager/reports/march.csv`, `botdesk/_shared/brand.md`.

- **Storage.** No choice made = **Local**: `FILES_DIR/<organization id>/botdesk/…` on the API's server (`LOCAL_FILES_QUOTA_MB` per organization). With `LOCAL_FILES=false` (no lasting disk) the default is **Built in** ([ADR 0039](../adr/0039-built-in-file-storage.md)): bytes in the `file_blobs` table (`src/storage/database.py`), saved and removed in the same transaction as their `files` row, `DATABASE_FILE_MAX_MB` (4) a file, `DATABASE_FILES_QUOTA_MB` (100) an organization, `DATABASE_FILES_TOTAL_MB` (300) for the server and `DATABASE_WRITES_MB_PER_HOUR` (200) written by an organization, replacements included; writers take turns through a Postgres advisory lock. Files saved there still open after the organization chooses other storage. Or the organization's own **S3-compatible** bucket (AWS S3, Cloudflare R2, Backblaze B2, Tigris, MinIO…): `src/storage/s3.py` signs path-style requests with AWS Signature Version 4 and sends them through the same guarded HTTP client as model servers (the checked address pinned for each connection, redirects never followed), and reads nothing from the server's `AWS_*` variables. The keys are sealed by the vault and people see the access key's last 4 characters. An endpoint must be https and public unless `ALLOW_PRIVATE_STORAGE_URLS`. Or **Cloudinary** (`src/storage/cloudinary.py`): every file uploaded as `type=private` and read back through the signed `download` call, so no file can be opened from a guessed address; images and videos are Cloudinary images and videos, everything else a raw file (10 MB each on its free plan). Checked against Cloudinary's documented signatures and a fake, not yet against a real account.
- **The list of record** is the `files` table (`services/file_service.py`): path, size, type, sha256, where it is (`storage_key`, and which storage). Saving a path again replaces the file in place. A new file is listed before its bytes are written, in one transaction, so of two at one path the second is refused before it writes over the first. A file saved before the organization switched storage stays listed with `available: false` (built-in ones stay openable). A new file never takes a key another file holds: when a bot's handle once belonged to another bot, its folder becomes `<handle>-<first 8 of its id>`. Removing a bot deletes its files from storage too.
- **What bots replaced** (`services/file_history.py`, table `file_versions`, migration `e3b7a90d5c24`): before a bot's `files.save`, `files.edit` or `files.delete` changes a file, its bytes are put aside under `botdesk/_replaced/<version>/<name>` in the same storage (built in: the same row under another key, nothing copied), so a person can [undo](#undo-adr-0051) it (`services/file_undo.py`). `UNDO_FILES=false` switches this off: nothing is kept and files offer no Undo. At most 30 per file and 30 days (`drop_old_file_versions`, daily). They count as the organization's storage (`usedBytes`), but whether a file fits is decided without them, and then old ones go: first the organization's, then anyone's on a full server. What no action goes by any more (`spare`: what an undo itself replaced, and what it put back) pushes no other version out, and goes before the oldest. When they can't be kept (storage that doesn't answer, a table over three quarters of its ceiling) the save goes ahead, and its undo says so. They go with the bot or the organization, but stay when a person deletes the file: Undo then brings back what the bot had replaced. Outside the built-in storage no transaction takes bytes back. So there a copy is listed as `spare` and committed before the file is written over (`file_undo._list_first`), and the bytes of versions that go are deleted after the commit (`file_history.commit`: whoever calls `file_service.save` commits with it). A call that fails or is cut off settles its copy (`file_history.settle`): it goes, unless the file itself may have been written over (its answer was lost); then it stays listed for the next try to find. Bytes are kept as a file's, and put back, only when their SHA-256 is the one in the list. When something else is there (changed by hand, or an upload whose answer got lost), a bot's save goes ahead and offers no undo, and an undo stops: "There's something in this file that BotDesk didn't save there, so it stays. Open it in your storage to check." A call's ids come from its idempotency key, so one that runs again after a worker stopped notes the same `before` as its first try. An undo keeps what it replaces the same way, and stops when it can't. It goes by what it saw when it decided: a file somebody saved since then stays. Files a browser or a computer saved over keep no history.
- **Rules for people and bots alike:** paths like `reports/march.csv` (no leading `/`, no `..`, none of `< > : " | ? * \`, at most 6 levels), `FILE_MAX_MB` each.
- **Bots** use the core **Files** plugin (on for every bot; its Tools tab can switch it off): `files.list` and `files.read` (`read`; text files, PDFs and Word, Excel and PowerPoint files come as text, 20,000 characters at a time (PDFs through pypdf, at most 200 pages, 20 s; Office files through `src/office/reading.py`, which unpacks no more than its limits); a picture is shown to the model, see below; and reading taints the run), `files.search`, `files.edit`, `files.save` (`write-internal`, text), `files.delete` (`destructive`). The last three note in their result what they left (`sha256`) and what was there (`before`: a kept version's id, `nothing`, `the same` or `lost`): all an undo goes by.
  - **`files.search`** (`read`, outside text): words, or a pattern, line by line through the folder's text files (`services/text_files.py`). At most 300 files, 2 MB each and 10 MB together, newest first, and 40 lines in the answer; it says what it left out. A pattern gets 3 seconds for all files (the `regex` package, already here through trafilatura, can stop one that never finishes) and little memory: a line over 10,000 characters is searched in pieces of that size that overlap by 1,000, so a longer match can be missed there, and patterns that call themselves (`(?R)`, `(?1)`) or have over 20 groups are refused.
  - **`files.edit`** (`write-internal`): replaces `before`, which must fit in the file in exactly one place (overlapping ones count), by `after`, with the file's own line breaks, in a thread. It asks at no level, like `files.save`; its arguments are flat, so a card would show Before and After under each other. Not there, there twice, or not UTF-8 text: nothing is changed, and the bot reads where to look. The file is saved only if it's still the one that was read (its SHA-256, under a row lock on Postgres), so what someone saved meanwhile is never lost. What a bot saves counts as text whatever its name (`Dockerfile`), so it can be read, changed and found again.

- **Pictures** ([ADR 0018](../adr/0018-bots-see-images.md)): a model that sees gets the 3 newest pictures (at most 2 from tools): those attached to the chat's latest 10 messages, and those `files.read`, `browser.screenshot` and `computer.screenshot` gave. `runtime/graph/pictures.py` puts them in just before each model call; `services/picture_service.py` reads them from storage and makes them small (1568 px, JPEG). A run saves only the file's id (`picture` in the tool's result). A model that can't see (`can_see`), or that refuses pictures, gets a line saying so. Seeing one taints the run.

| Method & path | What it does |
|---|---|
| `GET /api/v1/orgs/{id}/storage` | `{provider: "local" \| "database" \| "s3" \| "cloudinary", s3: {endpoint, region, bucket, prefix, accessKeyHint} \| null, cloudinary, builtIn: {usedBytes, quotaBytes, fileMaxBytes} \| null, localAvailable, checkedAt}` |
| `PUT /api/v1/orgs/{id}/storage` | Owners and admins. `{provider: "local"}` or `{provider: "database"}` (BotDesk's own storage, whichever the server has), `{provider: "s3", s3: {endpoint?, region, bucket, prefix?, accessKeyId, secretAccessKey?}}` or `{provider: "cloudinary", cloudinary: {cloudName, apiKey, apiSecret?}}` (leave the secret out to keep the saved one). Checked with a live write, read and delete; then `botdesk/README.txt`, a folder per bot and `_shared` are created. 400 with the reason when it doesn't work |
| `GET /api/v1/orgs/{id}/files?botId=` | A bot's files, or the shared ones without `botId` |
| `POST /api/v1/orgs/{id}/files` | Multipart `file`, optional `botId` and `path` (default: the file's name). Saving a path again replaces the file, unless `keepBoth=true` (chat attachments): then it gets a free name next to it, `q3 (2).pdf`, so a sent attachment never changes. Any member. 201 |
| `GET /api/v1/orgs/{id}/files/{fileId}/content` | The bytes. Images, video, audio and plain text are shown inline; everything else downloads. Always `nosniff` and a `sandbox` CSP |
| `DELETE /api/v1/orgs/{id}/files/{fileId}` | Removes it from the list and from storage. 204 |

### Browser

Bots open web pages with the core **Browser** plugin (ADR 0017; on for every bot). Where the browser runs is the organization's **browser provider** (Settings → Computers): **Local**, Chromium on the API's server through Playwright (`src/browser/`), one per bot, with a profile folder per bot (`BROWSER_PROFILES_DIR/<org>/<bot>/`) so sign-ins last; or a cloud provider with the organization's key, **Steel**, **Browserbase** or **Kernel** (`src/browser/cloud.py`), reached over CDP with the same code, each bot with its own profile there (`browser_profiles`: a Steel profile, a Browserbase context, a Kernel profile). A cloud browser is released when it closes, so it stops using the organization's browser time. It starts on first use on a thread of its own (Playwright needs a proactor loop on Windows; the API keeps its selector loop for psycopg), closes after `BROWSER_IDLE_MINUTES`, and at most `BROWSER_MAX_SESSIONS` are open at once.

- **What the bot sees:** the address, title, visible text (6,000 characters at a time) and a numbered list of what it can use: `[1] link "Pricing" → https://…`, `[2] search box "Search"`, `[4] button "Buy now"`.
- **Tools and risk:** `open`, `read`, `follow` (links only), `search` (search boxes only) and `back` are `read`; `click`, `type` and `choose` are `write-external`, so at *Ask before acting* a person approves each, and the card's words must hold the element's whole label (an element with no label is refused). `search` only counts when Enter sends the form with GET, its default button's `formmethod` included. Typing into a password field is refused: a person signs in instead. `screenshot` saves a PNG to the bot's files, and `download` saves the file a link points to (`write-internal`: a GET with the browser's sign-ins, made by the BotDesk server itself, so every address on the way is checked against this server's address rules even for a cloud browser; `FILE_MAX_MB` at most; a safe name from the site's Content-Disposition). Pages are outside text, so reading one taints the run.
- **Addresses:** only http(s); every request a page makes (and its WebSockets) is checked against the same public-address rule as model servers, unless `ALLOW_PRIVATE_BROWSER_URLS`. Service workers are blocked so nothing skips the check.
- **Take over** (signing in, 2FA, CAPTCHAs): any member can watch a bot's browser and use it. The live view polls a JPEG of the screen; clicks (in page pixels, 1280×800), typing, a fixed list of keys, scrolling and opening an address go to `POST …/browser/input`. What a person types goes to the page and is never stored or logged; the sign-in stays in the bot's profile. "Forget sign-ins" deletes the profile. It works where the browser runs, so with `WORKER_MODE=separate` it says it isn't available.
- **Installing the browser:** `LOCAL_BROWSER_CHANNEL=chrome` (or `msedge`) uses the browser already installed; empty uses Playwright's Chromium (`uv run playwright install chromium` in `apps/api`, about 150 MB). The Docker image has no browser yet, so there the tools say it isn't installed.

| Method & path | What it does |
|---|---|
| `GET /api/v1/orgs/{id}/browser-provider` | `{provider: "local" \| "steel" \| "browserbase" \| "kernel", keyHint, projectId, localAvailable, checkedAt}` |
| `PUT /api/v1/orgs/{id}/browser-provider` | Owners and admins. `{provider: "local"}` or `{provider, apiKey?, projectId?}` (Browserbase's project, optional). A cloud provider is checked by starting and stopping a browser there; leave `apiKey` out to keep the saved one. 400 with the reason |
| `GET /api/v1/orgs/{id}/bots/{botId}/browser` | `{available, open, url, title, width, height}` |
| `GET /api/v1/orgs/{id}/bots/{botId}/browser/screen` | The screen now, `image/jpeg` (400 when the browser isn't open) |
| `POST /api/v1/orgs/{id}/bots/{botId}/browser/input` | One of `{kind: "click", x, y}`, `{kind: "type", text}`, `{kind: "key", key}` (Enter, Tab, Shift+Tab, Backspace, Delete, Escape, Space, arrows, Home, End, PageUp, PageDown), `{kind: "scroll", dy}`, `{kind: "open", url}` (starts the browser). Returns the state. 400 with the reason (a private address, not installed) |
| `DELETE /api/v1/orgs/{id}/bots/{botId}/browser` | Close it and forget every sign-in (its Local profile folder, and its profiles at cloud providers). 204 |

### Cloud computers

A bot can have its own cloud computer instead of a browser ([ADR 0020](../adr/0020-cloud-computers-for-bots.md)): a Linux machine at [Orgo](https://www.orgo.ai) with a shell, a screen and its own browser, paid with the organization's own Orgo key. `src/computers/` holds the provider interface (`base.py`, `ComputerProvider`) and Orgo's client (`orgo.py`: `Authorization: Bearer <key>`, timeouts, no redirects); `services/computer_service.py` the provider and each computer's life; `services/computer_tools.py` the tools.

- **The organization's key** is a `computer_providers` row of kind `computer` (ADR 0017's table): the key sealed by the vault (people see its last 4), and in `config` the Orgo workspace the bots' computers go in ("BotDesk", found or made when the key is saved) and `status` (`ok`, or `key_refused` once Orgo answers 401). Saving it is checked with no transaction open; another Orgo account's key first stops the bots' computers at the old one with the old key (409, and the old key stays, when one can't be). Removing it stops the bots' computers first and finishes deleting removed bots'; while any is still on at Orgo the key stays (409), so none keeps running where BotDesk can't reach it.
- **Browser or cloud:** `bots.computer` is `browser` (default) or `cloud`. Whoever may edit the bot changes it; `cloud` needs the organization's key. A cloud bot keeps Files, loses the Browser tools and gets the Computer tools (`runtime/toolset.py`); switching back stops its computer (deleting it is separate).
- **One computer per bot** (`bot_computers`: provider, `remote_id`, name, status `creating | starting | running | stopping | stopped | error | deleting`, cpu, ram, region, `started_at`, `last_used_at`, error, attempt). Made on first use (a tool call, or Start): Linux, 2 vCPU, 8 GB, named `botdesk-<handle>`. Whoever inserts the row makes it (the unique `bot_id` decides), with `Idempotency-Key: botdesk-<row id>-<attempt>` so a retry never makes two; others wait for it; a creator quiet for 5 minutes is taken over with the same key. No transaction is open while Orgo is called. A stopped one is started on demand and waited for (up to 5 minutes). A computer Orgo no longer has is forgotten (only after a 404 for the computer itself, confirmed with `GET /computers/{id}`; a 404 for an app or a link is just "not found"): the next use makes a new one and tells the bot its old files are gone. When its bot is removed the row stays as a tombstone (`deleting`, no bot) and the computer is deleted at Orgo after the commit; until Orgo confirms, the idle job tries again every minute, and its running time is recorded at the confirmed deletion.
- **Idle stop:** the `stop_idle_computers` job (every minute) stops running computers nobody used for `COMPUTER_IDLE_MINUTES` (at least 10; a tool call's start and end, a take-over or someone watching resets it). Every stop claims its computers in one atomic `UPDATE … SET status = 'stopping' WHERE status = 'running' AND last_used_at < cutoff RETURNING …`, so a stop never races a tool call or another stop. Every stop (idle, Stop, switching back, removing the key, deleting the computer or its bot) records the running time as usage: `kind: "computer"`, no run, model `orgo:linux-2cpu-8gb`, cost = hours × `ORGO_PRICE_PER_HOUR`, so budgets and the usage page count it.
- **Watch and take over:** any member who can see the bot watches its screen (`/screen`, Orgo's screenshot as a JPEG); whoever may edit it (any member) starts, stops, deletes and takes over. Clicks and typing go to Orgo's click and type, keys (a fixed list, sent as X11 names: Enter is `Return`) and scrolling to Orgo's key and scroll. The computer's root (VNC) password and raw address are never read into a response: `ComputerOut` is built field by field, and no Orgo key reaches a browser.
- **Orgo's refusals** in words people can act on: 401 "Orgo refused the organization's key…", 402 "Orgo says the account is out of credit…", 503 while making or starting "Orgo has no room for a computer right now…", 409 "busy, try again", 429 "too many requests". Orgo's error code (a fixed name like `workspace_read_only`) is added, never its free text, and a failed tool never carries the computer's output (only its exit code): a failure reaches the model as BotDesk's own words. The key is never in an error, a log line or a response.

**Tools** (core plugin `computer`; every one's output is outside text, so a run that used one is tainted; every one starts the computer if it's stopped; the pipeline gives them 11 minutes instead of `TOOL_TIMEOUT_SECONDS`; a computer tool's saved chat card keeps its arguments and result, so the command and its output show after a reload):

| Tool | Risk | What it does |
|---|---|---|
| `computer.inspect` | read | A read-only command, never asks. `src/computers/commands.py` allows listed programs (ls, cat, grep, rg, find, git status/diff/log/show/branch/ls-files/rev-parse/blame/remote, `--version`…) joined by pipes or chained with `&&`, `\|\|` and `;`, every part checked on its own, `cd` with one folder ([ADR 0028](../adr/0028-chained-read-only-commands.md)); refuses `&` (background), redirection, `$`, backticks, subshells, unquoted braces, a pattern at the start of a word, and flags that write or run (`find -exec`, `sort -o`, `rg --pre`/`--hostname-bin`/`-z`, `git -c`, `--output`, `npm version`, GNU abbreviations too), saying why and pointing at `computer.run`. Every `git` runs as `git -c core.fsmonitor=false -c core.hooksPath=/dev/null -c diff.external= -c log.showSignature=false …`, with `--no-ext-diff --no-textconv` added to diff, show and log (`--no-textconv` to blame), so a repository's config can't make a read run a program |
| `computer.run` | write-external, open egress, not idempotent | Any command (≤ 8,000 characters) in `cwd`, `timeout` 1–300 s (default 120). Returns `{exitCode, output, seconds, cwd}`, the output's first and last 8 KB with "… N bytes cut …" between. The approval card shows the whole command, editable. An answer lost after it was sent stops the run for a person |
| `computer.start_app` / `app_logs` / `stop_app` | write-external (open egress) / read / write-internal | An Orgo service (restarts on failure; the same name replaces it), its last log lines, removing it |
| `computer.preview` | external-send | A link for a port (Orgo's public URL; private to the Orgo workspace unless its plan opens it wider). Made once per port |
| `computer.open` | read, open egress | Opens an address in the computer's browser (`DISPLAY=:0 xdg-open`, else firefox) for people watching; not read back |
| `computer.screenshot` | read | Saves the screen to the bot's Files as `screenshots/computer-<UTC time>.png` |
| `computer.upload` | write-external | Files → the computer's home folder only, never a hidden file or folder (`.git/config`, `.bashrc`: settings that run programs), up to 10 MB, base64 in chunks through the shell; the card shows where |
| `computer.download` | write-internal | Computer → Files, up to 10 MB |

| Method & path | What it does |
|---|---|
| `GET /api/v1/orgs/{id}/computer-provider` | `{provider: "orgo" \| null, keyHint, checkedAt, status: "ok" \| "key_refused" \| null}`. Any member |
| `PUT /api/v1/orgs/{id}/computer-provider` | Owners and admins. `{provider: "orgo", apiKey?}` (leave the key out to check the saved one again). Checked live with `GET /api/me`, then the "BotDesk" workspace is found or made. 400 "That key didn't work: …" |
| `DELETE /api/v1/orgs/{id}/computer-provider` | Owners and admins. Stops the bots' computers, then forgets the key. 204; 409 (the key stays) while any is still on at Orgo |
| `GET /api/v1/orgs/{id}/bots/{botId}/computer` | `{status: "none" \| "creating" \| "starting" \| "running" \| "stopping" \| "stopped" \| "error", name, remoteId, cpu, ram, region, startedAt, lastUsedAt, idleStopsAt, error, orgoUrl, apps: [{name, port, status}], previews: [{url, port, access}]}` (apps and links asked of Orgo while it runs) |
| `POST /api/v1/orgs/{id}/bots/{botId}/computer/start` | Make it (first time) or start it, in the background: answers at once (`creating` or `starting`), then poll |
| `POST /api/v1/orgs/{id}/bots/{botId}/computer/stop` | Stop it (its disk stays); records its time. Returns the state |
| `DELETE /api/v1/orgs/{id}/bots/{botId}/computer` | Delete it at Orgo with everything on it. 204 |
| `GET /api/v1/orgs/{id}/bots/{botId}/computer/screen` | The screen now, `image/jpeg`, `Cache-Control: private, no-store`; 409 when it isn't running |
| `POST /api/v1/orgs/{id}/bots/{botId}/computer/input` | `{kind: "click" \| "double_click" \| "right_click", x, y}`, `{kind: "type", text}`, `{kind: "key", key}` (Enter, Tab, Escape, BackSpace, Delete, Up, Down, Left, Right, Home, End, Page_Up, Page_Down, ctrl+c, ctrl+v, ctrl+a, ctrl+l) or `{kind: "scroll", direction: "up" \| "down", x?, y?}`. 204; 409 when it isn't running |

Settings: `COMPUTER_IDLE_MINUTES` (20, at least 10), `ORGO_PRICE_PER_HOUR` (0.055), `ORGO_BASE_URL` (a fake Orgo; honoured only when `ENVIRONMENT` is development or test). Tests use a fake Orgo (`tests/orgo_fake.py`) through the `outbound` transport. Trying it with a real key: [docs/testing/computers.md](../testing/computers.md).

## Memory

Bots remember with mem0 on pgvector, in the same Postgres database ([agents-and-plugins.md §9](../architecture/agents-and-plugins.md#9-memory)). mem0 uses a model to pick what's worth keeping and to embed it, with the organization's **memory key** (Settings → Memory: an OpenAI or Google Gemini key used only for memory, never for replies; `GET/PUT/DELETE /orgs/{id}/memory-key`, owners and admins set it, checked live, sealed by the vault). Without one, the server's own key is used when `MEMORY_ENABLED=true` and `OPENAI_API_KEY` is set; otherwise `NoMemory` remembers nothing and says why (the status endpoint answers per organization). `services/memory_router.py` (`OrgMemory`) sends each call to its organization's memory; every provider has its own pgvector collection (`bot_memories`, `bot_memories_gemini`), all sharing one connection pool, so memories saved with one provider's key are found with that provider only.

- **Recall and remember:** before the model call the run recalls the top 5 memories for the message; after the reply it saves new ones in the background. A tainted run saves only from the person's own message, never from its reply or what a tool returned ([ADR 0045](../adr/0045-learning-after-outside-text.md); a routine's or event's run then saves nothing; `test_learning.py`). A bot saves nothing when its `memoryEnabled` is off (Edit bot; on by default, read fresh at each step).
- **Scope:** every memory is saved under mem0's three entity keys: `user_id = org:<org id>`, `agent_id = <bot id>` and `run_id` = `shared` (learned in a group chat) or the member's id (learned in their DM). `runtime/memory.py` (`MemoryService`) is the only code that calls mem0, and it always sets all three itself, on every call: `add`, `search`, the list, and `delete_all` (org + bot only: every scope).
- **Why `run_id` and not metadata:** when mem0 extracts new memories it shows its model the scope's last 10 messages and its 10 closest existing memories, and it finds both by these entity keys only (`_build_session_scope` and the `search_filters` in `AsyncMemory._add_to_vector_store`). Metadata is ignored there, so with the member only in metadata, another member's DM messages and memories reached the extraction and could be restated into a shared memory. With `run_id`, a DM's extraction sees only that DM, and a group chat's only group chats (test: `test_a_dm_extraction_never_sees_another_members_dm`, real mem0 with a spy model).
- **Recall in a DM** sees shared memories and that member's: mem0 can't OR across `run_id`s, so it's two searches (`shared`, the member) merged by score, top 5. A search on the memory screen works the same way.
- **Older memories:** ones saved before `run_id` have the scope only in `metadata.member`. Migration `7d2c4e9a1b3f` copies `member` into `run_id` (a no-op when mem0's table doesn't exist yet). A row with neither was never scoped and stays out of every scope (forget everything still deletes it). Raw messages mem0 kept in its local history file under the old scopes are never read again, since every scope now includes `run_id`.
- **Who sees and changes what** (`services/memory_service.py`): you see the bot's shared memories (`scope: "bot"`) and your own DM ones (`scope: "you"`); nobody sees another member's DM memories, owners included. Owners and admins can correct or forget any memory of the bot; members only their own DM ones (a shared one is 403, someone else's is 404). Forget everything is owners and admins only and also clears every member's DM memories of that bot.
- **Isolation is ours, not the client's:** the bot must belong to the org in the URL (404 otherwise); mem0 is asked with the org, bot and allowed members; a memory fetched by id must carry this org and bot or it's 404; and the list is filtered again after mem0 answers.
- **Off or failing:** with `NoMemory` the list is `[]`, forget everything is a no-op and the status says why. A mem0 error is a 503 `"Memory isn't answering right now. Try again in a moment."`.
- **Correcting** uses mem0's `update(memory_id, text=…)`, which re-embeds the text and keeps the memory's scope. A memory deleted between the check and the change (mem0's `ValueError("… not found")`) is a 404, not a 503.
- **Newest first:** mem0's pgvector `get_all` has no `ORDER BY`, so past `limit` it returns an arbitrary subset. Without `q`, the list reads mem0's `bot_memories` table directly (`newest_in_table`): the same scope keys, `ORDER BY` `updated_at` (else `created_at`) as `timestamptz`, `LIMIT`. One query; it scans the bot's rows, like mem0's own list does (mem0 makes no payload index).

```jsonc
// GET /orgs/{id}/bots/{botId}/memories?q=fridays&limit=50   (no q: everything, newest first)
[{ "id": "9f1c…", "text": "The team ships on Fridays", "createdAt": "…", "updatedAt": "…", "scope": "bot" }]
// GET /orgs/{id}/memory/status
{ "enabled": false, "reason": "Memory is off on this server. Set MEMORY_ENABLED=true and add OPENAI_API_KEY to turn it on." }
```

**Not yet:** memory doesn't use the org's OpenAI key from Models & keys. mem0 builds one client (LLM, embedder and a pgvector connection pool) at startup, so a per-org key would mean one cached `AsyncMemory` per org key, with its own pool, rebuilt when the key changes; that's left for later. Also not yet: `memory_audit`, tainted memories, removing a bot's memories when the bot is removed, and paging past `limit` (the list shows the newest `limit`, at most 200).

## Usage and budgets

Settings → Usage & budgets, and each bot's "Budget this month" ([agents-and-plugins.md §4.2](../architecture/agents-and-plugins.md)).

**Recording.** After every model call, `call_model` adds one `usage_records` row in its own short transaction: org, bot, run, provider id (`anthropic`, `openrouter`, `custom-<id>`…), model id (`provider:model`), input and output tokens, how many of the input tokens were read from or written to the provider's prompt cache (`cache_read_tokens`, `cache_write_tokens`; `chat_model.cache_tokens`), and `cost_usd`. Tokens come from the LangChain answer's `usage_metadata`, which streaming fills in too: Anthropic always reports it, and the OpenAI-compatible adapters ask for it with `stream_usage` (`stream_options.include_usage`) for the built-in providers. Custom servers aren't asked (some refuse the field), so they record tokens only if they send them anyway. A finished call that reports no tokens records nothing, and the stand-in never records. The row is written in a `finally`, so a call that **fails or is stopped partway** records too: what the provider reported so far, with the output counted as at least the streamed characters ÷ 4; with nothing reported, an estimate (prompt characters ÷ 4 in, streamed characters ÷ 4 out) if anything streamed. Rows with guessed tokens have `estimated = true` (stored only; the report doesn't show it yet). The insert runs as its own task through `RunManager.unstoppable`: Stop or a timeout cancelling the run can't cancel it, and shutdown (`close`) waits for it. A failed insert is logged and the reply goes on. `bot_id` and `run_id` become null when those are deleted, so the organization's spend stays right. Indexes: `(org_id, created_at)` and `(bot_id, created_at)`.

**Cost** = `input_tokens × input price + output_tokens × output price`, prices in US dollars per million tokens (`services/pricing.py`), except that cached input tokens are priced at the cache's own rates where the table has them: a cache read and a cache write (`cost_usd(..., cache_read_tokens=, cache_write_tokens=)`; a model without cache prices pays the input price for them).

**Prompt caching** ([ADR 0050](../adr/0050-a-run-only-adds-to-its-prompt.md), `model_providers/prompt_cache.py`). The prompt builder marks the ends of the parts that will be sent again (`cache_point`), and each provider's chat model turns the marks into what its API takes:

| Provider | What BotDesk sends | A cached token costs |
|---|---|---|
| Anthropic | `cache_control` (5 minutes) on the instructions, on the settled chat, and for the whole request (its end moves along) | 0.1× the input price or the model's own read price; writing 1.25× |
| OpenAI | `prompt_cache_key`, one for each bot; the rest is automatic from 1,024 tokens | the model's own read price; writing 1.25× from GPT-5.6 on |
| OpenRouter | for `anthropic/*` the same marks as Anthropic; other models do it by themselves | `input_cache_read` and `input_cache_write` in its model list |
| Gemini, Groq (gpt-oss) | nothing: automatic | the table's read price, when the answer says how many tokens were read |

A prompt without marks (a summary, a check of an answer, a key's test) is sent once, so nothing is asked for. By calculation (`test_prompt_caching.py`: 6,000 tokens of tools and instructions, 2,000 of chat, 1,200 more and 300 written at each step), a run of ten steps on Claude Sonnet 5.6 costs $0.089 instead of $0.298 (70% less), and $0.074 (75%) when the bot was used minutes before; GPT-6 Sol 66% and 71%. Not measured with a real key yet: Usage shows the real numbers.

| Provider | Price from |
|---|---|
| OpenRouter | its model list (`ModelCatalog`, the same cache Models & keys uses). If the API hasn't listed it yet, `ModelResolver` fetches it once per org (an `asyncio.Lock`, so runs starting together share one fetch); after a failure the price is unknown for 60 s without trying again. Saving a bot with an OpenRouter model fetches the list after the response (`RunManager.warm_price`), so its first run doesn't wait |
| Anthropic, OpenAI, Gemini, Groq | `PRICE_TABLE` in `services/pricing.py`, dated by `PRICES_CHECKED`. Standard rates plus prompt-cache read and write prices (Claude's from `_claude`, 0.1× and 1.25× the input price unless a model has its own read price); no batch discounts. Exact model ids only, after dropping a date suffix (`-20250929`, `-2024-08-06`, `-latest`), so `gpt-4o` never prices `gpt-4o-mini`. **Effective-dated:** an entry is a price, or `(effective_from, price)` steps; the call uses the step in effect at its time (UTC dates), and a `None` step means the model stops being priced. So an announced change goes in ahead of time (2026-12-01: Gemini 4 Carbon and Argon double, gemini-2.5-pro and 2.5-flash lose their price as Google routes them to other models; 2027-01-01: gemini-3.8-flash doubles) and nobody edits anything on the day. Edit the table when prices change. `ModelResolver.price` asks for the price in effect *now* (its `now` clock, which tests set), and a run asks right before each model call, so a run that started on 30 November pays December's price from its first call after midnight UTC; the call's cost is worked out with the price it started with. `test_pricing_dates.py` checks every step list starts at `date.min` and runs oldest first |
| Custom servers | no price |

A model with no price records its tokens and `cost_usd = null`. The web shows those tokens as "without a known price" instead of guessing, and budgets can't stop them.

**Budgets.** Before each model call, `call_model` checks the bot's `monthlyBudgetUsd` and the organization's `monthlyBudgetUsd`. A month is the calendar month in UTC. The run stops when this month's spend is already at the budget, or when spend plus a small estimate of this call (prompt characters ÷ 4 as input tokens, plus 500 output tokens, at the model's price) would pass it. A bot budget of 0 and an org budget of null mean no limit; with neither set, nothing is summed. The spend is one SUM over the `(org_id, created_at)` index for both the bot and the org. A stopped run fails with a message such as `"Inbox Manager reached its $40 monthly budget. Raise it in the bot's settings."` (or `"<Org> reached its $200 monthly budget for all its bots. An owner or admin can raise it in Settings → Usage & budgets."`), and its `run_failed` event carries `code: "budget"`.

**Each call is capped.** When the bot or org has a budget and the model has a price, `call_model` passes `max_tokens` = what's left of the tighter budget, minus the prompt's estimated cost, ÷ the output price per token (`chat_model.output_cap`). It is at least 256, and not passed when the model is already held lower (ChatAnthropic's own `max_tokens`). A model whose own limit BotDesk doesn't know (all but Claude with an Anthropic key) isn't told more than 16,000, which it could refuse: then its own limit applies. Claude has to be told a number with every call: its `max_tokens` from Anthropic's model list when somebody fetched it, else 64,000 (`anthropic.py`; LangChain says 4,096 for a model it doesn't know, and thinking counts). Through OpenRouter no number is sent unless a budget sets one. Both LangChain classes take `max_tokens`: ChatAnthropic sends it as is, ChatOpenAI as `max_completion_tokens`.

**Budgets are a soft limit.** The check reads what was spent before the call, and calls already under way aren't counted until they finish. So a budget can be passed by roughly **(calls running at once for that bot or org) × (one call's cost)**, each call's output bounded by the cap above. Once passed, the next call stops.

**Routes** (any member):

`GET /orgs/{id}/usage?days=14` (1–90):

```json
{
  "days": [{"date": "2026-11-13", "modelsUsd": 1.25, "computersUsd": 0, "inputTokens": 12000, "outputTokens": 3000, "unpricedTokens": 0}],
  "monthStart": "2026-11-01",
  "monthToDateUsd": 33.5,
  "orgBudgetUsd": 200,
  "unpricedTokens": 4200,
  "bots": [{"botId": "…", "name": "Scout", "spentUsd": 33.5, "budgetUsd": 40, "inputTokens": 900000, "outputTokens": 120000, "unpricedTokens": 0}],
  "pricesChecked": "2026-11-13"
}
```

`days` are UTC days, oldest first, today included, quiet days as zeros. `computersUsd` stays 0 until bots have computers. `budgetUsd` / `orgBudgetUsd` null = no limit. `monthToDateUsd` includes bots removed this month. `GET /orgs/{id}/bots/{botId}/usage?days=14` is one bot's entry plus its `days` and `monthStart`. The organization's budget is set with `PATCH /orgs/{id}` `{monthlyBudgetUsd}` (owners and admins; null or 0 removes it, leaving it out keeps it).

## Email

Emails go through [Brevo](https://www.brevo.com)'s transactional API (`POST https://api.brevo.com/v3/smtp/email`), from `services/email_service.py`:

- **One interface:** `EmailSender.send(EmailMessage)`. `BrevoEmailSender` when `BREVO_API_KEY` and `EMAIL_FROM_ADDRESS` are set; otherwise `ConsoleEmailSender`, which logs the subject, the recipient and (outside production) the link, so you can click it in dev. Tests swap in a fake that records what was sent (`outbox` fixture).
- **In the background:** controllers hand the email to FastAPI's `BackgroundTasks`, so a request never waits on Brevo. A failure is logged (`Couldn't send email …`), never shown to the user. One shared `httpx.AsyncClient` (10 s timeout) lives in the app lifespan.
- **Templates** live in `src/emails/`: one function per email returning `(subject, html, text)`. Plain HTML with inline CSS, the `botdesk` wordmark as text, one button, the link as text, and "If you didn't ask for this, ignore this email". Names are escaped.
- **Sent today:** password reset links and invitations. A successful send logs Brevo's `messageId`.

Set it up: Brevo → **SMTP & API → API Keys** → generate a key; **Senders & Domains** → verify the sender address. Put both in `apps/api/.env`. Mail from a Gmail address can land in spam: verify your own domain (DKIM and DMARC) in Brevo and send from it.

### Password reset

Follows the OWASP Forgot Password cheat sheet:

1. `forgot-password` always answers 202 with the same text. If the account exists it stores a new token in `password_reset_tokens` (only its SHA-256 hash, like sessions), deletes the user's older unused tokens, and emails `{WEB_APP_URL}/reset-password?token=…`. Known and unknown emails run the same queries, and the email is sent after the response, so timing doesn't reveal accounts.
2. `reset-password` claims the token with one guarded `UPDATE` (unused and not expired), so it works once even under races. It checks the same password rules as sign-up, sets a new Argon2 hash and deletes **all** the user's sessions. A bad, used or expired token gets `400 "This reset link has expired or was already used. Ask for a new one."`
3. The web app's `/reset-password` page reads the token, posts the new password, and sends you to sign in.

### Sign-up modes

`SIGNUP_MODE` is checked in `auth_service.sign_up`, before the email is looked at, so a refusal never says whether an account exists:

| Mode | Without an invite | With `inviteToken` |
|---|---|---|
| `open` (default) | New account + its own organization | New account that joins the inviting organization (no organization of its own). A bad, used or expired invite is refused (403), not quietly ignored |
| `invite-only` | 403 "Sign-up is by invitation. Ask your admin for an invite link." | Same as open, if the invite is unused, unexpired and for this email; otherwise 403 ("This invite link isn't valid any more…" / "This invite is for …") |
| `closed` | 403 "New accounts are turned off on this server. Ask your admin if you need one." | The same 403. Existing people still sign in and accept invites (`POST /invitations/accept`) |

The invite flow is the one that already existed: the link is `/invite/<token>`; signed out, it sends you to `/sign-up?next=/invite/<token>`, and the web sends the token with the sign-up. The invite is used up in the same transaction that creates the account (`invitation_service.join`, shared with accepting an invite), and the web then opens the app instead of the used link. For an internet-facing install: sign up the first owner while `open`, then set `invite-only` and restart the API.

### Rate limits

`core/rate_limit.py` is a small sliding-window limiter in the API process's memory; `services/auth_limits.py` holds the limits and raises `TooManyRequests`, which `main.py` turns into **429** with `Retry-After` (seconds) and `{"detail": "Too many attempts. Try again in 1 minute."}`. The web shows that message as is.

| Route | Per client address | Per email (lowercased) |
|---|---|---|
| sign-in | 10 a minute | 5 a minute |
| sign-up | 20 an hour | |
| forgot-password | 20 an hour | 5 an hour |
| reset-password | 20 an hour | |
| create organization (`POST /orgs`) | per person (signed in): 5 an hour | |

- **Nothing leaks:** unknown emails are counted exactly like known ones, and the limit is checked before the database, so a 429 says nothing about accounts. A refused attempt isn't counted, so waiting out `Retry-After` always works; the right password also waits (the point is to stop guessing). The trade-off: someone who knows an email can keep that person from signing in, one minute at a time, while they keep trying; the per-email limits are short for that reason.
- **Bounded memory:** a key keeps at most its limit's timestamps; keys whose window has passed are swept out every 1,000 attempts, and past 50,000 keys the least recently used go first.
- **One process:** counts live in each API process and reset when it restarts. Several API copies would each count on their own: they need a shared store (Postgres or Redis), which comes with the job queue ([ADR 0005](../adr/0005-job-queue-and-scaling.md)).
- **The client address** is the connection's, unless the connection comes from a proxy in `FORWARDED_ALLOW_IPS`; then uvicorn's `ProxyHeadersMiddleware` (added in `main.py`) takes the rightmost address in `X-Forwarded-For` that isn't a trusted proxy. Anyone else's `X-Forwarded-For` is ignored, so a made-up header can't buy a fresh allowance. Behind a reverse proxy that isn't listed, every request looks like it comes from the proxy and shares one allowance: set it (the self-hosting guide shows how for Docker).

## Security choices

- **Passwords:** Argon2id; old hashes are upgraded on sign-in. Unknown emails take as long as wrong passwords.
- **Who can sign up:** `SIGNUP_MODE` (`open`, `invite-only`, `closed`); see [Sign-up modes](#sign-up-modes).
- **Rate limits:** sign-in, sign-up, forgot-password and reset-password, per client address and (sign-in, forgot-password) per email; 429 with `Retry-After`. See [Rate limits](#rate-limits).
- **Reset links:** single use, expire after `PASSWORD_RESET_MINUTES`, only the SHA-256 hash is stored; using one signs out every device.
- **Sessions:** 32 random bytes; only the SHA-256 hash is stored. Cookie is `httpOnly`, `SameSite=Lax`, `Secure` unless `ENVIRONMENT` is explicitly `development` or `test`. Bearer works for apps.
- **Tenancy:** every `/orgs/{id}/…` route goes through `OrgAccess`. Non-members get 404, so they can't learn an org exists.
- **CORS:** only `WEB_ORIGINS`, with credentials. `*` is refused at startup.
- **Cross-site requests (CSRF):** a POST, PUT, PATCH or DELETE whose `Origin` header isn't in `WEB_ORIGINS` or the API's own origin (`API_PUBLIC_URL`, for its docs page) gets 403 "This request came from another site, so it was refused." (`OriginCheck`, `src/api/middleware.py`). Requests without `Origin` (apps, scripts) pass; `SameSite=Lax` stays the second guard.
- **Request size:** bodies over `REQUEST_MAX_MB` get 413 before they're read (`BodySizeLimit`), so an upload is never spooled whole before its own size check.
- **Secrets:** only in `.env` (git-ignored). `.env.example` lists every setting.
- **Model keys:** encrypted at rest with `SECRET_KEY` (32+ characters, rotatable with `SECRET_KEY_OLD`), never returned or logged; custom model servers pass an SSRF guard in every environment (public addresses only, pinned at connect time, no redirects). A member's own key serves only runs they're the requester of. See [Models and keys](#models-and-keys) and [Member keys](#member-keys).
- **Security ceiling:** no run acts above the organization's `maxSecurityLevel`, read again before every tool call. See [The security ceiling](#the-security-ceiling).

## Not yet (in order)

1. Approval follow-ups: per-call risk raising, `run_steps` audit rows, a tool-calls-per-run limit, an org-wide approvals stream. Then the rest of step 3: `plugins/_template`, a generated and CI-checked `manifest.json`, import rules in CI, release-please for the SDK. Full order: [agents-and-plugins.md §14](../architecture/agents-and-plugins.md#14-build-order-each-step-small-tested-and-usable).
2. Memory: the org's OpenAI key for memory, `memory_audit`, tainted memories; trimming old `run_events` and checkpoints.
3. Email verification; rate limits shared between several API copies.
