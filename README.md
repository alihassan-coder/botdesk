<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/design/logo/svg/wordmark-white.svg">
    <img src="docs/design/logo/svg/wordmark-ink.svg" alt="botdesk" height="56">
  </picture>
</p>

<p align="center"><strong>A team of AI bots that shows its work.</strong><br>
They do jobs in your apps, ask before anything risky, and show what was checked. Free and open source, on the AI you already pay for.</p>

<p align="center">
  <a href="https://botdesk-team.vercel.app"><strong>Try it live</strong></a> ·
  <a href="https://github.com/alihassan-coder/botdesk/releases/latest"><strong>Desktop app</strong></a> ·
  <a href="LICENSE">MIT license</a> ·
  <a href="docs/getting-started.md">Get started</a> ·
  <a href="CONTRIBUTING.md">Contribute</a> ·
  <a href="docs/README.md">Docs</a>
</p>

---

<p align="center">
  <img src="docs/screenshots/front-page.png" alt="Two bots at a desk. One found that an invoice bills 12 seats instead of 10; the other asked before emailing the supplier. Under the answer is a receipt: the email was found in the Sent folder, and one sentence is marked as not confirmed." width="900">
</p>

## What is BotDesk?

You give a bot a job in a chat, the way you'd ask a colleague. It splits the work, uses your apps, and **stops to ask you before anything risky**, like sending an email. Under its answer is a **receipt**: what BotDesk looked up and confirmed, and what it couldn't.

- **Shows its work.** After a bot sends an email, BotDesk looks in your Sent folder itself. With a second AI key, another company's model checks the answer against what was really read.
- **Earns trust.** A new bot asks about everything. After enough yeses to the same small job it may ask to do it alone, and one change takes that back. Sending, spending and deleting for good can't be earned.
- **On the AI you already pay for.** Your own Claude Code, Codex or OpenCode on your computer, or a key from Anthropic, OpenAI, Google, OpenRouter, Groq or your own server.
- **Nothing gets lost.** When your plan runs out, your computer sleeps or a question waits for you, the work waits and carries on where it was.
- **Finds you.** Put it on your phone's home screen, and it buzzes when a bot needs your yes.
- **Free and open source.** MIT licensed, no paid version. Use our server or run your own.

## Try it

