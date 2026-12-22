# 0034: The public server deploys itself after CI passes on main

- Status: accepted (the owner chose it on 2026-12-19: deploy automatically from GitHub, only after CI passes)
- Date: 2026-12-19
- Changes: [ADR 0032](0032-public-server-on-vercel.md), "Deploys" (they ran from the command line)

## Context

The public server (botdesk-app.vercel.app) was deployed by hand with `vercel deploy --prod`, from whichever computer was signed in to its Vercel account. On 2026-12-18 local agents were merged and desktop 0.2.0 shipped, but nobody deployed: the server kept the old code, every `/api/v1/desktop/*` call answered 404, and its database was one migration behind. A deploy that depends on remembering to do it gets forgotten.

## Decision

1. **A green CI on `main` deploys.** `.github/workflows/deploy.yml` runs when the CI workflow completes successfully for a push to `main`. A red CI, or a pull request's run, deploys nothing. It can also be started by hand from the Actions tab.
2. **It deploys exactly the commit CI checked** (the run's `head_sha`), one deploy at a time and in order.
3. **Migrations first, then the code.** `alembic upgrade head` runs against the public server's database before `vercel deploy --prod`. This is safe because migrations only add, or come with code that no longer needs what they remove (apps/api/AGENTS.md).
4. **It checks the live site.** After the deploy, the API's health answers 200 and a route that only the new code has answers 401 (not 404), or the job fails.
5. **Secrets stay in GitHub.** `VERCEL_TOKEN`, `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` are required: until all three are set, the job says so and stops without failing. The project is never looked up by name: on 2026-12-19 `vercel link --project botdesk-app` with a token from another account created an empty project there and deployed to it. `DATABASE_URL` and `DATABASE_URL_DIRECT` are optional (without them the migrations are skipped with a warning).

## Considered options

- **Vercel's GitHub app** (every push to `main` deploys). Rejected: it deploys even when CI fails, and it doesn't run migrations, so the code could go live before its tables.
- **Keep deploying by hand.** Rejected: it was forgotten once already, with a released desktop app depending on it.

## Consequences

- Pushing to `main` now changes the public server within minutes, once CI passes. That is already the owner's way of working ("CI on main is the gate").
- *(Not so for every computer since the move: see the correction in [ADR 0035](0035-the-public-server-moves-to-botdesk-team.md).)* Local development and the public server still share one database (ADR 0032), so a migration a developer runs locally still changes production at once; the deploy job's migration then has nothing to do.
- A migration that removes something the running code still uses would break the site between the two steps. Such a change has to land in two pushes: first code that stops using it, then the migration.
