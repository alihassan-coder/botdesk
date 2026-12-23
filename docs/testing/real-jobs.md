# The real jobs

Twenty-three everyday tasks a bot must do correctly, run by a real model and scored by code. Run them before each release, and before and after any change to the runtime or the prompt.

## Run them

From `apps/api`, with the provider's key in its variable (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `GROQ_API_KEY`):

```sh
uv run python -m evals --model anthropic/claude-sonnet-5-5
uv run python -m evals --model anthropic/claude-sonnet-5-5 --times 3        # models vary: steadier
uv run python -m evals --model openai/gpt-6-luna --job next-tuesday --job asks-first
uv run python -m evals compare evals/results/<before>.json evals/results/<after>.json
```

You get a line per job as it finishes, then a table (passed or failed with the reason, steps, tokens, cost, time) and "21 of 23 passed". The same goes to `evals/results/` as JSON (not committed). `compare` lists what got worse and better. The command exits 1 when a job didn't pass.

- Each job gets a fresh organization in an in-memory database. It never reads the app's database, and nothing is sent anywhere except to the model's provider.
- Runs, tools, policy, approvals, handoffs, limits and Files are the real ones. Gmail, the calendar and the web are a pretend world (`evals/world.py`). A scripted person approves what the job allows and denies the rest.
- The pretend Gmail is the real plugin's tools with other handlers, so it can't drift. There's no calendar plugin yet, and the web's `search` and `read` are a plain pair close to the real ones. `web.helpers` is the real tool, reading that pretend web: one job must send out helpers and one must not, since they cost money ([ADR 0047](../adr/0047-helpers-that-read-at-the-same-time.md)).
- Memory isn't tested: it needs Postgres.

## What it costs

A guess, not yet measured: a job takes 2 to 8 model calls of a few thousand tokens each, so one pass is roughly 300,000 to 600,000 input tokens and 15,000 output tokens. At Claude Sonnet 5.5's list price ($2 and $10 per million) that is about $1 a pass, less with prompt caching, and about $3 with `--times 3`. The table prints the real figure for models with a known price.

## Add a job

In `evals/jobs.py`, write a check and add a `Job`:

```python
def email_the_total(seen: Seen) -> str | None:          # None: passed. Else what was wrong, in plain words.
    if wrong := one_mail_to(seen, "sara@acme.example"):
        return wrong
    return None if has(seen.world.sent[0]["body"], "4830") else "the email doesn't have the total"

Job(
    name="email-the-total",
    what="Sends the right total to the right person, after approval",
    ask=("Email Sara the total of the Bright Print invoice.",),
    approve=("gmail.send",),
    mail=(INVOICE, SARA_ASKS),
    check=email_the_total,
)
```

A job can also set `events`, `pages`, `files`, `teammates`, `fail_once`, `max_steps` and `continue_once`. Judge by what happened (`seen.world.sent`, `seen.calls`, `seen.files`) and by facts (`has`, `missing` in `evals/checks.py`), never by exact wording. Then add its right way to `RIGHT` in `tests/journeys/test_evals_jobs.py`: that test plays every job with a scripted model, without a key, so a check that can't pass is caught.

## Reading a failure

A failed job is the model's choice or a gap in BotDesk: read the reason, then run that job alone with `--times 3`. "broke" means the harness itself raised and needs fixing. Change the product only for failures several models share.
