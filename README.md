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
  <img src="docs/screenshots/chat.png" alt="A chat with Chief, the bot that coordinates the team: it hands work to other bots and reports back" width="900">
</p>

## Try it

- **In your browser:** open **[botdesk-team.vercel.app](https://botdesk-team.vercel.app)** and click **Try the demo** to look around with sample data, no account needed. Or create an account and bring your own AI key.
- **On your computer:** the BotDesk desktop app for Windows, macOS and Linux opens the same place, and adds approval notifications and a tray icon. **[Download it](https://github.com/alihassan-coder/botdesk/releases/latest)**.
- **On your own server:** see [Self-host it](#self-host-it) below.

## What is BotDesk?

BotDesk gives your team a set of AI **bots**, each with a job: one manages your inbox, one fixes bugs, one coordinates the others. You talk to them in chat threads, the way you'd talk to a colleague. They can work while you're away, and whenever they want to do something risky, like sending an email, spending money or deleting something, they **stop and ask you first**. You approve, edit or say no.

- **Any AI model.** Bring your own key for Anthropic, OpenAI or others.
- **Built for teams.** Organizations, roles, invites, and shared bots.
- **Safe by default.** Every bot has a security level, and risky actions wait for your approval.
- **Open source and self-hostable.** MIT licensed. Run it on your own server with your own database.

## Screenshots

All screenshots are from the demo on [botdesk-team.vercel.app](https://botdesk-team.vercel.app) (**Try the demo**). Every name and number is sample data.

| | |
|---|---|
| **The website.** What BotDesk does, with a team of bots handing off a job. | **Home.** What's waiting for you, and every bot at a glance. |
| ![The BotDesk website](docs/screenshots/landing.png) | ![Home](docs/screenshots/home.png) |
| **Approvals.** Risky actions wait here until someone approves, edits or denies them. | **Marketplace.** Hire a ready-made bot with sensible defaults. |
| ![Approvals](docs/screenshots/approvals.png) | ![Marketplace](docs/screenshots/marketplace.png) |
| **Routines.** Bots repeat work on a schedule. | **New bot.** Give it a job, instructions, a model, a security level and a budget. |
| ![Routines](docs/screenshots/routines.png) | ![New bot](docs/screenshots/new-bot.png) |
| **Connect apps.** Integrations your bots can use, each action with a risk level. | **Usage and budgets.** What each bot spends; a bot pauses at its budget. |
| ![Connect apps](docs/screenshots/apps.png) | ![Usage and budgets](docs/screenshots/usage.png) |
| **Sign in.** Or explore the demo without an account. | **Dark mode.** Pick light, dark or system in settings. |
| ![Sign in](docs/screenshots/sign-in.png) | ![Dark mode](docs/screenshots/chat-dark.png) |

**On a phone:** the chat list, a chat, and approvals.

<p>
  <img src="docs/screenshots/phone-home.png" alt="Chat list on a phone" width="260">
  &nbsp;
  <img src="docs/screenshots/phone-chat.png" alt="A chat on a phone" width="260">
  &nbsp;
  <img src="docs/screenshots/phone-approvals.png" alt="Approvals on a phone" width="260">
</p>

## Status

BotDesk is **early, and it works**: the web app runs on the real API, bots do real work with your own model key, and every part below is covered by automated tests (about 2,500 of them). It hasn't run for a long time with many teams yet, so expect rough edges.

| Area | State |
|---|---|
| Accounts, organizations, members, roles, invites by email | ✅ Works |
| Bots: create, edit, a marketplace of ready-made bots, budgets and limits | ✅ Works |
| Chats: DMs and groups, replies streamed live, bots handing work to each other | ✅ Works |
| Tools and approvals: risky actions wait for Approve / Edit / Deny, "always allow" with fixed limits | ✅ Works |
| Agent loop: plans, self-check, many tools found on demand, skills, guard rails against loops | ✅ Works |
| Apps: Gmail, any MCP server, web search, files, a browser of its own | ✅ Works (Gmail and MCP tested against fakes) |
| Work on its own: routines on a schedule, new email, webhooks from any app | ✅ Works |
| Memory (mem0), backup model, Continue after a limit | ✅ Works |
| Any model: Anthropic, OpenAI, Gemini, OpenRouter, Groq, your own OpenAI-compatible server | ✅ Works |
| Desktop app for Windows, macOS and Linux | ✅ Works ([download](https://github.com/alihassan-coder/botdesk/releases/latest)) |
| Bots that see images, mobile app | 📋 Planned |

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
