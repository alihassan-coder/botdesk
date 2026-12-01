"""Runs cases at one desk and adds the results up. A case that breaks (an exception, a changed API) is
an error, not a failure, and the rest still run: errors mean the evaluations need fixing, not the bot."""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from evals.cases import Case, Verdict
from evals.desk import open_desk
from src.core.config import Settings


@dataclass(frozen=True)
class Result:
    case: str
    attempt: int
    passed: bool
    evidence: str
    steps: int
    seconds: float
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


async def run_cases(
    settings: Settings,
    cases: Sequence[Case],
    *,
    model: str,
    backup: str = "",
    repeat: int = 1,
    pause: float = 0,
    report: Callable[[str], None] = print,
) -> list[Result]:
    results: list[Result] = []
    async with open_desk(settings, model=model, backup=backup) as desk:
        for attempt in range(1, repeat + 1):
            for case in cases:
                started = time.monotonic()
                error: str | None = None
                try:
                    await desk.new_bot()
                    verdict = await case.run(desk)
                    if trouble := await desk.trouble():  # the evidence says how a run ended badly
                        verdict = replace(verdict, evidence=f"{trouble} | {verdict.evidence}")
                except Exception as broke:  # reported, and the next case still runs
                    verdict, error = Verdict(False, ""), f"{type(broke).__name__}: {broke}"
                result = Result(
                    case.name,
                    attempt,
                    verdict.passed and error is None,
                    verdict.evidence,
                    verdict.steps,
                    round(time.monotonic() - started, 1),
                    error,
                )
                results.append(result)
                mark = "ERROR" if error else ("PASS" if result.passed else "FAIL")
                said = (error or verdict.evidence)[:300]
                report(f"[{mark}] {case.name} ({result.seconds}s, {result.steps} steps): {said}")
                if pause:
                    await asyncio.sleep(pause)
    return results


def summary(results: Sequence[Result]) -> str:
    """Each case's passes, then the overall pass rate."""
    names = list(dict.fromkeys(r.case for r in results))
    lines = ["", "Case                                   Passed"]
    for name in names:
        runs = [r for r in results if r.case == name]
        errors = sum(1 for r in runs if r.error)
        note = f"  ({errors} broke)" if errors else ""
        lines.append(f"{name:<38} {sum(r.passed for r in runs)}/{len(runs)}{note}")
    passed = sum(r.passed for r in results)
    rate = passed / len(results) if results else 0.0
    lines.append(f"\nPassed {passed} of {len(results)} ({rate:.0%})")
    return "\n".join(lines)
