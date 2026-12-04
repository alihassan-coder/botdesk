# apps/api: rules for agents

Python 3.13 + FastAPI. Read [docs/backend/README.md](../../docs/backend/README.md) first.

- **Layers, one direction:** `api/v1/routes` → `controllers` → `services` → `models`. Routes only declare HTTP. Controllers commit and set cookies. Services hold rules and queries and raise `core.errors` (never `HTTPException`).
- **Every route under `/api/v1`.** A new area = `models/x.py`, `schemas/x.py`, `services/x_service.py`, `controllers/x_controller.py`, `api/v1/routes/x.py`, then include it in `api/v1/router.py`.
- **Tenant data:** routes under `/orgs/{org_id}/…` must take `OrgAccess` and filter by `access.org.id`.
- **Schema changes:** edit the model, then `pnpm db:revision "what changed"` in `apps/api`, review the file, run `pnpm test`. Never edit the database by hand.
- **JSON is camelCase:** response/request models extend `schemas.common.ApiModel`. Error text matches the web app's wording.
- **Tests first for logic** (`mattpocock-skills:tdd`). HTTP tests use the `client` fixture in `tests/conftest.py` (in-memory SQLite, runs never start). Anything touching runs, checkpoints, locks or JSONB uses the `pg` fixture (real Postgres from `TEST_DATABASE_URL`; skipped when unset). Tests run on several workers (pytest-xdist), except those marked `postgres`, which share one database and run one at a time: the mark is automatic for `pg` and `*_postgres.py` files; any other test that reaches Postgres takes `postgres_url()` and needs `@pytest.mark.postgres`. Tests live in folders by area (`tests/account`, `bots`, `chat`, `runs`, `tools`, `apps`, `computers`, `memory`, `skills`, `routines`, `usage`, `files`, `platform`, and `journeys` for end-to-end ones): put a new test in its area. Fakes shared across areas go in `tests/support/`.
- **Before committing:** `pnpm lint && pnpm typecheck && pnpm test` in `apps/api` (ruff, mypy strict, pytest). `pnpm test` runs the SQLite tests on several workers (`-n auto`: at most 3, or 2 when memory is short), then the Postgres ones one at a time; `pnpm test:sqlite <path>` and `pnpm test:postgres` run one pass. Never run the API and web suites at the same time. Details: [Running the tests](../../docs/backend/README.md#running-the-tests).
- **Dependencies:** `uv add <pkg>` (dev: `uv add --dev`). MIT/Apache/BSD only; anything else needs an ADR (psycopg's LGPL is recorded in ADR 0003).
- **Windows:** keep `--loop asyncio:SelectorEventLoop` in the uvicorn scripts; psycopg async needs it.
- **Runs** live in `src/runtime/` and move forward as jobs on the queue (`src/jobs/`, ADR 0013): defer a run's job in the same transaction that saves it (`runs.start(db, runs)`). A run talks to the rest of the app only through the database (events, notifications). New background work = a task on `JOBS` in `src/jobs/tasks.py`.
- **Build slowly:** the owner wants one slice at a time (see "Not yet" in the backend guide).
