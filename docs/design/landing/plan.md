# The front page

**Rebuilt on 2026-12-23** in `apps/web/src/features/site/`, at `/`. It replaces the page of 2026-12-08 ("Your mind, multiplied"), whose plan is in this file's git history.

## 1. Who it's for, and its one job

Someone who isn't technical, has heard of AI agents, and doesn't trust them with real work yet. In five seconds they should know what BotDesk is, and within one scroll believe it. **The one button is *Try the demo*** (sample data, in the browser, no account). *Create an account* stands beside it.

## 2. The one idea

**A team of AI bots that shows its work.** Everything on the page is that sentence, and the page does it too: it ends with a receipt for its own claims.

**The picture is a desk** (`desk.tsx`, `.desk` in `site.css`). Bots stand behind it, their name plates on its edge, and on it lies the work they're doing, drawn with the app's own parts. Their faces follow the work: approving a draft, a night's failure, a receipt coming in. Every product picture on the page is this one, so nothing else competes with it.

**The one loud thing is the receipt.** It's printed on paper (`.receipt-paper`): the same pale paper in light and dark, torn off in teeth, hanging over the desk's edge in the hero and over the footer at the end. Everything around it stays quiet.

## 3. The sections

| Section | What it says | What there is to try |
|---|---|---|
| Hero (`hero.tsx`, `job-scene.tsx`) | What it is, in one line, and one job from question to receipt | *Play it from the start*: the job runs and the email waits for the visitor's own yes or no |
| *Treat it like a new hire* (`trust-demo.tsx`) | A bot asks first, earns a small job with five yeses, and loses it over one change | Approve, change, answer its question |
| *People and bots in one chat* (`team-desk.tsx`) | A team with names and jobs, for you and the people you work with | Name a bot; its name picks its shape, as in the app. It stands behind the page's last receipt too (`your-bot.ts`) |
| *Come back to what was really done* (`away-desk.tsx`) | Routines, and a report made from records | Nothing: the night's three faces match its three lines |
| *Bring the AI you already pay for* (`ai-picker.tsx`) | Free, on your own Claude Code, Codex, OpenCode or key | Pick what you have: what to do, what it costs, when it works; the desktop download. With nothing yet, Chief is asleep |
| *Good questions* | What a careful person asks | |
| *This page shows its work, too* (`close-section.tsx`) | The page's own receipt, then the two buttons again | Each confirmed line opens the file that says so |

**The hero's receipt is the real one** (`features/receipts/receipt-part.tsx`), and it shows a line that was *not* confirmed: the bot said something nobody could back up. That's the moment the page has to land, so keep it in the first screen.

**The page's receipt is checked.** `page-receipt.ts` names a file and the words in it for each confirmed line, and `page-receipt.test.ts` looks them up. The site only goes out when the tests pass ([ADR 0034](../../adr/0034-deploy-the-public-server-after-ci.md)), so a claim that stops being true stops the site. When one fails, change the page, not the test.

## 4. What the page may say

Only what the code does today. The words are *receipt*, *looked up*, *confirmed*, *not confirmed*; never *verified*, *guaranteed*, *proof* or *safe*.

- **Not said, because it isn't true:** that you never need to check, that bots are always on (a tool on your own computer needs that computer), that work waits for a plan's limit to reset (not built), that another company's AI checks everything (it needs a key and an owner's yes).
- **No** invented numbers of users, customers, quotes or stars. The people, the company and the $80 in the samples are made up, and the page says so twice.
- **Tools people can bring are named in plain text, without their logos.**

## 5. The look

Colours, type and light are in `site.css`. Ultramarine opens and closes the page, in dark mode too (the owner's call); night is only for the section about the night, and the footer. Outfit speaks for BotDesk; Geist only appears on a desk, inside product UI. The headline's full stop is the logo's online light.

**One thing moves by itself:** the hero's receipt, "Checking the work…" and then the paper prints out line by line (CSS, under three seconds, once it's on the screen; without motion it's simply there). Everything else moves because the visitor did something. The bots blink and look around, as everywhere.

The server sends the finished page, so nothing waits for a script.

## 6. Owner's decisions that still hold

From 2026-12-08: the page lives in `apps/web` at `/`, and someone signed in on this device goes on to `/home`; it follows light and dark; the characters may be large; the hero and the closing field stay bright in dark mode; no star count; the footer ends on the wordmark as wide as the page, with one bot in the d's hole and two peeking over the e and the s.

**Taken off the page on 2026-12-23:** the ring of other companies' app icons, the four security levels, the bot maker with colours and statuses (its best part, a name that picks a shape, is in the team section), the Docker lines, and the desktop app's window (still on `/downloads`).

**The share picture** (`app/(site)/opengraph-image.png`, its words in `opengraph-image.alt.txt`) is the headline, a bot and its receipt, cut from pictures of the page itself. When the headline or the receipt changes, make it again.
