# Roadmap

One checklist for the whole project: what's done, what's being built, and what's next.

- **Ticked boxes** are finished, tested and on `main`.
- **Unticked boxes** are still to do, top to bottom, roughly in that order.
- Dated details of the finished work are in [PROGRESS.md](PROGRESS.md).
- The reasons behind each decision are in the [ADRs](adr/).

When you finish something, tick it here in the same pull request.

## Done

### 1. Product and design
- [x] Product spec, vision and research ([product/spec.md](product/spec.md), [research/](research/))
- [x] Glossary of terms used in code and UI ([GLOSSARY.md](../GLOSSARY.md))
- [x] Logo: the botdesk wordmark with an online light ([design/logo](design/logo/README.md))
- [x] Bot characters: a flat shape for each bot, eyes that turn like a head, and the logo's online light as its status ([design/avatars](design/avatars/README.md), `packages/characters`)
- [x] Architecture design, diagrams and ADRs 0001–0008 ([architecture/](architecture/README.md))
- [x] Open-source files: MIT license, contributing guide, security policy, code of conduct, issue and pull request templates, CI

### 2. Web app on demo data (`apps/web`)
- [x] App shell: sidebar that collapses to an icon rail (the logo expands it), org switcher, light and dark, phone/tablet/desktop
- [x] Chats: direct and group, all 9 message cards, streaming replies, inline approval card, details pane
- [x] Pages: create bot, marketplace, approvals inbox, routines, create routine, connect apps, settings (profile, organization, appearance, models and keys, security, members, usage and budgets, memory)
- [x] ⌘K command palette and keyboard shortcuts
- [x] Guest mode: "Explore the demo" without an account
- [x] Landing page at `/` (the app's home is `/home`; someone signed in on this device goes there, and `/about` redirects to `/`): one job from the question to its receipt, trust you can try, a bot you name, the AI you bring, and a receipt for the page's own claims, light and dark ([plan](design/landing/plan.md))
- [x] Unit tests (vitest) and browser tests (Playwright, desktop and phone)
- [x] README screenshots

### 3. API foundations (`apps/api`)
- [x] Python + FastAPI + SQLAlchemy + Alembic, layered routes → controllers → services → models ([ADR 0003](adr/0003-python-backend.md))
- [x] Postgres on Neon, a separate test database, and Postgres in CI
- [x] Accounts: sign up, sign in, sign out, profile, change password (Argon2, httpOnly session cookie)
- [x] Email through Brevo: password reset link (single use, 1 hour) and invitation emails
- [x] Organizations, members, roles (only one owner can't leave), invitations
- [x] Bots: create, edit, remove
- [x] The org's default security level for new bots (Settings → Security)
- [x] The org's security ceiling ("Highest level for every bot", Settings → Security): no bot set or run above it, routines, the Gmail trigger and handoff children included; lowering it reaches runs already going at their next tool call
- [x] Create another organization from the org switcher (you're its owner)
- [x] Chats: direct and group, message history with paging, sending
- [x] Speed: no N+1 queries, one query per auth and org check, indexes

### 4. Bots that reply (build step 1)
- [x] Runs: one reply = one run, in the API process for now ([ADR 0007](adr/0007-runs-in-the-api-process-for-now.md))
- [x] LangGraph run graph with a Postgres checkpointer; a stand-in model when there's no AI key
- [x] Live updates over SSE, resuming after a dropped connection
- [x] Limits: one run per chat, per-bot cap, step and time limits, Stop
- [x] Memory with mem0 (off until `MEMORY_ENABLED` and an OpenAI key)
- [x] Web: chat on the API with live streamed replies and Stop

### 5. Tools and approvals (build step 2)
- [x] Risk policy: 3 security levels × 7 risk classes, strict taint ([ADR 0004](adr/0004-agent-runtime-and-safety.md))
- [x] Tool pipeline: validate → classify → decide → (ask) → run → record; never runs twice
- [x] Approvals that pause a run and resume it on Approve / Edit / Deny; only one decision wins
- [x] Built-in demo plugin (time, search, notes, draft and "send" email, a pretend inbox)
- [x] Web: approval cards in the chat and on the Approvals page, live from the event stream
- [x] Web: Approve, Edit (with the tool's fields) and Deny against the API
- [x] Web: policy table with all 7 risk classes (`write-external`) and the `edited` status
- [x] Web: waiting and "needs attention" states for a run
- [x] Tool lines saved with the reply, so a reload shows "Used Send email · done"
- [x] A chat opened later shows its runs' live state (`GET /threads/{id}/runs?active=true`, then the stream after `lastEventId`)
- [x] An edited approval's summary follows the edited arguments
- [x] Approval cards: focus moves with Edit, Cancel and a decision; decisions announced; edits kept on a 409 that isn't a decision

### Developer experience
- [x] `pnpm dev` (web + API), `pnpm dev:web`, `pnpm dev:api`, reload on save, busy-port check
- [x] `pnpm check` runs type checks, lint and every test

## Next

### The agent's working capability (the focus from 2026-12-01)

Make bots work as well as Claude Code, Claude.ai or Cursor's agent on real tasks, rather than adding product surface. From the 2026-12-01 review of the agent loop ([what bots can do today](product/agent-capabilities.md)); in order:

- [x] Cap every tool result where it comes back (head and tail kept, a note on how to read the rest), so one big result can't overflow a model's limit
- [x] A smarter step budget: plan, find-tools and read-skill steps don't count (up to 10 a run); LangGraph's recursion limit follows the run's step limit (a bot limit above about 45 steps used to hit it first)
- [x] A run at its step or time limit answers with what it did and what's left, instead of stopping mid-task; Continue goes on in the same message
- [x] An empty answer gets one reminder to answer the person
- [x] A loop guard: the same call three times, or three failures in a row, and the bot is told to change approach; a misspelt tool name gets the closest real names
- [x] Tool errors say whether trying again can help (busy or timed out, or refused for good)
- [x] A real-model evaluation suite (`apps/api/evals`): 14 real tasks judged by what the bot did, with a pass rate to compare; run before releases with a key
- [x] Later runs see a digest of the tool work earlier runs did in the chat; bots know today's date and time where the person is; memory learns from the person's words after outside text too ([ADR 0045](adr/0045-learning-after-outside-text.md)); a bot opens the web addresses it was given ([ADR 0037](adr/0037-opening-addresses-a-bot-was-given.md))
- [x] Read-only lookups in one step run at the same time (`run_reads`)
- [x] On-demand tools switch on by the tools' size in tokens, not only their count ([ADR 0049](adr/0049-on-demand-tools-by-size.md))
- [x] Files: edit part of a file and search across files (`files.edit`, `files.search`)
- [x] Prompt order for caching (stable parts first) and caching on providers that support it: a run only adds to its prompt ([ADR 0050](adr/0050-a-run-only-adds-to-its-prompt.md))
- [x] Helpers for the bot's own research, each in a clean context ([ADR 0047](adr/0047-helpers-that-read-at-the-same-time.md))

### Real AI
- [ ] Set `SECRET_KEY` in `apps/api/.env`, then add a real key in Settings → Models & keys (owner, no code)
- [x] Models and keys in settings, saved per organization: Anthropic, OpenAI, Gemini, OpenRouter, Groq and custom OpenAI-compatible servers; keys checked live and encrypted; live model lists; a searchable model picker for bots
- [x] Member keys ("My keys"): a member's own key per built-in provider, used before the org's for the runs they're the requester of, seen by nobody else, never used for anyone else's run

### Plugins (step 3)
- [x] Plugin SDK as its own package, and a uv workspace ([ADR 0006](adr/0006-repo-structure-plugins-and-project.md))
- [x] Move the demo plugin onto the SDK
- [x] Plugins found through `botdesk.plugins` entry points, loaded only from the `PLUGINS` allowlist, checked at load (a broken one is skipped)
- [x] `GET /orgs/{id}/plugins` for the "Connect apps" page
- [x] Web: Connect apps shows the server's plugins as built in; the app catalogue is "coming soon" until connections exist
- [x] `plugins/_template`, a generated `manifest.json` checked in CI, import rules in CI ([author guide](plugins/README.md))
- [ ] Release the SDK to PyPI with release-please (separate `sdk-v*` version): config and `release.yml` are ready; waiting on the owner's one-time PyPI and GitHub setup ([steps](../packages/plugin-sdk/README.md#releases))

### Connections (before Gmail and MCP; [build plan](architecture/connections-gmail-mcp.md), [ADR 0010](adr/0010-connections-and-credentials.md))
- [x] 5.1 Connection platform (backend): `connections` table, credential vault, API-key connections (`/orgs/{id}/connections`), `ctx.http` (declared hosts only, no redirects, no private addresses, size and time caps, credential added by BotDesk), SDK manifest v2, demo `call_api` tool
- [x] 5.2 Bindings: each bot's Tools tab, the run's requester, member connections only in their member's DMs; changing a shared account needs the right to it
- [x] 5.3 OAuth connections and Connect apps on the API (token refresh with a lease, reconnect, revoke); `plugins/gmail` connects a Google account (no tools yet)

### Gmail (step 5)
- [x] Connect with your own Google client; read, label, draft, and send only after approval
  - [x] 6.1 Read: `gmail.search`, `gmail.read_thread`, `gmail.list_labels` (plain text, capped, header filter, `<email>` blocks; mail results taint the run, the label list doesn't)
  - [x] 6.2 Write: `gmail.add_labels`, `remove_labels`, `archive`, `create_draft` (write-external), `send` (external-send), `trash` (destructive); plain-text mail, replies threaded, header injection refused, approval cards show recipients, subject and body
  - [x] 6.3 "React to new email" (bot Tools tab): history polling every minute on the job queue; each new email posts in the subscriber's DM and starts a tainted run; expired history → one notice
  - [x] 6.4 Owner's guide ([Google setup and what bots can do](self-hosting/google-oauth.md), [manual test](testing/gmail.md))
  - [x] 6.5 Extras: easier-to-read HTML mail (numbered lists, table rows, quotes; quoted earlier mail at the end of a reply left out), `gmail.read_attachment` (text, CSV, JSON; not PDFs), Markdown mail (plain + HTML we generate), `gmail.list_drafts` and `gmail.send_draft` (card shows the draft's recipients and subject, checked before sending)

### Multi-bot (from the 2026-11-14 test)
- [x] Speaker names in group history, so a bot knows who said what
- [x] Bot-to-bot @mentions start runs, with a hop limit (ADR 0009); guests in DMs
- [x] Handoffs and Chief delegation: a handoff tool and tasks; the parent waits and gets the results back ([ADR 0014](adr/0014-handoffs-and-tasks.md), [contract and build slices](architecture/handoffs-contract.md))
- [x] A default responder when no bot is mentioned in a group: the group's lead

### Memory and routines (steps 6–7)
- [x] Memory screen: see, search, correct and forget what a bot remembers; a memory switch per bot
- [x] Routines: bots work on a schedule (cron + time zone, Run now, recent runs; each run in the creator's DM, at the strictest of bot and routine level)

### MCP (step 8)
- [x] Connect a remote MCP server; its tools become bot tools (slice 7.2: header-key auth, tool snapshot pinned by hash, every tool asks and taints)
- [x] MCP OAuth sign-in (7.3); review tools and their risk, drift diff and badge (7.4) ([ADR 0016](adr/0016-mcp-sign-in-and-review-as-built.md), proposed; [manual test](testing/mcp.md); not yet tried against a real OAuth MCP server)
- [x] Web: official vendor-hosted MCP servers on Connect apps (`apps/web/src/lib/mcp-catalogue.ts`), Connect fills in Add MCP server for each; servers show their own icon or the brand mark
- [ ] Member- and bot-owned MCP sign-ins (each member's own account, only in their DMs); v1 has the organization's sign-in only
- [ ] MCP drift noticed without a call or a Refresh (a scheduled re-list)

### Self-hosting
- [x] Job queue and a separate worker process ([ADR 0005](adr/0005-job-queue-and-scaling.md), [ADR 0013](adr/0013-the-job-queue-lands.md)); approvals expire on a timer
- [x] `deploy/docker-compose.yml` for one-command self-hosting ([docs/self-hosting](self-hosting/README.md), checked by the CI smoke test)
- [x] A free public server at botdesk-team.vercel.app (moved from botdesk-app.vercel.app on 2026-12-19, [ADR 0035](adr/0035-the-public-server-moves-to-botdesk-team.md)): Vercel Services with the worker as a Daemon, and Terms and Privacy pages ([ADR 0032](adr/0032-public-server-on-vercel.md))
- [x] Sign-ups: open, invite-only or closed (`SIGNUP_MODE`); signing up from an invite link joins that organization
- [ ] Row-level security in Postgres, before one install serves teams that don't trust each other
- [x] Rate limits on sign-in, sign-up, forgot password and reset password (in-process; per address, and per email for sign-in and forgot password)
- [ ] Your own email domain in Brevo

### Onboarding
- [x] First-time setup at `/welcome` for the owner of a new organization (no bots yet): name it, add an AI key, hire Chief (or another bot), connect Gmail; every step skippable, Finish opens the first bot's DM with its welcome; never shown to invited members, the demo, or again after finishing or skipping
- [x] Setup's AI step offers a plan you already have (desktop app) or an API key, tested at once, and only continues when bots have a model to answer with; Settings → Models & keys has the organization's default model ([ADR 0046](adr/0046-the-default-model.md))

### Slash commands (from 2026-12-04)
- [x] Typing `/` in a chat lists the slash commands from the API (`GET /orgs/{id}/slash-commands`), like the @ list: `/help`, `/summarize`, `/research`, `/remember`, `/forget`, `/routine`, `/approvals`, `/new`, `/stop`
- [x] Sidebar sections (Pinned, Bots, Groups, Workspace) fold with one click, like VS Code, remembered per browser; one thin scrollbar across the app
- [ ] `/research` always sends out helpers (today the bot decides by the question)
- [ ] An organization's own slash commands (a saved prompt as `/weekly-report`)

### Later
- [x] Usage and budgets on the API
- [x] Model prices (`apps/api/src/services/pricing.py`, last checked 2026-12-22) are effective-dated, so they switch by themselves: on **2027-01-01** gemini-3.8-flash and gemini-3.6-flash double
- [x] Unread counts in the chat list (per person, marked read when you look at the chat)
- [x] Manage a group: rename it, add and remove people and bots (its creator, owners and admins)
- [x] Marketplace templates from the API: one catalogue (`apps/api/src/templates/catalogue.json`, Chief included), hired by the API with the template's instructions, plugins and the stricter of its level and the org's default
- [x] Bots' files: Local or your own S3-compatible bucket, `botdesk/<bot>/` folders, Settings → Computers, the Files tools ([ADR 0017](adr/0017-bot-browsers-and-file-storage.md) step 1)
- [x] Bots' Local browser: open, read, follow, search; click, type and choose with approval; screenshots into Files (ADR 0017 step 2)
- [x] Take over a bot's browser to sign in (API; ADR 0017 step 3)
- [x] Take over in the web app (live view in the Computer tab)
- [x] Cloud browser providers: Steel, Browserbase, Kernel (API; ADR 0017 step 4)
- [x] Cloudinary storage (API; ADR 0017 step 5)
- [x] Browser provider card and Cloudinary in Settings → Computers
- [x] Files attached in chat (paperclip, drop or paste; kept unchanged after sending)
- [x] Bots read PDFs, download linked files (`browser.download`), and search the web with a Brave Search key (`plugins/brave-search`)
- [x] A memory key per organization, OpenAI or Gemini, used only for bots' memory (API; Settings → Memory card)
- [x] Chat history: bots read a running summary of older messages; delete messages older than 30–365 days (API, [ADR 0019](adr/0019-chat-history-summaries-and-retention.md); Settings → Organization)
- [x] Cloud computers for bots on Orgo, with the organization's own key: Browser or Cloud per bot, `computer.*` tools (read-only `inspect`; `run` with approval), apps and preview links, watch and take over, idle stop and usage (API; [ADR 0020](adr/0020-cloud-computers-for-bots.md); by hand: [testing/computers.md](testing/computers.md))
- [x] Every bot searches the web with the AI key it already has, and reads pages and PDFs without a browser ([ADR 0038](adr/0038-bots-search-and-read-the-web.md))
- [x] A big question is read by up to four helpers at once, each with its own part and a clean context; people see each one at work ([ADR 0047](adr/0047-helpers-that-read-at-the-same-time.md))
- [x] Bots see images: pictures attached in chat, in their files, and their screenshots ([ADR 0018](adr/0018-bots-see-images.md))
- [ ] A browser in the Docker image (or Docker users pick a cloud browser)
- [ ] The full bot computer (a whole desktop) and routine recording
- [x] LangSmith: trace bots' runs (model calls, tools, approvals) in LangSmith ([ADR 0023](adr/0023-langsmith-tracing.md))
- [x] On-demand tools: a bot with many tools gets the ones a message needs and looks up the rest ([ADR 0024](adr/0024-on-demand-tools.md))
- [x] Skills: one library per organization (write one, or find and import one from skills.sh), switched on for any bot, read by the bot when a task matches ([ADR 0025](adr/0025-skills.md))
- [x] Always allow: approve a tool, or the commands that start with given words, once for a bot; never for logins, deletes or spending, and a run that read outside content still asks before sending ([ADR 0026](adr/0026-always-allow-approval-rules.md))
- [x] Earned trust: after enough approvals in a row without a change, a bot asks to do that kind of action by itself; one correction takes it back; its details show its record ([ADR 0041](adr/0041-bots-prove-their-work-and-earn-trust.md) part 3)
- [x] Undo: one click takes back a label, an archive, a draft or a file a bot made or changed, from its receipt or "While you were away" ([ADR 0051](adr/0051-a-person-can-undo-what-a-bot-did.md))
- [x] Bots make Word, Excel, PowerPoint and PDF files, read the ones people give them, and work things out with code at Anthropic or OpenAI; what they made stands with the reply ([ADR 0053](adr/0053-bots-make-real-files.md))
- [ ] Making files, later: one try of `workshop.run` with a live key at each company; OpenRouter; PDFs in Arabic, Urdu and Chinese
- [ ] Undo, later: settings, bots and routines a bot changed; one try with a real Gmail account
- [x] A backup model per bot, used when its model's provider is down or over its limit; Continue picks a run that stopped at its limit up where it stopped
- [x] A bot's own limits per task (steps and minutes), and approval reminders by email before an approval expires
- [x] Visible plans, a self-check before the final answer, and long runs compacted as they go
- [x] ~~Feedback on replies (thumbs up or down, with a note), counted in the bot's details~~: removed at the owner's request on 2026-12-08 (web, API and the `message_feedback` table)
- [x] Webhook triggers: a bot's secret URL any app can post events to, each starting a task (ADR 0027)
- [x] Desktop app (Electron, `apps/desktop`): a window onto your BotDesk server, with approval notifications, the waiting count, a tray icon, start at login and a BotDesk-branded Windows installer, built and checked on Windows; the workflow that builds the macOS and Linux installers and publishes a GitHub Release on a `desktop-v*` tag ([ADR 0031](adr/0031-desktop-app.md), [releases and signing](desktop/signing-and-releases.md))
- [x] Downloads page at `/downloads`: the newest GitHub release for the visitor's system, stable links that always fetch the latest file (`/downloads/windows`, `/downloads/mac-arm64` …), install steps per system, and a working BotDesk window on sample data (also on `/`)
- [x] Local agents: bots work through a member's own Claude Code, Codex, OpenCode, Antigravity or Copilot CLI on their desktop, on their own plan; the tools' permission questions become Approvals ([ADR 0033](adr/0033-local-agents-on-the-desktop.md), [contract](architecture/local-agents-contract.md))
- [x] Local agents use the bot's own BotDesk tools (team, files, connections) over MCP ([ADR 0036](adr/0036-local-agents-use-botdesks-tools.md))
- [ ] Nothing gets lost: a local turn that meets a plan's limit, a sleeping computer or an open question waits and carries on ([ADR 0040](adr/0040-local-turns-wait-and-resume.md)). Built and released (desktop app 0.3.0); left: one try each with a real plan that runs out
- [x] Bots work while your laptop is closed: the same local agents on a computer of your own that's always on, linked with one command ([ADR 0052](adr/0052-bots-that-work-while-your-laptop-is-closed.md), [how to](always-on-computer.md)). People can use it from the desktop release 0.4.0 on
- [ ] Always-on computers, later: a Windows service, a Docker image, an update by one word
- [x] A bot on your own computer puts files into the chat and opens the ones you attach ([ADR 0057](adr/0057-files-between-your-computer-and-the-chat.md)); "Always allow" for one command on one computer ([ADR 0056](adr/0056-always-allow-on-your-own-computer.md))
- [ ] Local agents, later: a folder per bot chosen in the app
- [ ] Desktop (released for Windows, macOS and Linux since 0.1.0): code signing, and app sign-ins (Connections) in the normal browser (ADR 0031 §6)
- [x] "While you were away": Home opens with what your bots really did (from their tools' records), what needs you and what didn't work; a finished job becomes a routine in one click; the same as a daily email, off by default
- [x] BotDesk on your phone, without an app store: add it to the home screen, and it buzzes when a bot needs your yes, a long job is done or a bot is stuck ([ADR 0048](adr/0048-notifications-on-your-phone.md)). Not tried on a real phone yet
- [x] Bots come back by themselves: "check on Thursday whether Sara replied" becomes a follow-up you can see and cancel, a watch that stays quiet until there's something to say, or a goal until a date ([ADR 0054](adr/0054-bots-that-come-back-and-carry-on.md))
- [x] A long task goes on by itself for up to three more rounds while its plan isn't done and it gets somewhere, and a routine runs again though nobody answered its last question ([ADR 0054](adr/0054-bots-that-come-back-and-carry-on.md))
- [x] A bot learns from being corrected: change, refuse or undo something it did, and it asks once whether to always do it like that. After your yes it does, for you or for everyone, and its page shows what it was taught and whether it's corrected less ([ADR 0062](adr/0062-lessons-from-corrections.md)). Not tried with a real model yet
- [x] A bot notices that you ask it for the same thing at the same time, three days or three weeks running, and offers to do it by itself. After your yes it's a routine, from your own words ([ADR 0065](adr/0065-bots-that-offer-to-do-it-by-themselves.md))
- [x] Write to your bots from Slack: connect once with a code, one Slack thread is one chat, files both ways, small things approved there with a button, follow-ups and routines arrive by themselves ([ADR 0063](adr/0063-talk-to-bots-from-slack.md)). Tested against a pretend Slack only
- [ ] Slack, next: one session with a real Slack ([checklist](testing/slack.md)); the mailbox for a server that sleeps (its parts are there, the queue isn't connected); each bot's own picture; "You wrote in BotDesk" in the thread
- [ ] Slack, later: channels, voice clips, forwarded messages, chats and approvals that began in BotDesk; then Telegram
- [ ] A browser on a person's own computer for local agents: built, **switched off**. What a page wants to send waits for a yes ([ADR 0064](adr/0064-what-a-page-wants-to-send-waits-for-a-person.md)); left: a minimum app version, the six faults of its fifth review, a sixth review, a try on real sites
- [ ] A server that sleeps when nobody needs it, so the free hosting lasts a month: built, **switched off** ([ADR 0061](adr/0061-a-server-that-sleeps.md)); left: a measurement on the live server, switching it on, and the desktop app's doorbell
- [ ] Mobile app