- **In your browser:** open **[botdesk-team.vercel.app](https://botdesk-team.vercel.app)** and click **Try the demo**: sample data, no account needed. Or create an account and bring your own AI.
- **On your computer:** the desktop app for Windows, macOS and Linux lets bots work through the Claude Code, Codex or OpenCode you already have. **[Download it](https://github.com/alihassan-coder/botdesk/releases/latest)**.
- **While your laptop is closed:** have a mini PC or an old laptop that's always on? One command links it, and your bots work there on your own AI plan. **[How to](docs/always-on-computer.md)**.
- **On your own server:** see [Self-host it](#self-host-it) below.

## See it

Everything here is the demo. Every name and number is sample data.

| | |
|---|---|
| **While you were away.** What's done, what didn't work and what needs you, from what the bots' tools recorded. | **The receipt.** What was confirmed and fixed, and a bot asking for a small job of its own. |
| ![Home](docs/screenshots/home.png) | ![A receipt under a reply](docs/screenshots/receipt.png) |
| **Helpers.** A big question is read by up to four at once, then answered once. | **Waiting for a plan.** The work is kept and carries on when the limit resets. |
| ![Four helpers reading](docs/screenshots/helpers.png) | ![Work that waits for a plan's limit](docs/screenshots/waiting.png) |
| **Hire a teammate.** A few bots that each do one job well. | **Dark mode.** Chief hands work to the others and reports back. |
| ![Marketplace](docs/screenshots/marketplace.png) | ![Dark mode](docs/screenshots/dark.png) |

<p>
  <img src="docs/screenshots/phone-home.png" alt="Home on a phone" width="260">
  &nbsp;
  <img src="docs/screenshots/phone-approval.png" alt="An approval on a phone: the whole email, with Approve, Edit and Deny" width="260">
  &nbsp;
  <img src="docs/screenshots/phone-notifications.png" alt="How to get notifications on an iPhone" width="260">
</p>

## Status

BotDesk is **early, and it works**: the web app runs on the real API, bots do real work with your own AI, and every part below is covered by automated tests (more than 4,000 of them). It hasn't run for a long time with many teams yet, so expect rough edges.

| Area | State |
|---|---|
| Accounts, organizations, members, roles, invites by email | ✅ Works |
| Bots: create, edit, a marketplace of ready-made bots, budgets and limits | ✅ Works |
| Chats: DMs and groups, replies streamed live, bots handing work to each other | ✅ Works |
| Tools and approvals: risky actions wait for Approve / Edit / Deny, "always allow" with fixed limits | ✅ Works |
| Agent loop: plans, self-check, many tools found on demand, skills, guard rails against loops | ✅ Works |
| Apps: Gmail, any MCP server, web search, files, pictures, a browser of its own | ✅ Works (Gmail and MCP tested against fakes) |
| Receipts, a second check by another model, earned trust | ✅ Works |
| Your own Claude Code, Codex, OpenCode and more, through the desktop app | ✅ Works (waiting for a plan's limit tested against stand-ins) |
| The same on a computer that's always on, with one command (Linux and macOS) | 🧪 New: tested on GitHub's machines, not on many people's computers yet |
| Notifications on your phone | 🧪 New: not tried on many phones yet |
| Work on its own: routines on a schedule, new email, webhooks from any app | ✅ Works |
| Memory (mem0), backup model, Continue after a limit | ✅ Works |
| Any model: Anthropic, OpenAI, Gemini, OpenRouter, Groq, your own OpenAI-compatible server | ✅ Works |
| Desktop app for Windows, macOS and Linux | ✅ Works ([download](https://github.com/alihassan-coder/botdesk/releases/latest)) |
| A mobile app in the app stores | 📋 Planned |

What each part can do and how it's tested: [docs/product/agent-capabilities.md](docs/product/agent-capabilities.md). What's done and what's next: [docs/ROADMAP.md](docs/ROADMAP.md).

## Run it on your computer in two minutes (no backend needed)

You need [Node.js 22+](https://nodejs.org) and [pnpm](https://pnpm.io/installation).

```bash
git clone https://github.com/alihassan-coder/botdesk.git
cd botdesk
pnpm install
pnpm dev:web
```

Open http://localhost:3000 (the landing page) and click **Try the demo**, or sign in with `ali@acme.dev` / `botdesk123`. Everything runs on demo data in your browser.

To run the real backend too, follow **[docs/getting-started.md](docs/getting-started.md)**.

## Self-host it

Run BotDesk on your own server with Docker (Postgres, API and web app in one command): **[docs/self-hosting/README.md](docs/self-hosting/README.md)**.

```bash
cp deploy/.env.example deploy/.env   # set SECRET_KEY and POSTGRES_PASSWORD
docker compose -f deploy/docker-compose.yml up -d --build
```

## How the code is organised

```
botdesk/
├── apps/
│   ├── web/      Next.js web app (the first client)
│   ├── api/      Python API: FastAPI, SQLAlchemy, Alembic
│   ├── desktop/  Desktop app for Windows, macOS and Linux (Electron)
│   └── mobile/   Mobile app (later)
├── docs/         Product, architecture, design and decisions
└── package.json  Root commands for the whole repo (pnpm + Turborepo)
```

| Command (from the repo root) | What it does |
|---|---|
| `pnpm dev` | Run the web app and the API together, both reloading when you save |
| `pnpm dev:web` | Run only the web app at http://localhost:3000 |
| `pnpm dev:api` | Run only the API at http://localhost:8000 (interactive docs at `/api/docs`); applies new migrations first |
| `pnpm test:web` / `pnpm test:api` | Run the web or API tests |
| `pnpm test:e2e` | Browser tests of the web app on demo data (Playwright) |
| `pnpm test:journeys` | The whole app in a browser, web and API together ([what it needs](docs/frontend/README.md#journeys-the-whole-app)) |
| `pnpm check` | Type checks, linting and all tests: run this before opening a pull request |
| `pnpm db:migrate` / `pnpm db:seed` | Update the database schema / add demo data |

## Documentation

Start with **[docs/README.md](docs/README.md)**, a guided map of every document. Good first reads:

- [Getting started](docs/getting-started.md): set up everything on your machine
- [How bots think and how plugins plug in](docs/architecture/agents-and-plugins.md): the core design, with diagrams
- [Frontend guide](docs/frontend/README.md) and [Backend guide](docs/backend/README.md)
- [Glossary](GLOSSARY.md): the words we use (Bot, Run, Approval, Routine…)

## Contributing

Contributions of every size are welcome: bug reports, ideas, docs, design and code. Read **[CONTRIBUTING.md](CONTRIBUTING.md)** to get set up and see how we work. Everyone taking part follows our [Code of Conduct](CODE_OF_CONDUCT.md).

## Security

Please **don't** report security problems in public issues. Email **alihassan.coder@gmail.com** instead. Details are in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). You can use, change and share BotDesk freely, including commercially.
