"""The basic behaviour checks (`cases.py`, on the demo tools) against a real model, from apps/api:

    uv run python -m evals.basics --model groq:openai/gpt-oss-120b [--backup groq:openai/gpt-oss-20b]
        [--repeat 2] [--pause 20] [--only answers-plainly,looks-it-up] [--key-file path]

The provider's key comes from its environment variable (GROQ_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY,
GEMINI_API_KEY, OPENROUTER_API_KEY) or from --key-file, and is never printed. Results go to
evals/results/ as JSON, so two runs (before and after a change) can be compared."""

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import SecretStr

from evals.cases import CASES
from evals.runner import Result, run_cases, summary
from src.core.config import Settings
from tests.conftest import TEST_SETTINGS

KEY_VARIABLES = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
}
RESULTS = Path(__file__).with_name("results")


def _settings(model: str, backup: str, key_file: str | None) -> Settings:
    keys: dict[str, SecretStr] = {}
    for model_id in filter(None, (model, backup)):
        provider = model_id.split(":", 1)[0]
        if provider not in KEY_VARIABLES:
            sys.exit(f"Unknown provider {provider!r}: use one of {', '.join(KEY_VARIABLES)}")
        key = (
            Path(key_file).read_text(encoding="utf-8").strip() if key_file else os.environ.get(KEY_VARIABLES[provider])
        )
        if not key:
            sys.exit(f"No key for {provider}: set {KEY_VARIABLES[provider]} or pass --key-file")
        keys[f"{provider}_api_key"] = SecretStr(key)
    return TEST_SETTINGS.model_copy(update={**keys, "lend_server_keys": True, "default_model_id": model})


def _save(model: str, results: list[Result]) -> Path:
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = RESULTS / f"{stamp}-{re.sub(r'[^\w.-]+', '_', model)}.json"
    path.write_text(json.dumps([r.as_dict() for r in results], indent=2), encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.basics", description="BotDesk's basic behaviour checks")
    parser.add_argument("--model", required=True, help="provider:model, as a bot's modelId")
    parser.add_argument("--backup", default="", help="a backup model, as a bot's backupModelId")
    parser.add_argument("--repeat", type=int, default=1, help="runs of each case (models vary: 3 is steadier)")
    parser.add_argument("--pause", type=float, default=0, help="seconds between cases (free tiers: about 20)")
    parser.add_argument("--only", default="", help="comma-separated case names")
    parser.add_argument("--key-file", default=None, help="a file holding the provider's key")
    args = parser.parse_args()

    wanted = {name.strip() for name in args.only.split(",") if name.strip()}
    unknown = wanted - {case.name for case in CASES}
    if unknown:
        sys.exit(f"No such case: {', '.join(sorted(unknown))}")
    cases = [case for case in CASES if not wanted or case.name in wanted]
    settings = _settings(args.model, args.backup, args.key_file)
    results = asyncio.run(
        run_cases(settings, cases, model=args.model, backup=args.backup, repeat=args.repeat, pause=args.pause)
    )
    print(summary(results))
    print(f"Saved to {_save(args.model, results)}")


if __name__ == "__main__":
    main()
