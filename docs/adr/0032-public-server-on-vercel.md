# 0032: A free public BotDesk server on Vercel

- Status: accepted (the owner asked for it on 2026-12-08: deploy the backend and the web app on their Vercel, at botdesk-app.vercel.app, with the same settings and database as their local setup, and anyone can sign up)
- Date: 2026-12-08
- Changes: [ADR 0008](0008-free-and-open-source.md) decision 5 ("self-hosting is the way to run BotDesk")
- Based on: [ADR 0003](0003-python-backend.md) (the API and the worker), [ADR 0005](0005-job-queue-and-scaling.md) (the job queue), [ADR 0031](0031-desktop-app.md) (the desktop app needs a server to open)

## Context

Until now nobody could try BotDesk with a team without running a server, and the desktop app ([ADR 0031](0031-desktop-app.md)) is a window onto a server. The owner can't run servers themself and has no budget for hosting ([ADR 0008](0008-free-and-open-source.md)). They asked for BotDesk on their own Vercel account, on the free plan, accepting that it pauses when the plan's monthly limits run out.

## Decision

1. **One public BotDesk server, run by the maintainers, free.** It lives at `https://botdesk-app.vercel.app`. Decisions 1 to 4 of ADR 0008 still hold: there are no paid plans, and organizations bring their own AI keys. Self-hosting stays the way to run BotDesk for real work; this server is for trying it with a team and for the desktop app.
2. **One Vercel project, from the repository root** ([`vercel.json`](../../vercel.json)):
   - **Services** (beta): `web` is the Next.js app from `apps/web`; `api` is the API's container, built from `apps/api/Dockerfile` with the repository root as its build context.
   - **Routing:** `/api/*` goes to `api` and everything else to `web`, on one address. So the session cookie stays first-party and `SameSite=Lax` keeps working, as on a self-hosted server.
   - **The worker** runs as a Vercel **Daemon** (beta, production only): one 1 GiB instance of the same image running `python -m src.worker`. The API runs with `WORKER_MODE=separate` and only queues jobs.
   - **Region:** `sin1` (Singapore), next to the Neon database (`ap-southeast-1`).
3. **Settings.** Secrets (the database addresses, `SECRET_KEY`, the Brevo key and the email sender) are copied from the owner's local `apps/api/.env` into the project as sensitive variables. The owner runs the script that does it, so the values never pass through anyone else. Plain settings point every address at `https://botdesk-app.vercel.app`. Anyone can sign up (`SIGNUP_MODE` is open).
4. **What this server leaves out.**
   - Vercel's containers have no lasting disk, so files go to an organization's own S3-compatible storage (`LOCAL_FILES=false`).
   - The image has no browser, so bots browse only through a cloud browser provider (`LOCAL_BROWSER=false`).
   - Private model addresses are refused (`ALLOW_PRIVATE_MODEL_URLS=false`).
5. **Terms and privacy.** The web app has `/terms` and `/privacy` for this server, linked from the sign-up form and the site footer. They're written for this server, so they show only where `NEXT_PUBLIC_LEGAL_PAGES=on` (set in the Vercel project); a self-hosted server leaves them off, or rewrites them first. They say who runs it, that it's free and comes with no guarantees, and which services handle the data (Vercel, Neon, Brevo, and the AI providers and apps each organization picks).

## Considered options

- **Stay self-hosted only.** Rejected for now: the owner wants people and the desktop app to have a server to use, without running one.
- **A container host with a lasting disk and an always-on worker** (for example Fly.io, Railway or Render). It would allow local files and the bots' own browser. Rejected for now: those cost money or sleep on their free plans, and the owner chose Vercel.
- **The API as plain Python functions on Vercel.** Rejected: the API already ships as a container image for self-hosting. Using the same image here means the public server runs exactly what self-hosters run.

## Consequences

- **The free plan has limits.** The daemon's memory is counted for every hour it runs, and one 1 GiB instance uses up the Hobby plan's monthly memory in about 17 days. After that, background work (routines, scheduled runs and anything else the worker does) stops until the next month, while the website and the API keep answering. The Terms say the service can be paused.
  - *Correction, 2026-12-22:* replies stop too, not only background work. Every reply is a job the worker runs, so messages are saved and wait. `GET /api/v1/health/worker` says whether a worker is running, the chat then says "Bots are paused right now", and `.github/workflows/watch-server.yml` opens an issue.
- **Local development and this server share one database**, as the owner asked. So:
  - what's done locally shows up on the public server;
  - a local worker and the Vercel worker both take jobs from the same queue;
  - a migration run locally changes the public server's database at once.
  A separate Neon branch for the public server would end all three; it's one setting to change (`DATABASE_URL` and `DATABASE_URL_DIRECT` in the Vercel project).
- **Teams that don't know each other share this server.** The API keeps organizations apart by checking membership on every request. Row-level security in Postgres, the second wall the roadmap plans for this case, isn't built yet.
- **The desktop app's `package.json` is uploaded, without the rest of `apps/desktop`.** `pnpm-lock.yaml` lists every workspace project, and Vercel's frozen install fails if one is missing. `ELECTRON_SKIP_BINARY_DOWNLOAD=1` in the project stops the install from downloading Electron.
- **Sign-ins with Google** need this address added to the Google OAuth client: `https://botdesk-app.vercel.app/api/v1/oauth/callback`. A public server that lets anyone connect Gmail needs Google's app verification ([ADR 0006](0006-repo-structure-plugins-and-project.md) decision 5); until then only the test users listed on the OAuth consent screen can connect Gmail.
- **Deploys.** Today they run from the command line (`vercel deploy --prod`). Once the Vercel GitHub app is installed on the repository, every push gets a preview and `main` deploys to production.
- **Daemons and Services are in beta** on Vercel, so their settings can change. `vercel.json` is the one place to update.
