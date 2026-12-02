# 0028: Chained read-only commands on a cloud computer

- Status: accepted (owner asked on 2026-12-02, `docs/CHANGES-TODO.md`: "give the full power of agent")
- Date: 2026-12-02
- Changes: [ADR 0020](0020-cloud-computers-for-bots.md) §4, the `computer.inspect` row ("no `;`")

## Context

`computer.inspect` runs read-only commands without asking anyone, checked by a strict allowlist. It allowed one program, or several joined by pipes, and refused `;`, `&&`, `||` and `&`. Models write `cd app && ls`, `ls; cat README.md` or `git status || git log -1` all the time. Each one was refused, so the bot lost a step, or moved to `computer.run`, which may ask a person to approve a harmless read.

## Decision

- `computer.inspect` accepts commands chained with `&&`, `||` and `;` (and a `;` at the end), as well as pipes. **Every** command in the chain must pass the same allowlist on its own; one that doesn't refuses the whole chain, with its reason.
- `cd` is allowed, with one folder or none (home), and no flags: it only changes where the next commands in the chain read. The tool's description still prefers its `cwd` argument.
- `&` stays refused: it leaves a command running in the background, past the read. So do newlines, redirection, subshells, `$`-expansion and backticks, as before.
- Every `git` in a chain is hardened as before (BotDesk's own config first), and the operators are sent as written.

## Consequences

- Reads that took two or three steps take one, and no read needs an approval.
- The allowlist is still the only thing deciding what runs: chaining adds no program and no flag, so nothing that could write runs without `computer.run`.
