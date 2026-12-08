# OpenBot: what BotDesk can learn

Read on 2026-12-08 from [github.com/nightly-labs/openbot](https://github.com/nightly-labs/openbot) (main at `daeb5071d1`, release v0.86.1) and [openbot.run](https://openbot.run).
OpenBot's avatars come from a separate package, [github.com/NorbertBodziony/bloub](https://github.com/NorbertBodziony/bloub) (main at `4194610ee6`).
Paths below are in the openbot repo unless they start with `bloub:`.
We learn ideas only. We copy no code, art or mascot.

## The headline finding

**The character feel on openbot.run is Grok Bot's avatar, rebuilt.**
OpenBot draws every agent with the npm package `@norbert_bodziony/bloub` 0.7.0 (`packages/brand/package.json`, `package.json` catalog).
Its own description says: "SVG recreation of the x.ai bot avatar … measured off the reference video frame by frame" (`bloub:README.md`, npm metadata).
Its README adds that the MIT licence "covers the code … not the design it imitates".
So the look the owner loves is xAI's design.
BotDesk's rules already forbid it: "never Grok's blob with eyes" (`docs/design/README.md`, `docs/research/grok-bot-teardown.md`).
What we can take is the **system around the characters**: how they are seeded, how they map to real state, how they move, and how they stay cheap.

## 1. Product, stack, license

**What it is.** A local-first desktop app for "persistent AI teammates" (`README.md` lines 6–12).
Each agent wraps a coding CLI: Codex, Claude Code, Grok, Gemini, Cursor, Cline and others over ACP (lines 6–12, 24–35).
Each agent gets its own folder `~/OpenBot/Agents/<id>`, a queue, a browser and messages to other agents (lines 27–33, 654–657).
Phone apps and a web client connect to the desktop host over WebRTC (lines 510–514, 695–703).

**Stack.**
- Desktop: Electron + SolidJS 2 renderer, Bun, SQLite event log (`README.md` 594–620).
- Site and account API: TanStack Start + Solid 2 on Cloudflare Workers with D1 and R2 (`README.md` 606–616, `apps/auth-api/package.json`).
- Site extras: Tailwind 4, Kobalte, `@paper-design/shaders`, OpenPanel analytics (`apps/auth-api/package.json`).
- Mobile: Expo/React Native with Skia (`apps/mobile/src/features/agents/components/felt-surface.tsx`); watch faces in SwiftUI and Kotlin.

**License.**
- Current code: **PolyForm Noncommercial 1.0.0** (`LICENSE`). Not open source. Commercial use needs a paid licence (`README.md` 738–747).
- Versions up to 0.1.11 were Apache-2.0 (`README.md` 745–746).
- Outside contributors sign a CLA (`README.md` 731–735).
- Third-party parts are mostly MIT; `NOTICE` lists "Blobatar 0.2.0" (MIT), Lucide, Inter, LobeHub icons and more.

**Can BotDesk (MIT) reuse any of it?** (Plain reading, not legal advice.)
- Current OpenBot code: **no**. Noncommercial terms cannot sit inside an MIT project.
- Apache-2.0 code from ≤ 0.1.11: legally yes, with its notice kept. But it is Solid, not React, and it is a year of history behind.
- bloub: the code is MIT, but it imitates xAI's art, so our "No Grok/xAI assets" rule rules it out. It also needs Solid 2 (`bloub:README.md`, "Using the package").
- Conclusion: reuse nothing. Learn the ideas.

## 2. The characters

### How they are made
- **Live SVG, no animation library.** One filled body shape, two eye shapes cut out as mask holes, drawn per frame by a pure function `engine.sample(t)` (`bloub:README.md`).
- Two styles: **flat** (`BloubBot`) and **plush**: photos of a felt body, tinted at runtime, with only the eyes moving (`bloub:docs/plush.md`; `packages/brand/src/bloub-avatar.ts` `AVATAR_STYLES`).
- No Lottie, Rive or canvas for avatars in the app. The landing page rasterises the SVGs into a canvas for its network scene (`apps/auth-api/src/components/landing/AgentNetworkSection.tsx`, `rasterize()`).
- A user can upload a photo instead. The generated face is the fallback if it fails to load (`packages/ui/src/features/agents/AgentAvatar.tsx` lines 125–160).

### How many, and generation from a seed
- bloub has 14 body shapes, 12 colours and 16 resting expressions (`bloub:README.md`).
- OpenBot seeds from 11 silhouettes (one shape excluded), 16 expressions, and 10 hues plus 7 preset colours (`packages/brand/src/bloub-avatar.ts`).
- The seed is the agent id. An FNV-1a hash of `seed:shape`, `seed:expression` and `seed:color` picks each part (`stableIndex()` in the same file). Same id, same face, on every device.
- "Shuffle" offers 12 candidates per batch: first one of every shape, then new expressions (`avatarCandidateSeeds()`).
- The editor offers shape, colour, expression and style; colour names are translated (`packages/ui/src/features/agents/avatar-hue-label.ts`, `avatar-editor.css`).
- Onboarding builds a team with shuffled, non-repeating hues and random animation offsets (`src/renderer/src/features/onboarding/onboarding-avatars.ts`).

### How faces are drawn (technique only)
- The face has only two capsule eyes. Four levers make every emotion: head turn (yaw, pitch, roll), eye spacing, eye width/height, and a per-eye tilt (`bloub:src/bot/expressions.ts`).
- Mirrored tilts give anger (tops in) and sadness (tops out). One eye smaller gives suspicion. Asymmetric sizes give confusion.
- The eyes sit on an imagined sphere, so the far eye shrinks when the head turns. That gives volume with no shading (`bloub:src/bot/face.ts`).
- Expressions blend by interpolating the numbers, so a face slides into the next (`blendExpression()`).

### States, moods and how changes animate
- App moods: `idle`, `working`, `waiting`, `failed`, `responded`, `connecting`, `asleep` (`packages/brand/src/bloub-avatar-motion.ts`).
- Mood comes from real data, in priority order: failed turn > pending approval or question > working > recent reply (`packages/ui/src/features/agents/agent-avatar-mood.ts`).
- Mood to face (`AgentAvatar.tsx` lines 29–37): working shows "thinking" (eyes look up at three pulsing dots); waiting shows a "notify" badge with a curious face; failed looks down and shakes "no"; asleep closes the eyes into stitched arcs with rising z's (`bloub:docs/plush.md`).
- **Activity faces** while working (lines 56–67): searching = curious, browsing = wide eyes, reading = attentive, running = excited, editing = proud, delegating = wink. Each face is held at least 1.4 s so it never flickers.
- Optional "working faces" cycle a random expression every 0.7–3.2 s (lines 53–54, 260–277).
- **Hover:** pointer or keyboard focus anywhere on the row (button, link, menu item) plays a random reaction: wink, surprised, excited, attentive or curious, never the same twice in a row (lines 39–51, 79, 286–304, 416–419).
- **Life at rest is eyes, not bouncing.** Blinks every 1.9–4.6 s, 18% are double blinks, each lasts 0.18 s; the gaze drifts slowly; the body never floats (`bloub:src/bot/face.ts`, `bloub:docs/measurements.md`).
- Transitions are exponential ease-outs with no overshoot. A shape change is hidden behind a blink (`bloub:docs/measurements.md`).
- Changing body or colour uses a "pop" transition in OpenBot; bloub also offers coin turn, warp, dissolve and cut (`AgentAvatar.tsx` line 138, `bloub:README.md`).
- Each avatar starts at a phase taken from its seed, so a list never blinks in step (`avatarAnimationPhase()`, lines 450–457).

### Sizes, performance, accessibility
- Drawn at a 100-unit box and scaled by CSS; small sizes (24–40 px) grow the eyes about 1.3× (`bloub:README.md`, `eyeScale`).
- 80 fps when hovered or following the pointer, 30 fps in the background; pauses off screen and in hidden tabs (`AgentAvatar.tsx` lines 20–21, 251–258; `bloub:README.md` on `fps` and `autoPause`).
- `prefers-reduced-motion` freezes the avatar on one pose (`AgentAvatar.tsx` lines 353–377).
- Avatars are `aria-hidden`; the name next to them carries the meaning.

### Related touches
- **The logo is a character too:** a rounded square with two eyes. It blinks every 4.8 s for 192 ms, its eyes follow the pointer, it reacts to a click, and five quick clicks play an easter egg (`packages/brand/src/AppLogo.tsx`, `app-logo-shape.ts`).
- Logo colour changes by build: lilac (production), amber (dev), green (preview) (`packages/brand/src/tokens.css` lines 185–191).
- The same eyes become the watch complication, with moods calm, alert, busy, asleep, away (`apps/mobile/targets/watch-complication/Buddy.swift`).
- **People look different from agents.** The landing draws humans as small flat SVG portraits with hair, glasses, freckles and blush (`apps/auth-api/src/components/landing/LandingFace.tsx`). A mixed chat reads at a glance.

## 3. The landing page

**Framework.** Solid components in `apps/auth-api/src/components/landing/`, server-rendered by TanStack Start, in 16 languages (`apps/auth-api/src/routes/_home/*.tsx`). Copy lives in `packages/i18n/src/messages/en/sitePage.ts` lines 285–439.

**Section order** (`LandingPage.tsx`; live site adds Compare links and a closing CTA):
1. Header: News, Guides, Compare, Plugins, Resources, For Teams, Pricing, Download, App.
2. Hero: "NEW · Available on" with five platform logos; H1 "Meet [blinking logo] OpenBot"; one sentence with inline provider logos; Download selector + Contact.
3. **The real app, live**, in an iframe below the hero.
4. "Your agents work together." — the agent network scene.
5. "What OpenBot does" — six features, each with a small live picture.
6. "Free for personal use" — $0.
7. "OpenBot for Teams" — four numbered offers.
8. "Questions" — nine FAQ items, including "Is it safe to let agents work on my computer?"
9. Compare (11 rivals, Grok Bot first), Download cards, "Meet your first teammate", footer with a rising glow.

**Hero.**
- Lines enter one after another: slide up and un-blur, staggered (`apps/auth-api/src/styles.css` lines 85–105).
- A WebGL laser beam travels from the Download button to the preview; the preview shows only after the beam "hits" (`LandingBeam.tsx`, `LandingPage.tsx` latches). The beam file is vendored and absent from the public repo, so it falls back to nothing.
- The preview is the real renderer with demo data, served at `/app-preview` (`apps/auth-api/src/routes/app-preview.lazy.tsx`, `LandingAppPreview.tsx`). Visitors click a working product, not a screenshot.
- Behind it: a 48 px grid masked into a soft oval (`styles.css` lines 1387–1398).

**How characters are used.**
- Network scene (`agent-network-scene.ts`, `AgentNetworkSection.tsx`): starts when 70% of it is visible. Three named agents (Ada on Codex, Linus on Claude, Grace on Gemini) join the logo hub one by one along dotted lines. Pulses travel the lines. Speech bubbles replay a real hand-off ("The sign-in test fails on Safari. Linus, can you take it?"). At 5.3 s the network grows to 24 random avatars and the camera zooms out.
- Click an agent and the network regrows from it. Click the hub for a ripple, broadcast or echo signal.
- Easter eggs (`agent-network-eggs.ts` lines 180–253, `sitePage.ts` 302–318): the Konami code rolls the scene ("Cheat code accepted."); typing "hello" makes six agents greet in chorus; "party" and "sudo" get replies; poking the hub tickles it, then it sneezes; 8 s idle puts agents to sleep; hovering an agent for 1.1 s makes it speak ("I only look busy.", "Just resting my tokens.").
- Feature pictures (`FeaturesSection.tsx`): a team chat with animated avatars and drawn humans; a "gave the task to" hand-off line; a workflow graph whose nodes spin then tick, ending in an Approval card "Post the report?" → Approve; "Ada now uses Claude Code" for provider switching.
- A honeycomb of avatars mixed with article art (`AgentHoneycomb.tsx`).

**Motion and finish.**
- Reveals use IntersectionObserver with a −40% bottom margin, once (`createLandingReveal.ts`).
- One easing family: `cubic-bezier(0.22, 1, 0.36, 1)` at 300–900 ms for reveals; a springy `cubic-bezier(0.34, 1.56, 0.64, 1)` only for small pops (`styles.css` lines 2004–2207, 2949).
- Pricing has a refractive glass lens that follows the pointer (`pricing-glass.ts`, `glass-lens.ts`), with tiny eggs: "no small print. really."
- The footer glow: nine blurred bars in the logo colours rise as you reach the end (`LandingGlow.tsx`).
- Every effect checks reduced motion and jumps to its end state.

**Copy style.** Short and plain. Headings are claims: "Your agents work together.", "Use the AI plan you have", "Change the provider, keep the agent". Example chats are real work with human names (Ada, Linus, Grace, Alan). Humour lives only in the eggs.

**Why it feels "next level".** The real product is the hero. One choreographed story, timed to the tenth of a second. Characters react everywhere: logo, network, chat, eggs. One easing family. Restraint in the words.

## 4. Agent features (brief)

- Agents message each other, reply, react and send files; channels have one task owner, explicit delegation, and Stop / Resume / Reassign (`README.md` 28–30).
- Per-agent FIFO queue, crash-safe; automatic compaction before the context fills (lines 27–28).
- **Approvals are mostly off.** Agents run with full access and no per-action approval after first-launch consent (lines 16–20). There is an "Ask first" level for MCP tools with "Always allow" (line 501), attention cards for passwords and browser takeover (line 472), and Approval nodes in workflows (`docs/glossary.md`, "workflow").
- Routines on a schedule or webhook; workflows as graphs of agents, models, conditions and approvals (`docs/glossary.md`).
- Memory: agent and channel memories; skills an agent can write and share (`README.md` 364–393).
- Imports agents from Grok Bot, memories included (`README.md` 395–399). They target the same users we do.
- A shared voice prompt: plain words, warm, lightly witty, no filler (`src/backend/agent/openbot-personality.ts`).

## 4b. The desktop app, and where agents run (read 2026-12-08)

Read from the repo's `package.json`, `electron-builder.yml`, `src/main/AGENTS.md`, `README.md` ("Linux server with no screen", "Docker") and `docs/hosted-servers.md`.

**Agents don't need your computer on.** The agents run inside the OpenBot app wherever it runs:
- On your desktop (the default). Phones, `openbot.run/app` and other desktops connect to it over WebRTC.
- As a **self-hosted server**: the same app's Linux build, headless, on a VPS or home server (`install-server.sh` + systemd) or in Docker (`ghcr.io/nightly-labs/openbot`, seccomp profile so the Electron sandbox stays on); also AWS ECS and Umbrel.
- As a paid **hosted server**: one sandbox (boat.dev) or pool VPS per server, billed by Stripe plan (Starter, Standard, Pro). It sleeps after about 15 minutes with no use and wakes for a client, the next routine run, or a Slack, Discord or Telegram message.

**How the Electron app is built.**
- Tooling: Bun 1.4 (installs and scripts), Node 24 to match Electron's, `electron-vite` (Vite builds for main, preload and renderer), `electron-builder` (installers), `@electron/fuses`, Biome, TypeScript, Vitest, Storybook, Playwright.
- `src/main`: the main process. Windows, lifecycle, tray, notifications, the `openbot://` link scheme, auto-update, and the trust boundary. IPC endpoints are declared in `packages/contracts` and handled one file per domain in `src/main/ipc/`; every message is checked for its sender, then decoded and validated.
- `src/preload`: the bridge to the UI (context isolation), with a decoder for every message type.
- `src/renderer`: the UI in SolidJS 2, Tailwind 4, Kobalte and Lucide; several windows (main, a browser window, a picture-in-picture browser, server setup, team WebRTC).
- `src/backend`: the agent side: an ACP client that drives coding CLIs (Claude Code through `@anthropic-ai/claude-agent-sdk`, Codex, Gemini, Cursor, Cline, Copilot, Kimi, Devin and more), agent store, memory, routines, tasks, threads. Helper processes (agent database, process launcher, voice) run outside the asar archive.
- Inside: MCP SDK, `node-pty` + xterm (terminals), `koffi` (native OS calls), `node-datachannel` (WebRTC), `electron-updater`, Effect, Zod, pino, `p-queue`, email (`imapflow`, `nodemailer`), the 1Password SDK, QuickJS, local voice models (sherpa-onnx, Whisper, Parakeet), and a `cua-driver` binary for computer use.
- Packaging: asar with fuses (no run-as-node, cookie encryption, asar integrity, load only from asar). macOS dmg + zip, notarized, hardened runtime, permission texts for microphone, screen capture, automation and calendars. Windows NSIS x64, code-signed by their company. Linux AppImage with an AppArmor profile. Updates from GitHub Releases through `electron-updater`.
- Development: `bun run dev` starts the account API (a Cloudflare Worker, locally), a Signal service and the Electron client with hot reload, on a profile per git worktree, seeded with demo data.

**For BotDesk's desktop app.** The parts worth copying are the standard MIT tools and habits: `electron-builder`, `electron-updater`, fuses, a preload bridge with checked messages. Our bots run on the server, so the desktop app only needs to show the same web app; it never has to host agents.

## 5. Ideas for BotDesk, in our own style

### Characters
1. **Seed from the bot id.** Hash the id into body, colour and resting face, so a new bot looks finished at once. "Shuffle" shows a batch that covers every body first.
2. **Build our own shape language from the logo.** Bodies drawn from the rounded letterforms of the Outfit wordmark, and every bot carries its own **online light**: the dot on the o becomes the bot's status light. No blob with two capsule eyes.
3. **One mood list from real state, with a fixed priority:** failed > needs Approval > working on a Run > just replied > idle > asleep (Routine paused or bot off). Use GLOSSARY words in code.
4. **Make Approval loud.** A waiting bot gets a distinct, glanceable cue (the online light turns to a pulsing badge), because Approval is BotDesk's core promise and OpenBot mostly skips it.
5. **Life from small things.** Random blinks (2–5 s, some double) and a slow glance; no constant bouncing. Hide a body change behind a blink.
6. **Activity faces with a hold time.** Map tool types (search, browse, read, run, edit, hand-off) to faces, each held at least ~1.4 s.
7. **Hover the whole row.** Hovering or focusing a sidebar row plays a small random reaction, never the same twice.
8. **Cheap by default.** SVG at a fixed box; 30 fps in lists; pause off screen and in hidden tabs; freeze for reduced motion; bigger eyes below 40 px; a seed-based phase so lists do not blink in step.
9. **People are not bots.** Humans get photos or simple drawn portraits; bots get characters. Threads stay readable.
10. **A living logo.** The online light breathes and reacts to a click. The same mark is the hub in diagrams and the tiny status icon.

### Landing page
1. **Hero = the real app on mock data.** `apps/web` already reads from `data/mock` through `store.ts`; a read-only demo route in an iframe is close to free.
2. **One signature scene:** bots around the botdesk hub hand off a task along lines, an Approval card pops up, the owner approves, then the team grows. Start at ~70% visible; click a bot to replay from it.
3. **Feature cards made of real UI parts:** a thread with a hand-off line, an Approval card with Approve, a Routine "Every Monday at 9:00", a "bring your own key" switch.
4. **Copy as claims, in plain words,** with named bots doing real tasks. Keep humour for a few hidden eggs (idle bots doze, a hovered bot says one line).
5. **Lead with what is different:** MIT, free forever, bring your own AI keys (ADR 0008), Approval before risky actions. A FAQ answer on safety.
6. **Hero entrance:** lines slide up and un-blur in sequence; the online light in the H1 blinks once.
7. **One easing family** for the whole page, and a springy curve only for small pops.
8. **A brand glow in Ultramarine and Light** on Night that rises at the footer, instead of OpenBot's lilac bars.
9. **Reduced motion everywhere:** every scene jumps to its last frame.
10. Optional: a provider strip of "works with your own keys" logos, after checking each logo's terms.
