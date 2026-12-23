# ADR 0041: Bots prove their work and earn trust

Status: accepted, 2026-12-22; [partly built](#what-is-built-and-what-isnt-2026-12-23). Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (policy, approvals, tool records), [ADR 0026](0026-always-allow-approval-rules.md) (approval rules) and [ADR 0033](0033-local-agents-on-the-desktop.md) (local agents).

## Context

Every agent product in late 2026 works in your apps, runs on a schedule, briefs you and asks first. BotDesk does too, and that isn't a reason to choose it.

What none of them solves is why people still don't walk away: they can't tell whether the work is right. An agent says "done", and checking it has become the person's new job. Approvals make it worse: people click yes without reading, or do the work themselves.

What exists (searched 2026-12-22): one AI reviewing another's *code* is common as a plugin or a script for developers. Freedom that grows with a track record is described by AWS, GitLab and others as a pattern; we found no product people can use that does it. We found nothing that does either for everyday work, for people who don't write code.

BotDesk is in a rare place to do this. It holds the record of every action and every approval, and it runs AIs from rival companies in one team. A vendor won't ask a competitor's model to mark its own model's work.

## Decision

**A bot is hired like a person: it proves its work, a colleague from another company checks it, and it earns its freedom one kind of action at a time.**

### 1. Proof: BotDesk checks the world, not the bot's words

- A tool can say how to confirm that its action really happened (`ToolSpec.confirm`): after sending an email, read it back from Sent; after saving a file, open it. BotDesk runs it. No model is involved.
- For answers built on sources, BotDesk checks that each link in the answer was really opened in this run (by where BotDesk itself went, never by a title or a text on a page), and that a quoted passage or number is really on **that** page. It judges passages and numbers only against a page the bot opened and read to its end; about any other (a search result, a long page read in part) it says nothing, for or against. What the bot wrote or saved itself is never proof.
- The reply carries a **receipt**: what was done, how it was confirmed, what couldn't be confirmed. "Not confirmed" is shown as plainly as "confirmed", and so is what failed, wasn't allowed, or may not have happened.

### 2. A second opinion: another company's AI checks the work

- Before work counts as finished, a **checker** reads the request, the answer and the record of what was done, and looks for what's wrong or missing. It can't act, only read.
- The checker is a different model of the same company until an owner or admin says otherwise, and the receipt says so. A rival company's model finds more, but it also gets to read the work, which can hold people's email and files. So BotDesk asks once, naming the company: "Let GPT (OpenAI) check your bots' work? It will read the request, the answer and what was done." No yes, no sending.
- If it finds a real problem, the bot gets it back once, corrects its **words**, and is checked again. It has no tools then, and nothing it calls anyway is carried out: it has acted already, and "fix it" must never send a second email. If something was done wrong or is missing, the answer says so and offers to put it right. If it tries to act instead of answering, its first answer stands, with what was found.
- The person sees the result, with "Claude found that the total was wrong. Sam changed its answer, and Claude doesn't find it any more" in the receipt. It says "fixed" only when that second look at the changed answer happened and found it gone. A disagreement that stays is shown, not hidden.
- Before a person approves an action, the checker compares **the exact action with what the person asked**, never with the pages or emails the bot read: those could tell it what to say. It only ever warns. When it finds nothing, the card says nothing, because "nothing wrong" would push people towards Yes. The card's buttons stay the same.
- Work done by a local agent isn't sent back by itself: that would be a second turn on someone's plan. The receipt shows the finding with "Ask @writer to fix it".
- Only when it's worth it: work that acted outside BotDesk, made a file, used several sources or ran while nobody was watching. Small talk is never checked. It can be turned off per bot.

### 3. Earned trust: probation, then promotion

- Trust is kept per bot **and kind of action** ("labelling emails", "writing drafts", "running `npm test`"), from what people really decided: approved unchanged, approved after an edit, denied, undone, or found wrong by the checker.
- Only tools that say so can be earned (`ToolSpec.earnable`, off by default): the action must be narrow, visible and easy to put right, and unable to hide, lose or send anything. An earned action also works after the bot has read outside text (ADR 0026 §8), so an email could say "archive everything from the bank". In Gmail that leaves adding labels (never one that moves mail) and drafts; archiving and removing labels keep asking. The question says how far a yes reaches: "also after I've read an email or a web page". Clicking and typing on websites never can be earned: five harmless clicks say nothing about "Place order".
- A denial counts wherever it was given, also when a local agent asked through BotDesk's tools.
- After enough approvals in a row without a change, the bot asks for a promotion, with its record: "You've approved my last 10 drafts without changing one. May I write these without asking?" The person says yes, not yet, or never. Yes saves an approval rule (ADR 0026) with all its fixed limits.
- A denial, a correction or a failed check on that kind of action takes the promotion back at once, and says why.
- BotDesk never promotes a bot by itself. Spending, deleting for good and credentials can never be promoted. Outside text in the run still makes sending ask, and so does an `open` tool after it (ADR 0026 §8). Most replies to customers are written after reading their email, so sending them is never earned; writing the draft is.
- Only approvals that a rule could have covered count towards a promotion, so a bot never makes progress towards something it can't be given.

## Why not

- **A score.** "Trust: 87" tells nobody what the bot may do. A record of decisions does.
- **The same model checking itself.** It tends to miss the same mistakes.
- **Several checkers voting.** It costs people's plans more than it helps. One check, one fix.
- **Blocking the reply until everything is confirmed.** The person sees the answer as it's written; the receipt follows in the same message.

## A local agent as the checker (not built)

The checker is chosen as a model id, so the requester's own Codex could check Claude Code's work as `desktop:codex/…`. That needs: more than one local turn per run (turns are one per run now), the check node waiting for a turn as `desktop_turn` does, a turn that may only read and that ends in the checker's form, and a limit on how long the reply waits for it. The same second turn would let a local agent fix what was found.

## What is built, and what isn't (2026-12-23)

Built: looking actions up (Gmail, files, BotDesk's own settings, the demo), the check of links, passages and numbers, the receipt, a check by a different model **of the same company**, one correction of the answer's words, and promotions with everything that takes them back but an undo.

Not built:

- **The question "Let GPT (OpenAI) check your bots' work?"** Nobody can say yes yet, so no other company's model ever checks anything. Not after a backup model took over from a local agent either: its company was never told what the agent read, but the checker would be (`runtime/checking/who_may_check.py`). The rule that chooses one is there and waits for the answer (`organizations.checker_companies`).
- **The second opinion before an approval.** Approval cards show no warning from another AI. (On branch `ng/proof-next`.)
- **A local agent as the checker**, or one that corrects its own answer (above). For a local agent's work the receipt says what was found, with a button that asks for it.
- **Undo.** There's no undo for what a bot did, so nothing is taken back because of one.
- **Looking actions up in other apps.** MCP servers (Slack, GitHub and the like), websites and the bot's computer have no `confirm`: their rows say "This app has no way to check it".
- **Quotes without a link**, and pages the bot read only in part: BotDesk says nothing about them.

## Consequences

- A checked run costs at most 5 more model calls: the check, one more after a correction, and 3 second opinions (once those are built). The correction itself is one more call to the bot's own model. They're recorded as their own line in usage.
- Tools that can't be confirmed say so. Plugin makers have a reason to add `confirm`.
- A clean check isn't a guarantee, and the receipt never claims it is.
- **Clicks on websites always ask, also by hand.** "Always allow" (ADR 0026) could be ticked for a browser click, and then covered every click on every site, "Place order" included, even after a hostile page. It's no longer offered for clicking, typing or choosing on websites, and rules saved before allow nothing. A bot's details say so under what always asks. This narrows ADR 0026; its other rules stand.
- Commands can be earned only from a short list: the project's own test, lint, typecheck, format and build scripts through npm, pnpm or yarn (`runtime.trust.SAFE_COMMANDS`). Checkers run directly aren't on it, since their options can write files or run any program (`git log --output`, `go vet -vettool`). An earned rule covers a command only when every option in it is known to be harmless (`approval_rules.HARMLESS_OPTIONS`); others ask. Anything else can still be always allowed by hand.
- An earned label rule covers every label, not only the ones people approved. A label can't hide mail, and making the label part of the kind needs a new sort of approval rule.
- New terms for the glossary: **Receipt**, **Checker**, **Promotion**.
