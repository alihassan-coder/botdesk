# Landing page plan

**Built on 2026-12-08** in `apps/web/src/features/site/`, at `/about`; moved to `/` the same day (see below). This is the plan it was built from; the owner's decisions just below changed parts of it, and where they differ, those decisions and the page win.

**Owner decisions, 2026-12-08** (these win over the plan below): the page lives inside `apps/web`, not in a new `apps/site`, at `/` (first at `/about`, which now redirects to `/`); the signed-in app's home moved to `/home`, a signed-out visitor there is sent to `/`, and someone signed in on this device (not a guest) who opens `/` goes on to `/home`; it follows the app's light and dark themes; the characters are chosen ([avatars/](../avatars/README.md)) and may be large and animated; the main button is *Try the demo* (the app's guest demo), with *Get started* beside it; no star count yet. Added after the first build: the hero and closing fields are the same bright Ultramarine in dark mode too; under the hero, the apps bots can connect as a ring of real full-colour app icons around Chief (read from the MCP catalogue; pick one and Chief looks at it, a wire draws out, and a panel says what a bot does there; icons in `apps/web/public/brands/`, CC0); *Every bot gets a face*, a playground after the team where a name picks the shape and you pick the colour and status, shown as the app draws it; the AI providers' marks under *Any model*; and a footer that ends on the wordmark as wide as the page, with one bot in the d's hole and two peeking over the e and the s (the b and the o stay plain, the owner's call).

## 1. Who it's for, and its one job

**Who:** someone who runs a small team or business, has heard of AI agents, and wants help without handing a bot free rein. Often not a developer. Second: developers who might host BotDesk for a team, or contribute.

**One job:** get the visitor to try the demo. It runs in the browser on sample data, with no account, no key and nothing to install. Everything else on the page either makes them want to try it or tells them why it's safe to.

The second action sits beside the main one every time: **Get it on GitHub** (to host it, star it or contribute).

## 2. Where it lives, and what it's built with

**A new small app, `apps/site`, next to `apps/web`.** It's a static site and never touches the signed-in app.

Why not inside `apps/web`:

- `/` is the signed-in home (`src/app/(app)/page.tsx`). Signed out, `AuthGate` shows a loading mark and sends you to `/sign-in`; there is no public page today. A landing page at `/` would mean moving the home and changing `AuthGate`'s redirects and their tests.
- The session is only known in the browser, so the server can't pick between landing page and home at `/`.
- Every self-hosted install would ship a marketing page its team never needs.

Fallback, if the owner wants one app: a route group `src/app/(site)/about/` with its own layout. It needs no change to the app, but the page lives at `/about`, not `/`.

How `apps/site` is set up:

