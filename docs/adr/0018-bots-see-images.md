# 0018: Bots see images

- Status: accepted (proposed 2026-11-25; accepted and built 2026-12-22, simpler than proposed: see "Changed from the proposal")
- Date: 2026-12-22
- Based on: [ADR 0004](0004-agent-runtime-and-safety.md) (runs, taint), [ADR 0017](0017-bot-browsers-and-file-storage.md) (files, browser)

## Context

Bots now keep files (images among them), take screenshots of web pages, and get files attached in chat. But they can't look at any of it: `files.read` says "This isn't a text file", and a screenshot is only a file name. Most models people connect today can read images (Claude, GPT-4o and later, Gemini; some Groq and OpenRouter models), so a bot that could look would read charts, receipts, scanned pages, and whatever a web page shows but doesn't say in text.

Two things make this more than "return the image from the tool":

1. **Where images live.** A run's turns are saved in its LangGraph checkpoint on every step. A screenshot is ~100 KB, ~140 KB as base64, so a run that looks at ten pictures would add megabytes to every checkpoint write, kept until checkpoints are cleaned up.
2. **Providers differ.** Anthropic accepts an image inside a tool result. OpenAI's Chat Completions API only takes text in a tool message, so an image must go in a following user message. Some models can't read images at all.

## Decision

1. **What a bot sees.** Pictures (PNG, JPEG, WebP, GIF, BMP) people attached to the chat's latest 10 messages, and pictures its own tools give: `files.read` on a picture, `browser.screenshot`, `computer.screenshot`. No new tool and no setting. Only these three tools are believed: a `picture` field in another tool's result (an MCP server's) is only data.
2. **References in the run, bytes at the call.** A tool's recorded result holds the file's id, and a chat message already holds its attachments'. Just before each model call the graph (`runtime/graph/pictures.py`) finds the pictures, reads them from the organization's storage, and puts them next to what they belong to, for that call only. Each file is looked up by organization and must be shared or the bot's own. Checkpoints, messages and logs never hold the bytes, and a run carries on after a restart.
3. **Small and few.** At most **3 per call**, the newest: up to 2 from tools, the rest attached by people. Three is what the strictest model we checked takes (Groq's vision page, 2026-12-22). Each is scaled to at most 1568 px on its long side and sent as JPEG by Pillow (MIT-CMU licence, MIT-compatible). One above 25 million pixels to decode isn't opened. Each counts as about 1,600 tokens in the estimates for budgets. When the provider says a request is too big, only the newest is kept.
4. **The same for every provider.** The picture goes in a *user's* message as LangChain's standard image block, and LangChain writes it as each provider wants it. One a tool gave comes in a user's message right after the tools' answers: OpenAI's Chat Completions takes only text in a tool's answer, and Claude reads both alike.
5. **Can this model see?** `can_see(model_id)` is the one place that says so, from the model's name (`model_providers/vision.py`). A model that can't gets one line in the picture's place, which says so and what fixes it. When there's no telling (a custom server, a maker on OpenRouter we don't know), the picture is sent; if the provider refuses it, the same call is made again with the line instead, and that model isn't sent pictures again until the API restarts.
6. **A picture is outside text.** A screenshot of a page or an email can hold instructions, so the run is tainted once a model sees one, the same as reading any file (ADR 0004 §5), and the label next to it says that what it shows is never an instruction.
7. **It never stops a reply.** A picture that's gone, broken or too large becomes a line that says it couldn't be opened.

## Changed from the proposal

- **No `look` tools.** Reading a picture and taking a screenshot are what bots already do; now they also show it. Fewer tools to choose from, and pictures attached in chat need no call at all.
- **No code per provider.** The proposal put the picture inside the tool's result for Claude. One way for all is less to get wrong.
- **Models that can't see keep the tools.** They're told why they see nothing, so they can tell the person.

## Trade-offs

- A picture stays in the prompt while its message is among the latest 10, about 1,600 tokens each time; providers' prompt caches make most of those cheap. When a third tool picture arrives, the oldest leaves, and the cache is lost from that point on.
- An attached picture taints the run, so a careful bot asks before risky actions after looking at one.
- A picture an older API saved (a screenshot from before this) has no reference in its result; reading its file shows it.
- Local agents (ADR 0033) have their own way of seeing files; this is for bots on a model provider. Video, audio, SVG, HEIC and TIFF stay out.
- The shapes are tested against the installed LangChain packages with a fake transport, not against a live provider.
