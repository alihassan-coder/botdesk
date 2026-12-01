"""The real-model evaluations (`evals/`) keep working as the API changes: every case runs to a verdict
with the stand-in model (which fails most of them: it has no judgement), and none breaks."""

from evals.cases import CASES
from evals.runner import run_cases, summary
from tests.conftest import TEST_SETTINGS


async def test_every_evaluation_runs_to_a_verdict() -> None:
    lines: list[str] = []
    results = await run_cases(TEST_SETTINGS, CASES, model="", report=lines.append)  # the stand-in
    assert [r.case for r in results] == [case.name for case in CASES]
    assert [r.error for r in results if r.error] == []
    assert "answers-plainly" in summary(results) and len(lines) == len(CASES)
