# 0035: The public server moves to botdesk-team.vercel.app, in the owner's own Vercel account

- Status: accepted (the owner chose it on 2026-12-19)
- Date: 2026-12-19
- Changes: [ADR 0032](0032-public-server-on-vercel.md) decision 1 (the address) and [ADR 0031](0031-desktop-app.md) decision 2 (the address the app opens)

## Context

The public server ran at `botdesk-app.vercel.app`, in a Vercel account the owner no longer has: their only account, "Ali Hassan's projects", doesn't have that project. So nobody could deploy to it. It kept the code from about 2026-12-09, without local agents, while desktop 0.2.0 needed them. `vercel.app` addresses belong to the project that holds them, so the owner can't take `botdesk-app` back.

## Decision

1. **BotDesk's public server is `https://botdesk-team.vercel.app`**, the `botdesk-app` project in the owner's own Vercel account (Hobby). Its settings were copied from the owner's `apps/api/.env`, as in ADR 0032. These were changed for a public server: `ENVIRONMENT=production`; `WEB_ORIGINS`, `WEB_APP_URL`, `API_PUBLIC_URL` and `NEXT_PUBLIC_API_URL` set to the new address; `WORKER_MODE=separate`, because the Daemon is the worker; `FORWARDED_ALLOW_IPS=*`, because only Vercel's proxy reaches the container. `PORT=8000`, because Vercel forwards to `$PORT` (80 by default) and the API's container listens on 8000 as a user that can't use port 80; without it every API call fails with "could not connect to $PORT=80". The test database and the retired default model weren't copied.
2. **It deploys by itself after CI** ([ADR 0034](0034-deploy-the-public-server-after-ci.md)), to this project only, by its ids.
3. **The desktop app opens the new address from 0.2.1 on.** Installed 0.2.0 apps update to 0.2.1 from GitHub Releases by themselves, and then use it.
4. **The website, README, Terms and Privacy name the new address.** Older ADRs keep the old one, as they were written.

## Consequences

- **The old address keeps running old code** until whoever holds it removes it. It shares the same database, so accounts and chats are the same on both, but its worker still takes jobs from the shared queue with old code. Local agents only work at the new address.
  - *Correction, 2026-12-22:* the two addresses were found on **different databases**. The new server's has the local-agents tables (migration `7c3e9a1f5d20`). The old server's database, which one of the owner's computers still has in `apps/api/.env`, stops at `2d5a22ea81a3` and doesn't have them. So the old worker doesn't take the new server's jobs, and accounts and chats made at the old address aren't at the new one unless they were copied. Before running a migration or changing a database password from a computer, check which database its `.env` names.
- **People sign in again** at the new address: sign-in cookies belong to an address.
- **Google sign-in** needs `https://botdesk-team.vercel.app/api/v1/oauth/callback` added to the Google OAuth client, as ADR 0032 described for the old address.
