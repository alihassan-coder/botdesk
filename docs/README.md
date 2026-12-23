# BotDesk Docs

BotDesk is an open-source (MIT) team of always-on AI bots that work in your apps, talk with you in chat, and ask before anything risky. Its flows are inspired by [Grok Bot](https://x.ai/news/introducing-grok-bot).

**New here?** Read in this order:

1. [getting-started.md](getting-started.md): run it on your machine
2. [product/spec.md](product/spec.md): what we're building and why
3. [architecture/agents-and-plugins.md](architecture/agents-and-plugins.md): how it works, with diagrams
4. [../CONTRIBUTING.md](../CONTRIBUTING.md): how to send your first change

## For contributors

| Doc | What it covers |
|---|---|
| [getting-started.md](getting-started.md) | Install the tools, run the web app and API, fix common problems |
| [always-on-computer.md](always-on-computer.md) | For people: bots that work while your laptop is closed, on a computer of your own that's always on |
| [self-hosting/README.md](self-hosting/README.md) | Run BotDesk on your own server with Docker Compose: install, HTTPS, updates, backups |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Ways to help, branches, commit messages, code style, tests |
| [../SECURITY.md](../SECURITY.md) | How to report a security problem privately |
| [../CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) | How we treat each other |

## Product

| Doc | What it covers |
|---|---|
| [product/spec.md](product/spec.md) | **Start here.** v1 scope, screens, build order, current status |
| [product/vision.md](product/vision.md) | Why BotDesk exists and how it wins |
| [ROADMAP.md](ROADMAP.md) | One checklist: what is done and what is next |
| [PROGRESS.md](PROGRESS.md) | What has been built so far, newest first |
| [../GLOSSARY.md](../GLOSSARY.md) | Domain terms. Use these words in code and UI |

## Architecture and decisions

| Doc | What it covers |
|---|---|
| [architecture/README.md](architecture/README.md) | **Reading guide** for the architecture: what to read, in what order |
| [architecture/high-level.md](architecture/high-level.md) | The first, TypeScript-era proposal, kept as history. Partly replaced by ADRs 0003–0006; still the reference for bot computers and the remaining owner questions (§16) |
| [architecture/agents-and-plugins.md](architecture/agents-and-plugins.md) | **Start here for bots and plugins:** how a run works, the tool pipeline, approvals, triggers, memory, the plugin platform and **scaling** (laptop → API + worker → many workers), with diagrams |
| [architecture/review-2026-11-12.md](architecture/review-2026-11-12.md) | Critical review of the design: ranked findings, what's already good, and the owner's decisions (accepted as ADRs 0004–0006) |
| [architecture/repo-structure.md](architecture/repo-structure.md) | The monorepo layout for open source (ADR 0006): apps, packages, plugins, plugin SDK, deploy, CI, community files, releases |
| [adr/0001-product-scope-and-deployment.md](adr/0001-product-scope-and-deployment.md) | ADR 0001: product scope and deployment |
| [adr/0002-grok-bot-parity-and-plugin-platform.md](adr/0002-grok-bot-parity-and-plugin-platform.md) | ADR 0002: Grok Bot parity, plugin integrations, security levels, approvals |
| [adr/0003-python-backend.md](adr/0003-python-backend.md) | ADR 0003: Python backend (FastAPI, SQLAlchemy, Alembic, LangGraph, mem0) |
| [adr/0004-agent-runtime-and-safety.md](adr/0004-agent-runtime-and-safety.md) | ADR 0004: how runs work, approvals, security levels, taint, concurrency |
| [adr/0005-job-queue-and-scaling.md](adr/0005-job-queue-and-scaling.md) | ADR 0005: job queue (procrastinate), worker, live updates, scaling stages |
| [adr/0006-repo-structure-plugins-and-project.md](adr/0006-repo-structure-plugins-and-project.md) | ADR 0006: repo layout, plugin SDK, MCP-only plugins, DCO, releases |
| [adr/0007-runs-in-the-api-process-for-now.md](adr/0007-runs-in-the-api-process-for-now.md) | ADR 0007 (superseded by 0013): runs started inside the API process |
| [adr/0013-the-job-queue-lands.md](adr/0013-the-job-queue-lands.md) | ADR 0013: runs are jobs on procrastinate; worker embedded or separate; restarts resume runs; approvals expire on a timer |
| [adr/0008-free-and-open-source.md](adr/0008-free-and-open-source.md) | ADR 0008: free and open source forever, no paid plans or hosted service |
| [adr/0009-bots-working-together.md](adr/0009-bots-working-together.md) | ADR 0009: bots @mention each other (hop limit 3), guests in DMs, a lead bot per group |
| [adr/0014-handoffs-and-tasks.md](adr/0014-handoffs-and-tasks.md) | ADR 0014: handoffs and tasks; the parent waits for results |
| [adr/0015-gmail-attachments-formatting-and-drafts.md](adr/0015-gmail-attachments-formatting-and-drafts.md) | ADR 0015: Gmail reads text attachments, sends formatted mail from Markdown, sends saved drafts only if they still match |
| [adr/0016-mcp-sign-in-and-review-as-built.md](adr/0016-mcp-sign-in-and-review-as-built.md) | ADR 0016 (proposed): MCP sign-in on BotDesk's own OAuth flow (metadata documents, revocation, step-up), the organization's sign-in only for now, nothing offered before the review, drift checked on every call |
| [backend/README.md](backend/README.md) | Backend guide: run it, folders, request flow, routes, security |

## Building

| Doc | What it covers |
|---|---|
| [frontend/README.md](frontend/README.md) | How `apps/web` is built: folders, routes, sign-in, layout, code rules, tests |
| [plugins/README.md](plugins/README.md) | Write a plugin: copy the template, write tools, pick risk classes, test, regenerate `manifest.json`, enable it in `PLUGINS` |
| [../README.md](../README.md) | Repo layout and commands |
| [../AGENTS.md](../AGENTS.md) | Rules for coding agents |

## Design

| Doc | What it covers |
|---|---|
| [design/README.md](design/README.md) | Order of design work and rules |
| [design/logo/README.md](design/logo/README.md) | The logo (the botdesk wordmark with an online light): files, usage, rules, how it was chosen |

## Research

| Doc | What it covers |
|---|---|
| [research/grok-bot-teardown.md](research/grok-bot-teardown.md) | Grok Bot UI, screen by screen, mapped to shadcn/assistant-ui |
| [research/competitors.md](research/competitors.md) | Grok Bot vs OpenAI dots, Meta Muse, Claude Tag and open-source projects |
