# Proof and trust: how it looks

The design for [ADR 0041](../adr/0041-bots-prove-their-work-and-earn-trust.md). It uses the app's own tokens and components; nothing here needs a new colour or font.

**The rule for all three: quiet when all is well, plain when it isn't.** No badges, scores, shields or celebrations. Amber (`--working`) only for something a person should look at. Green only on the small check mark. Each state has an icon and words, never colour alone.

## 1. The receipt, under a reply

One muted line at the foot of the reply, which opens in place:

> Checked by GPT · 2 confirmed · 1 fixed · 1 not confirmed

- Leave out parts that are zero. Nothing to say: no line at all. While the check runs: "Checking the work…".
- Closed by default. Open by default only when something isn't confirmed or a disagreement stays.
- Open, each row is an icon, what was done, and below it, muted, how we know:

| State | Icon | Example |
|---|---|---|
| Confirmed | check, green | **Email sent to Sara.** Confirmed: BotDesk found it in Gmail's Sent folder |
| Fixed | rotate, plain | **Total corrected.** GPT found the first total, $1,420, was wrong. Claude fixed it. |
| Not confirmed | triangle, amber | **Due date.** Not confirmed: neither invoice shows one |
| Can't be checked | minus, muted | **Message posted.** This app has no way to check it |

- "Confirmed" is only for what BotDesk itself looked up. What a model thinks is "GPT found…" or "GPT found nothing wrong". Never "verified", "guaranteed" or "safe".
- When the checker is from the same company, the line says "Checked by another Claude model".
- Order: not confirmed, fixed, confirmed, can't be checked. Rows with a link open what they talk about.

## 2. The second opinion, on the approval card

Between the details and the buttons:

- Something looks wrong: an amber box, one sentence that says what was asked and what this does. "Second opinion from GPT: you asked for Thursday, but the email says Friday." **Edit** becomes the main button, not Approve.
- Nothing found: one muted line, "GPT looked at this and found nothing wrong."
- Still looking: the same line, "GPT is taking a look…". Buttons work at once; the card never waits and never moves when the answer comes (keep the line's place).
- Below it, one muted line of record when it helps: "You've approved 7 of these in a row", or "You denied this last time: wrong attachment".

## 3. The bot's page: "What it does by itself"

One list, a row per kind of action, the state on the right, in this order:

1. The open question, if there is one: the bot's own words in quotes, then **Yes**, **Not yet**, **Never**. It's about one kind of action. Never more than one at a time.
2. **By itself** since a date. The row's menu: "Ask me again".
3. **On its way**: dots and words, "7 of 10 approved". Not shown for kinds that can't be earned.
4. **Always asks**, with a small lock and why: "Spending", "Deleting for good", "Sending after it has read outside text".

- After an answer, one sentence takes the question's place: "Drafts are written without asking now. One correction from you takes this back."
- Taken back: the row says "Asks again since you changed one on 3 December", with "Give it back".
- A new bot: "New. It asks before everything that leaves BotDesk."

## Motion

The receipt opens with the existing `Collapsible`, 150 ms, height and opacity only. The answer to a question swaps in place. Nothing pulses, slides in or celebrates. Respect reduced motion.

## On a phone

Rows stack: words first, state below. Buttons keep 44 px of touch height. The receipt line may wrap to two lines; it never gets cut.
