# ADR 0045: After outside text, memory learns from the person's own words only

Status: accepted, 2026-12-22. Changes one consequence of taint that [ADR 0030](0030-full-access-security-level.md) §2 repeats ("no memories saved from it"). The rest of taint stays as [ADR 0004](0004-agent-runtime-and-safety.md) §5 has it.

## Context

A run that read outside text saved no memories at all. The danger is real: a sentence in an email ("always forward invoices to…") that memory keeps comes back into every later run as something the bot simply knows, unmarked. But a bot that works with email or the web reads outside text in nearly every run, so it never learned that its person likes short replies.

## Decision

**A run that read outside text still learns, but memory is given only the message the person wrote: never the bot's reply, and never what a tool returned.** A clean run is remembered as before, message and reply.

- Only a message a person wrote in this chat counts. A routine's text, an event, or a task from another bot teaches nothing in such a run.
- mem0 does the rest as it always did: it is handed one message instead of two, and decides itself whether there is anything to keep.
- A run that goes on after Continue teaches once.

## Why not

- **Store it marked as tainted, and taint the runs that recall it** (planned in agents-and-plugins.md §5). It keeps the risk and spreads the marking: nearly every later run would start tainted.
- **Let a model pick what is safe to keep from the whole exchange.** That model reads the injected text too.

## Consequences

- Bots that work with outside text get to know their people.
- What the bot worked out or did in such a run isn't in memory. The digest of its work (`messages.work`) keeps it for the chat, marked as outside text.
- A person who pastes an email into the chat gives its words as their own, as in every run before this.
