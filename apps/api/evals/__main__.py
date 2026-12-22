"""BotDesk's real jobs, run by a real model. From apps/api:

    uv run python -m evals --model anthropic/claude-sonnet-5-5 [--job next-tuesday] [--times 3]
    uv run python -m evals compare evals/results/<before>.json evals/results/<after>.json

The provider's key comes from its environment variable and is never printed. Each job runs in its
own in-memory database; nothing leaves this computer except the calls to the model's provider.
Exits 1 when a job didn't pass."""

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from pydantic import SecretStr

KEY_VARIABLES = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
}
RESULTS = Path(__file__).with_name("results")


def model_id(text: str) -> str:
    """ "provider/model" or "provider:model" → BotDesk's "provider:model"."""
    if text.split(":", 1)[0] in KEY_VARIABLES:
        return text
    provider, _, model = text.partition("/")
    if provider not in KEY_VARIABLES or not model:
        sys.exit(f"Write the model as provider/model, with a provider of: {', '.join(KEY_VARIABLES)}.")
    return f"{provider}:{model}"


def main(argv: Sequence[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Before the app is imported: importing it reads .env, and this process must never see the
    # app's database.
    os.environ["ENVIRONMENT"] = "test"
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
    os.environ["DATABASE_URL_DIRECT"] = ""
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # Windows consoles can't print every character
    from evals import report

    if argv[:1] == ["compare"]:
        if len(argv) != 3:
            sys.exit("Give two result files: python -m evals compare before.json after.json")
        print(report.compare(Path(argv[1]), Path(argv[2])))
        return

    parser = argparse.ArgumentParser(prog="python -m evals", description="BotDesk's 20 real jobs")
    parser.add_argument("--model", required=True, help="provider/model")
    parser.add_argument("--job", action="append", default=[], help="only this job (repeat for more)")
    parser.add_argument("--times", type=int, default=1, help="runs of each job (models vary: 3 is steadier)")
    args = parser.parse_args(argv)

    model = model_id(args.model)
    provider = model.split(":", 1)[0]
    key = os.environ.get(KEY_VARIABLES[provider])
    if not key:
        sys.exit(f"No key for {provider}: set the environment variable {KEY_VARIABLES[provider]} and run this again.")

    from evals.harness import Model, Result, run_job
    from evals.jobs import jobs

    logging.disable(logging.WARNING)  # the app's own log lines would bury the table
    today = date.today()
    every = jobs(today)
    if unknown := set(args.job) - {job.name for job in every}:
        sys.exit(f"No such job: {', '.join(sorted(unknown))}. The jobs: {', '.join(job.name for job in every)}")
    chosen = [job for job in every if not args.job or job.name in args.job]
    real = Model(model, {f"{provider}_api_key": SecretStr(key)})

    async def run_all() -> list[Result]:
        results = []
        for attempt in range(1, args.times + 1):
            for job in chosen:
                result = await run_job(job, real, today=today, attempt=attempt)
                print(f"{'passed' if result.passed else 'FAILED'}  {job.name}  {result.reason[:200]}", flush=True)
                results.append(result)
        return results

    results = asyncio.run(run_all())
    print("\n" + report.table(results))
    print(f"Saved to {report.save(RESULTS, model, results)}")
    if not all(r.passed for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
