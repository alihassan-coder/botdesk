"""What a run of the jobs looks like: a table, a JSON file, and two files compared."""

import json
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.harness import Result


def _money(cost: float | None) -> str:
    return "unknown" if cost is None else f"${cost:.4f}"


def _sum(values: Sequence[float | None]) -> float | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def table(results: Sequence[Result]) -> str:
    lines = [f"{'Job':<24}{'Result':<8}{'Steps':>6}{'Tokens in/out':>18}{'Cost':>10}{'Time':>8}  Why"]
    for r in results:
        verdict = "broke" if r.broke else "passed" if r.passed else "FAILED"
        tokens = f"{r.input_tokens}/{r.output_tokens}"
        numbers = f"{r.steps:>6}{tokens:>18}{_money(r.cost_usd):>10}{r.seconds:>7.1f}s"
        lines.append(f"{r.job:<24}{verdict:<8}{numbers}  {r.reason[:160]}")
    cost = _money(_sum([r.cost_usd for r in results]))
    lines.append(
        f"\n{sum(r.passed for r in results)} of {len(results)} passed · "
        f"{sum(r.input_tokens for r in results)} tokens in, {sum(r.output_tokens for r in results)} out · "
        f"cost {cost} · {sum(r.seconds for r in results):.0f}s"
    )
    return "\n".join(lines)


def save(folder: Path, model: str, results: Sequence[Result]) -> Path:
    folder.mkdir(exist_ok=True)
    now = datetime.now(UTC)
    name = "".join(c if c.isalnum() or c in ".-" else "_" for c in model)
    path = folder / f"jobs-{now:%Y%m%d-%H%M%S}-{name}.json"
    data = {"model": model, "at": now.isoformat(), "results": [asdict(r) for r in results]}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _by_job(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    jobs: dict[str, list[dict[str, Any]]] = {}
    for result in data["results"]:
        jobs.setdefault(result["job"], []).append(result)
    return jobs


def compare(before: Path, after: Path) -> str:
    """What got better or worse between two result files, by each job's share of passing runs."""
    old, new = (json.loads(path.read_text(encoding="utf-8")) for path in (before, after))
    olds, news = _by_job(old), _by_job(new)
    lines = [f"Before: {old['model']} ({old['at'][:16]})", f"After:  {new['model']} ({new['at'][:16]})", ""]
    changes: dict[str, list[str]] = {"Worse": [], "Better": [], "Only in one file": []}
    for job in dict.fromkeys([*olds, *news]):
        if job not in olds or job not in news:
            changes["Only in one file"].append(f"  {job}")
            continue
        was, now = (sum(r["passed"] for r in runs) / len(runs) for runs in (olds[job], news[job]))
        if was == now:
            continue
        reason = next((r["reason"] for r in news[job] if not r["passed"]), "")
        line = f"  {job}: {was:.0%} → {now:.0%}" + (f"  ({reason[:160]})" if now < was else "")
        changes["Worse" if now < was else "Better"].append(line)
    for title, found in changes.items():
        if found:
            lines += [f"{title}:", *found]
    if not any(changes.values()):
        lines.append("Every job passed as often as before.")
    for label, data in (("Before", old), ("After", new)):
        results = data["results"]
        lines.append(
            f"{label}: {sum(r['passed'] for r in results)} of {len(results)} passed, "
            f"{sum(r['steps'] for r in results)} steps, "
            f"{sum(r['input_tokens'] + r['output_tokens'] for r in results)} tokens, "
            f"cost {_money(_sum([r['cost_usd'] for r in results]))}"
        )
    return "\n".join(lines)
