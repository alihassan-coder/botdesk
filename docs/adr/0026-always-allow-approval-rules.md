# 0026: Always allow: approval rules a person saves while approving

- Status: accepted (owner asked for it on 2026-12-01; ADR 0004's Consequences promised it; the design is mine)
- Date: 2026-12-01
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (the policy, taint, the fixed limits), [ADR 0010](0010-connections-and-credentials.md) (a call acts through one account), [ADR 0012](0012-mcp-servers.md) (MCP tools are `external-send` unless an admin says otherwise), [ADR 0020](0020-cloud-computers-for-bots.md) (`computer.run`)

## Context

ADR 0004 made bots ask before every action above `write-internal` and said how people would live with it: "saved rules ('always allow labelling from this bot') are how users reduce approval fatigue, and those rules can never allow `credential` or tainted `external-send`." Nothing saved rules yet. The owner's bot Coder needed 45 approvals, 31 of them for `computer.run` (often the same few commands: `npm test`, `git status`, `pnpm build`), and more for MCP tools, which are `external-send` by default. A person who approves the same thing for the tenth time stops reading the card, which is worse than not asking.

## Decision

1. **A rule is per bot.** It says "this bot may do this without asking", and nothing about other bots. It is called an **approval rule** in code and "Always allow" in the app.
2. **Two kinds.**
   - **A whole tool:** "Always allow *Label an email* for Inbox Zero", with any arguments.
   - **A command:** for command tools (`computer.run`, `computer.start_app`), only the commands that start with given words: "Always allow commands starting with `npm test`". A command tool always needs words; "every command" is never a rule.
3. **Commands match on whole words, never raw text.** The command is split into words as the shell splits them (quotes respected), and the rule's words must be its first words: `npm test` covers `npm test --watch=false` and `git commit -m 'fix: login'` is covered by `git commit`, but `npm test` never covers `npm testx`, `CI=1 npm test` or a command that doesn't parse. **A command with a shell control character is never covered**: `;`, `&`, `|`, `<`, `>`, `$`, `` ` ``, `(`, `)`, a line break or any other control character can make it run more than its first words say (`npm test; rm -rf ~`, `npm test $(cat ~/.ssh/id_rsa)`). Such a call asks as before, and no rule can be saved from it. **A rule's words are a plain command**, checked when it's saved and again whenever it's used: none that bash would expand (`* ? [ ] { } ~ ! #`: the splitter reads `'build/*'` and `build/*` as the same word, bash doesn't), no `NAME=value` first word, no first word that runs whatever code it's given (shells, `env`, `sudo`, `xargs`, `find`, `sed`, `awk`, interpreters like `python` and `node`, `npx`…, by name or path), and a `git` rule names its subcommand (`git status`), since `git -c` can run any program. The card suggests nothing for those commands.
4. **A rule covers the account it was saved on.** It keeps the approval's connection (none, when the tool has no account). A call through another account (Sara's Gmail instead of Ali's) isn't covered, and when that connection is removed so is the rule.
5. **Saved only while approving.** The card's "Always allow" choice sends `remember` with Approve (`POST /approvals/{id}/decide`), so **whoever may decide that approval may save the rule**, and nobody else. The rule must cover the call being approved, after any edit. It is checked before anything is decided: a rule that can't be saved is a 400 with the reason, and the approval still waits. Saving the same rule twice keeps one.
6. **The card suggests narrow words.** The command's first words, up to three and never a flag (`npm test -- --watch` → `npm test`). People can widen it (`npm`), and the card says exactly what will be allowed.
7. **Every member sees a bot's rules** (Always allowed, in the bot's details). **Owners, admins and whoever saved a rule may remove it.** The bot asks again from its next step.
8. **The fixed limits hold whatever rules say**, checked each time a call is prepared, not only when a rule is saved (an admin may make an MCP tool `destructive` later):
   - a rule only turns *ask* into *auto*; a *deny* (Read only, the organization's ceiling) stays a deny;
   - never for `credential`, and in v1 never for `destructive` or `spend` (Autonomous asks for those too; spending needs a budget first);
   - **a call that counts as `external-send` in a tainted run still asks.** That includes `open` tools (`computer.run`, MCP tools): ADR 0004 §5 counts them as `external-send` once the run has read outside text. A tainted `write-external` call (a label, a draft) may be always allowed: that is ADR 0004's own example, and only a person can save a rule.
9. **The decision trace names the rule**: `level=Ask before acting · risk=write-external · tainted=no → auto · rule=<id>`. A covered call gets no approval card; its tool line shows in the chat as usual.
10. **Rules travel with the run's toolset**, read again at every step like the toolset itself (one more query), so a rule removed mid-run stops covering calls at the next step.

## Considered options

- **Match command text as a raw string prefix**: `npm test` would cover `npm test; rm -rf ~`. Rejected.
- **Patterns (globs, regexes) in rules**: more power, and easy to get wrong in ways a person can't see on the card. Later, if words prove too narrow.
- **Rules for a whole organization, or per member**: ADR 0004's example is per bot, and a rule for every bot is a security level in disguise. Per bot keeps what a person agreed to next to the bot that does it.
- **Let rules cover tainted `open` calls** (`computer.run` after it has read a command's output): this is what would remove most of Coder's approvals, but a command after reading outside text can send data out (`git push`, a test script that calls the network), and ADR 0004 says rules never allow tainted `external-send`. Rejected here; changing it needs its own ADR.
- **Rules that expire, or allow N calls**: useful, later.

## Consequences

- New table `approval_rules`; `ApprovalOut` gains `alwaysAllow` (what the card may offer, null when no rule can cover the call); `DecisionIn` gains `remember`; new routes `GET` and `DELETE /orgs/{id}/bots/{botId}/approval-rules[/{ruleId}]`.
- **Rules help less than the evidence hoped, on purpose.** `computer.run`'s output and MCP results taint the run, and those tools are `open`, so a rule covers them only until the run first reads outside content: typically the first command of a run, or every command of a run that only reads trusted text. Whole-tool rules for `fixed` `write-external` tools (labels, drafts) work in tainted runs too. The card says "Still asks after the bot reads outside content" where that applies.
- Commands joined with `&&` are never covered. `computer.run` takes a `cwd`, so a bot doesn't need `cd app && npm test`; its tool description could say so.
- A rule allows what the command does, including scripts it runs (`npm test` runs whatever the project's test script is). The card shows the exact words; widening them is a person's choice.