- Next.js 16 with `output: "export"`: plain files, so it can be hosted free with nothing to run (GitHub Pages or Cloudflare Pages).
- The same stack and versions as `apps/web`: next 16.4.6, react 19.3, Tailwind 4.3.3 with the same Turbopack loader, shadcn with the `radix-nova` preset, lucide-react. pnpm reuses what is already downloaded, so the install is small.
- shadcn parts: `button` and `accordion`, added with `pnpm dlx shadcn@latest add button accordion`.
- No new libraries. The motion is CSS plus one small client component; everything else is a server component. All dependencies are already MIT, ISC or Apache-2.0.
- Fonts through `next/font`: Outfit (the logo's face; SIL Open Font License, already used by the logo build) and Geist.
- Brand files copied from `docs/design/logo/` (wordmark SVGs, favicon, `og-image-1200x630.png`); later, `tools/build.mjs` writes them here as it does for `apps/web`. Screenshots from `docs/screenshots/`.
- `pnpm-workspace.yaml` already includes `apps/*`. The root `package.json` gains `dev:site` (port 3001) and `build:site`. The site has no `dev` script, so `pnpm dev` still starts only the web app and the API.
- **No file in `apps/web` changes.**

```
apps/site/src/app/layout.tsx, page.tsx      fonts, metadata, the page (server)
apps/site/src/sections/*.tsx                one file per section below
apps/site/src/scene/handoff-scene.tsx       the motion moment ("use client")
apps/site/src/character/bot-character.tsx   the slot for the chosen character
```

## 3. The look

Colours, all from the logo:

| Name | Hex | Role on the page |
|---|---|---|
| Ultramarine | `#3B30FF` | The hero and closing fields; primary buttons on white |
| White | `#FFFFFF` | The page ground; text on Ultramarine (contrast 6.9:1) |
| Ink | `#0E0E14` | Text on white |
| Night | `#0B0B18` | Only the "while you're away" section, where dark means night |
| Light | `#8F88FF` | Online lights and hand-off lines on Night (6.6:1) |

**Type.** Outfit is BotDesk's own voice: headlines at 800, set tight like the wordmark (−0.045em); lead text at 20px; body 18px with 1.55 line height, lines under 65 characters. Geist appears only inside product UI, so those pieces look exactly like the app. One fixed look: the page doesn't follow the app's light and dark setting.

**The headline's full stop is the online light**, the same dot as on the wordmark's o. It is the only coloured detail in the type. (The real `.` stays in the text for screen readers.)

**Layout.** Left-aligned text on a 12-column grid, 1200px wide at most; product UI and characters break out to the right. One idea per section, each with its own visual. The page itself has no cards; radius and shadows appear only inside product UI, copied from the app.

What changed after checking the first draft against the brief:

- The hero sat on Night with an ultramarine accent: the stock dark page with one bright colour. Now the hero is an Ultramarine field, and Night appears once, where it means night.
- A row of three feature cards (Approvals, Routines, Any model) became separate sections, each with its own visual.
- The team was a grid of same-size bot cards. Now it's a row of characters at different sizes, and their lights double as the status key.

Never: all-caps labels above headings, meta strings joined with middle dots, rows of identical cards, made-up numbers (users, installs, "10x"), arrows tacked onto button text, Grok or xAI assets, or another product's mascot or art.

## 4. Sections, with draft copy

### 1. Hero (Ultramarine)

```
botdesk●                                     Docs   GitHub   [Try the demo]

Your mind,                      ┌ the hand-off scene ─────────────────┐
multiplied●                     │ You: Get me ready for Thursday's     │
                                │      Globex meeting.                │
Give a job to your own team     │               Chief ●               │
of AI bots. They divide the     │       ┌─────────┼──────────┐        │
work, use your apps, and ask    │  Researcher ●  Sales ●  Inbox ●     │
you before anything risky.      │                   [approval card]   │
[Try the demo] [Get it on GitHub] └─────────────────────────────────────┘
Free and open source. The demo needs no account.
```

- **Headline options:** A (recommended, matches the README): *Your mind, multiplied.* B: *Hand it off. Keep the final say.* C: *AI teammates that ask before they act.*
- **Text:** Give a job to your own team of AI bots. They divide the work, use your apps, and ask you before anything risky.
- **Buttons:** Try the demo (primary, white on Ultramarine). Get it on GitHub.
- **Small line:** Free and open source. The demo needs no account.
- **Visual:** the hand-off scene (part 5): your message, Chief, three teammates and an approval card. Real product parts (the handoff card, the approval card) in Geist, with the bot characters. On phones it comes after the buttons, as a tree from top to bottom.

### 2. Approvals

- **Headline:** It asks before anything risky.
- **Text:** Before a bot sends an email, spends money or deletes something, it stops and shows you exactly what it wants to do. Approve it, change it, or say no. Nothing happens until you decide.
- **Visual:** the app's approval card, large: Inbox Manager, *Send reply to Vicky (Globex)*, To, Subject, Body, then Approve, Edit, Deny. Three notes point at it: *The exact email, word for word.* *Why it asked: sending counts as risky.* *Change it, then send.* Inbox Manager's character sits beside it, its light on *needs your approval*.
- **Under it,** the four security levels as one ordered scale, strictest first: Read only, Ask before acting, Autonomous within limits, Full access. *Choose how much each bot may do alone. New bots start at Ask before acting.*
- **One more line:** Once a bot has read an email or a web page, it asks before acting outside BotDesk, even if it could act alone before. Outside text can try to trick it.

### 3. The team

- **Headline:** A teammate for each kind of work.
- **Text:** Each bot has a job, its own instructions, a model and a monthly budget. Hire a ready-made bot, or describe a new one in a few sentences.
- **Visual:** the characters in one row at different sizes, Chief the largest. Each shows its name, its job and what it's doing, from the demo team. Together they show every status, so the page needs no separate key:

| Bot | Status | Line |
|---|---|---|
| Chief | working | Handing out 3 tasks |
| Researcher | thinking | Reading about Globex |
| Inbox Manager | needs your approval | 2 replies waiting for you |
| Sales Outbound | ready | Next run tonight at 11 PM |
| Expense Manager | done | Filed 9 receipts today |
| Bug Fixer | needs attention | Lost access to staging |

- **Link:** See the ready-made bots (the demo's Marketplace). On phones: two columns, Chief across both.

### 4. While you're away (Night)

- **Headline:** It keeps working while you're away.
- **Text:** Give a bot a routine and it runs on a schedule, when a new email arrives, or when another app sends it news. In the morning, the results wait in your chat.
- **Visual:** a timeline down the left, because times are a real order: *11 PM* Sales Outbound writes follow-ups. *2 AM* Bug Fixer runs the failing test again. *6 AM* Inbox Manager sorts new email. At *8 AM*, on the right: your chat with Chief, a short morning summary and two approvals waiting. Small characters with Light-coloured lights.

### 5. Yours to keep

- **Headline:** Free, open, and yours.
- **Text:** BotDesk is open source under the MIT license. Run it on your own server, keep your data in your own database, and bring your own AI key. You pay your AI provider directly. BotDesk never charges.
- **A short list,** plain text with no icon boxes:
  - Any model: Anthropic, OpenAI, Google Gemini, OpenRouter, Groq, or your own server. Each bot picks its own, with a backup.
  - A budget for each bot. It pauses when it reaches it.
  - Memory you can read and edit.
  - Built for teams: organizations, roles and invites.
- **Visual:** the README's two Docker lines in a code block with a Copy button, captioned *On your server*.
- **Button:** Read the self-hosting guide.

### 6. Questions (an accordion)

- **Is BotDesk really free?** Yes. It's MIT open source with no paid plans. You pay your AI provider for what your bots use, with your own key.
- **Do I need a server?** To use it with your team, yes: BotDesk runs on a server you control. The demo needs nothing; it runs in your browser.
- **Can a bot do something risky without asking?** Not unless you allow it. New bots start at Ask before acting, and an owner sets the highest level any bot may have.
- **Which apps can bots use?** Gmail, web search, files and a browser of their own today, plus any app with an MCP server. More apps come as plugins.
- **Where does my data live?** On your server, in your database. Bots' files can go to your own storage.

### 7. Try it (Ultramarine, closing the page as the hero opened it)

- **Headline:** Try it in your browser.
- **Text:** The demo runs on sample data, right in your browser. No account, no key, nothing to install.
- **Buttons:** Try the demo. Get it on GitHub.
- **Visual:** the real chat screenshot (`docs/screenshots/chat.png`; `phone-chat.png` on phones) in a plain browser frame, with one small character, ready.

**Footer:** the wordmark; GitHub, Docs, Self-hosting guide, Contributing, Security; MIT license.

### Places for the bot character

One component, `<BotCharacter status size color />`, with `status` one of: ready, thinking, working, needs your approval, done, needs attention.

| Where | How many | Size | Moves? |
|---|---|---|---|
| Hero scene | 4 (Chief and three teammates) | 56–80px | Its light changes during the motion moment |
| Approvals | 1 (Inbox Manager) | 48px | No |
| The team | 6, one per status | 64–160px | No |
| While you're away | 3, on Night | 40px | No |
| Try it | 1 | 48px | No |

Any character must: read clearly at 24px and at 160px; have a still pose; show status by more than colour alone; stop any idle motion under reduced motion; and stay readable on Ultramarine. The avatar sketches use ultramarine for *needs you*, which would vanish on the hero field, so the scene sits on a white surface or the light gets a white ring. Characters are decorative (`aria-hidden`), because the bot's name is always in text beside them.

Until one is chosen, the stand-in is the app's `BotAvatar` (an initial on a colour tile) plus a status dot, so building can start now. The app's statuses map as idle → ready, waiting-approval → needs your approval, error → needs attention; *thinking* and *done* are new, and the avatar work should define them.

## 5. The motion moment: one ask becomes many

The hero scene plays once, in under 5 seconds:

1. 0.0s: your message appears.
2. 0.5s: Chief's light turns to *thinking*.
3. 1.2s: Chief says *On it. Three tasks.* Three lines draw from Chief to Researcher, Sales Outbound and Inbox Manager, 120ms apart; each light turns to *working*.
4. 2.8s: Researcher and Sales Outbound turn to *done*.
5. 3.4s: Inbox Manager turns to *needs your approval*, and its approval card rises 8px and fades in.

Then it stops and waits. The scene's Approve button is real: pressing it turns the light to *done*, the card says *Approved by you*, and Chief says *All done. Your notes for Thursday are in Files.* A small Replay button runs it again.

**How:** a small client component steps through `data-step` values; CSS transitions on transform and opacity only, ease-out `cubic-bezier(0.23, 1, 0.32, 1)`, 200–300ms each; lines drawn with `stroke-dashoffset`. It starts when the scene is half in view and the tab is visible (on phones it's below the fold), and it never loops. The rest of the page is still: no scroll reveals, no fade-ups. Elsewhere, motion only answers a click (a question opening, a button press).

**Reduced motion:** the scene shows its final frame at once (three hand-offs drawn, two done, the approval waiting). No drawing, no pulses, no Replay. Approve still works, as an instant change, and character idle motion is off. Because the sequence is under 5 seconds and plays once, it needs no pause control (WCAG 2.2.2). Screen readers get a one-sentence summary of the scene, and the result of pressing Approve is announced in a polite live region.

**Done when:** checked in a real browser at 390, 1024 and 1440px; keyboard focus visible on Ultramarine and on Night; no sideways scrolling at 390px; a Playwright smoke test checks the buttons' destinations and that reduced motion shows the final frame.

## 6. Open questions for the owner

1. **Demo link.** May we put the demo (the web app on sample data, no backend) on a free host such as Vercel's free plan, so *Try the demo* opens it in one click? Without it, the main button becomes *Get it on GitHub*.
2. **Address.** Is there a domain for the page? If not, GitHub Pages gives a free one: `alihassan-coder.github.io/botdesk`.
3. **GitHub stars.** Show the live star count beside the GitHub button, or leave it out until the number is bigger? It would be the real count, read when the site is built.
4. **The character.** Once it's chosen, may it be large in the team row (up to 160px) and animate in the hero, or should it stay small everywhere?
5. **Audience.** Is the main reader a team lead who tries the demo and asks someone else to host it (as planned), or a developer who hosts it? That decides whether the Docker lines stay on the page or move to the guide.

Separate from this page: the sign-in page's brand panel says "Host it yourself or use ours", but ADR 0008 says there is no hosted service. That line should change on its own.
