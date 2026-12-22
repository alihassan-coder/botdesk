# ADR 0038: Every bot searches and reads the web, with the AI key it already has

Status: accepted, 2026-12-22. Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (risk, taint), [ADR 0008](0008-free-and-open-source.md) (free, bring your own keys), [ADR 0017](0017-bot-browsers-and-file-storage.md) (browsers) and [ADR 0037](0037-opening-addresses-a-bot-was-given.md) (opening addresses a bot was given).

## Context

A new bot couldn't look anything up. Searching needed a Brave Search key, and reading a page needed a browser: slow, heavy, and not on every server. Yet most organizations already pay an AI provider that searches the web with the very key they added.

## Decision

**A core plugin, Web, on for every bot and switched off per bot like any app, with two tools.**

### 1. `web.read`: a page's text, without a browser

One GET and the page's main text as Markdown, links whole, about 9,000 characters at a time. Public addresses only, checked again on every redirect; no cookies, no sign-in; limits on size, redirects and time. When a page needs JavaScript or a sign-in it says so, and names the browser only if this bot has one. [trafilatura](https://github.com/adbar/trafilatura) (Apache-2.0) finds the main text; it never fetches anything itself.

### 2. `web.search`: one tool, a small call of its own

The first of these that answers:

1. the organization's **Brave Search** connection;
2. the search built into the **provider of the bot's model**, then of its backup model;
3. **another provider whose key the organization added**, never the server's own key: nobody chose to spend that one here. Not for a bot on a custom server: that is often a private model, chosen so nothing goes to a company.

A provider's search is one separate request to its cheapest model that can search, and comes back in the same shape as Brave's: `{query, answer?, results: [{title, url, summary?, age?}], searched_with, note}`.

| Provider | How | Model | Per search, plus tokens |
|---|---|---|---|
| Anthropic | Messages API, `web_search_20250305` | `claude-haiku-5-5` | $0.01 |
| OpenAI | Responses API, `web_search`, from OpenAI's index only (`external_web_access: false`) | `gpt-6-luna` | $0.01 |
| OpenRouter | web plugin, engine `exa` | `openai/gpt-6-luna` | $0.007 |

**Why not switch on the provider's own tool inside the bot's own model call?** That saves a request, but:

- people wouldn't see it: no tool line, no record, no off switch per bot, no taint;
- it changes per provider what is saved and sent back (Anthropic's encrypted results must return word for word), so a run couldn't switch to its backup model halfway;
- OpenAI's needs another API than the one bots use, and Gemini limits mixing its search with other tools;
- each provider would behave differently. One search that is the same everywhere is worth one small call.

**Where there is none**, the tool says so and names what fixes it on this server: connect Brave Search, or add a key from one of the three. Each provider in `GET /providers` carries `searchesWeb`, so Models & keys can say "Search: not available with Gemini alone".

### 3. Safety

Both are `read` and their results are outside text, so they taint the run.

- `web.search` is `fixed`: the query goes to a service the organization chose, never to an address the bot picks. So a second search in a tainted run doesn't ask.
- `web.read` is `open`: after outside text it asks, unless the address is one the bot was given (ADR 0037). That is why it takes an address and a number, and no words of the bot's own, and why results carry every address whole.
- **A search gives only its pages' addresses.** The answer is another model's text made from the bot's own query, so an address in it that no page has is taken out: a bot could otherwise turn its own words into a "given" address. For the same reason OpenAI searches its own index only: with live access its model could open an address made up from the query.
- **A failure is outside text too.** A site can put orders in a header or a host name that an error repeats. `web.read` never repeats what a site chose, and the tool pipeline labels why any `untrusted_output` tool failed and taints the run, except for BotDesk's own fixed sentences (a time-out, no account).
- **A page can't fill the memory.** `web.read` asks for gzip only, unpacks a little at a time up to its limit, and refuses any other or stacked packing.

### 4. Money

A search counts in the bot's usage and budget: its tokens and the provider's price per search (OpenRouter states the cost itself). A bot whose budget doesn't have room for the most searches one question can take (3) doesn't search. A search that was sent but whose answer never came (a time-out, Stop) counts as one. Searches through Brave are on the organization's Brave plan and aren't counted.

## What the providers' terms say (read 2026-12-22; our reading, not legal advice)

- **Google Gemini: left out.** Its [terms for Grounding with Google Search](https://ai.google.dev/gemini-api/terms#grounding-with-google-search) let results be shown only to the person who asked, unmodified and with Google's Search Suggestions, and name "using Links to identify destination pages for crawling or scraping" as a violation. A bot that searches and then reads the pages does nearly that, and so would resolving its redirect links ourselves. An organization with only a Gemini key has no search until it adds one of the above. If the owner wants it anyway, it's one more entry in `WEB_SEARCHERS`, and showing the suggestions in the chat.
- **OpenAI**: sources must be shown as ["prominent, clickable links"](https://developers.openai.com/api/docs/guides/tools-web-search). **Anthropic**: ["citations must be included to the original source"](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool). So the tool's description and every result tell the bot to link each page next to what it used from it. That is an instruction: a model can forget it.
- **OpenRouter**: we name the engine (Exa), so a search never goes to Google by default.
- **Groq: left out for now.** It searches (`browser_search`), but its docs give neither the price nor the shape of the answer.

## Consequences

- A stranger who adds one Anthropic, OpenAI or OpenRouter key has bots that research, with nothing else to set up.
- With `web` on, a bot isn't offered `brave-search.search` too: one way to search.
- Existing bots get Web too (a data-only migration). An owner who doesn't want it switches it off per bot.
- The query leaves for the search service. For a bot that handles private data, that is one more reader of a few words.
- The answers' shapes come from the providers' docs and installed SDKs. **None of this has been tried against a live provider yet**, and neither has the related fix that keeps Gemini's thought signatures between a tool call and its result (`model_providers/openai_chat.py`): try each once with a real key before promising it.
- Both tools declare `gives_addresses` (ADR 0037).
