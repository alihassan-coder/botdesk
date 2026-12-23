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
| Not done | cross, amber | **Send an email to Sara.** It failed: no such address |
| Fixed | rotate, plain | **Total.** GPT found that the total was wrong. Sam changed its answer, and GPT doesn't find it any more |
| Not confirmed | triangle, amber | **Due date.** Not confirmed: neither invoice shows one |
| Can't be checked | minus, muted | **Message posted.** This app has no way to check it |

- "Confirmed" is only for what BotDesk itself looked up. What a model thinks is "GPT found…" or "GPT found nothing wrong". Never "verified", "guaranteed" or "safe".
- When the checker is from the same company, the line says "Checked by another Claude model". Until an owner or admin has chosen, a chat's newest receipt asks: "Let GPT (OpenAI) check your bots' work?", with everything it will read, **Yes** and **No**. The answer takes the question's place.
- For work by a local agent, a finding has a button: "Ask @writer to fix it".
- "Not done" is for an action that failed or wasn't allowed; one that nobody knows the end of is "Not confirmed". Both start the receipt open. One that failed first and then worked, the very same call, is only shown as done; one that nobody knows the end of stays, also when a second try worked: it may have happened twice.
- "Fixed" needs a second look at the changed answer that doesn't find the problem any more. Nobody looked again: "Sam changed its answer, but nobody looked at it again", as not confirmed. The answer stayed as it was: "Sam looked again and kept its answer".
- Order: not done, not confirmed, fixed, confirmed, can't be checked. Rows with a link open what they talk about.

## 2. The second opinion, on the approval card

Above the details, and above the form while you edit them:

- Something looks wrong: an amber box, one sentence with two exact quotes, what was asked and what this does. "Second opinion from GPT: the request says “on Thursday”, but this says “It's on Friday”." The buttons stay as they are.
- Nothing found, or still looking: nothing at all. "Found nothing wrong" would push people towards Yes, and it can be fooled.
- The warning opens inside the card, so the buttons move only when there is something to read.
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
