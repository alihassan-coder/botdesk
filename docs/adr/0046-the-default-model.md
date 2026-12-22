# 0046: Every bot has a model that works for whoever asks

- Status: accepted (the "models" part of the next-generation build, 2026-12-22)
- Date: 2026-12-22
- Changes: [ADR 0019](0019-chat-history-summaries-and-retention.md), which says BotDesk has no organization-wide default model
- Based on: [ADR 0008](0008-free-and-open-source.md) (people bring their own AI), [ADR 0033](0033-local-agents-on-the-desktop.md) (a plan serves only its owner's runs)

## Context

A bot hired from the marketplace has no model of its own. It always meant the server's `DEFAULT_MODEL_ID`, a Claude model, so in an organization with only a Gemini key every new bot answered with a made-up stand-in reply. The model picker called this "Organization default", but there was no such setting. A server with keys in its environment lent them to every organization that signed up, so strangers could spend the operator's money without either side knowing. A member whose only AI is a plan on their computer got nothing at all until they changed each bot by hand.

## Decision

1. **The default is decided when a run starts, for the person who asked.** Nothing is copied onto bots: change the default, or add the first key, and every bot without its own model follows. One tested function decides (`decide` in `services/default_model.py`), in this order:
   1. the model the organization chose (`organizations.default_model_id`, Settings → Models & keys, owners and admins), when the person asking can use it;
   2. the server's `DEFAULT_MODEL_ID` (now empty), the same way;
   3. the best everyday model that works with tools (`model_providers/preferred.py`) of a provider the **organization** has a key for: Anthropic, OpenAI, Gemini, OpenRouter, Groq, then custom servers. A key whose last test failed comes last (only a refused key or an empty account fails a test, never an outage). Then the same for the person's own keys. Models that can't chat (embedding, reranking, speech) are skipped, and a provider with nothing else is passed over;
   4. the person's **own local agent**, when it's ready on their computer.
2. **A plan is used by itself only when there's no key at all.** Then nobody can be surprised: the choice is between that member's own tool and no answer. As soon as the organization connects a provider, that provider answers, because a bot that quietly changes from a shared key to one person's computer would work differently for each member. An agent that would bill an API key on that computer instead of a plan is never picked by itself. A saved key that can't be read still counts as a key: the run says so, and no plan starts in its place. Rule 3 of ADR 0033 holds: the plan serves only its owner's runs, and only a run's first step.
   **It starts only for a message its owner wrote.** A webhook, an app's event, a routine or another bot never starts a plan that nobody chose, and neither does a run that has read outside text (a chat with such a reply in it included): nobody is there to see it work on their computer, or the words may be someone else's. The run then fails with `no_model` and says how to allow it. **A plan somebody chose**, for the bot or as the organization's default, stays chosen for all of these, and may also be an agent that bills an API key.
3. **No model fails at once, and says so.** The run ends with the code `no_model` and a sentence that names both ways out. A bot's backup model answers first, if it has one.
4. **The stand-in model is for tests and offline development** (`STAND_IN_MODEL`, off by default). A pretend reply looks like a broken bot.
5. **A server lends its keys only when told to** (`LEND_SERVER_KEYS`, off by default). A server that has keys and doesn't lend them says so in its log at every start, with the setting's name. **Memory is a switch of its own:** with `MEMORY_ENABLED=true` the server's `OPENAI_API_KEY` serves the memory of every organization without a memory key, whether it lends its keys or not. The log line and the self-hosting guide say that too.
6. **`GET /orgs/{id}/models` says what the default is today, for you** (`default`), so the picker can show "Organization default · Gemini Helium".

## Considered options

- **Save a model on each bot when it's hired.** Rejected: the bots would keep a model whose key is gone, and changing the default would change nothing.
- **Prefer the member's plan to the organization's key.** Rejected: the same bot would answer from a different model, with different tools, and stop when that person's computer sleeps. Whoever wants it picks the agent as the bot's model, or as the organization's default.
- **Ask in setup and store a personal default.** Not needed yet: with no key the only possible answer is the person's own tool.
- **Keep lending server keys, with a warning.** Rejected: the operator finds out from the bill.

## Consequences

- **Self-hosters who set provider keys in the environment must add `LEND_SERVER_KEYS=true`**, or their bots fail with `no_model` after the upgrade. The log line and the self-hosting guide say so.
- A server that relied on `DEFAULT_MODEL_ID`'s old value gets the best Claude model anyway when Anthropic is connected.
- `preferred.py` must follow the providers' new models. If none of its names is on offer, the provider's first model is used.
- Chat summaries use the organization's default, never a member's key or plan. With no key they are skipped, as before.
- A member with only a plan has to choose it once their chat has read something from outside, or for routines and events. Choosing it in setup or in Settings → Models & keys does that for every bot.
- One default can differ between two members only when the organization has no key, or chose a local agent.
