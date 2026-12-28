"""Fixes from the 2026-12-19 review of local turns: a question the agent gives up on stops waiting for a
person at once (withdraw), a turn's usage can't be too large to save, and a successful turn that sends
no final reply keeps the words it streamed."""

from typing import Any

from sqlalchemy import select

from src.models import Approval
from tests.local_agents.conftest import Desk


def _ask(request_id: str = "req-1") -> dict[str, Any]:
    return {"requestId": request_id, "tool": "Bash", "kind": "execute", "title": "Run a command", "summary": "npm test"}


async def _working(desk: Desk) -> tuple[str, dict[str, Any]]:
    await desk.bot(security_level="ask-before-acting")
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    return thread, await desk.take_turn()


async def _approval(desk: Desk) -> Approval:
    async with desk.db() as db:
        approval: Approval | None = await db.scalar(select(Approval))
    assert approval is not None
    return approval


async def test_a_withdrawn_question_stops_waiting_for_a_person(desk: Desk) -> None:
    _, turn = await _working(desk)
    asked = await desk.post(turn["id"], "permissions", _ask())
    assert asked.json()["decision"] == "pending"

    withdrawn = await desk.post(turn["id"], "permissions/req-1/withdraw", {})

    assert withdrawn.status_code == 204, withdrawn.text
    assert (await _approval(desk)).status == "expired"
    decided = await desk.events((await desk.turns())[0].run_id, "approval_decided")
    assert [data["approval"]["status"] for _, data in decided] == ["expired"]
    # The agent asking the same question again gets a clear no, never a stale yes.
    again = await desk.post(turn["id"], "permissions", _ask())
    assert again.json() == {**again.json(), "decision": "deny", "message": "Nobody answered in time."}


async def test_the_card_says_when_the_person_did_something_in_the_window_meanwhile(desk: Desk) -> None:
    _, turn = await _working(desk)
    await desk.post(turn["id"], "permissions", _ask())

    withdrawn = await desk.post(turn["id"], "permissions/req-1/withdraw", {"why": "person-acted"})

    assert withdrawn.status_code == 204, withdrawn.text
    approval = await _approval(desk)
    assert approval.status == "expired"
    assert approval.note == "You did something in the window meanwhile. The bot looks again."
    [(_, decided)] = await desk.events((await desk.turns())[0].run_id, "approval_decided")
    assert decided["approval"]["note"] == approval.note


async def test_withdrawing_is_safe_to_repeat_and_never_undoes_a_decision(desk: Desk) -> None:
    _, turn = await _working(desk)
    await desk.post(turn["id"], "permissions", _ask())
    approval = await _approval(desk)
    decided = await desk.client.post(f"{desk.org}/approvals/{approval.id}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text

    for _ in range(2):
        withdrawn = await desk.post(turn["id"], "permissions/req-1/withdraw", {})
        assert withdrawn.status_code == 204, withdrawn.text

    assert (await _approval(desk)).status == "approved"


async def test_withdrawing_a_question_never_asked_changes_nothing(desk: Desk) -> None:
    _, turn = await _working(desk)

    withdrawn = await desk.post(turn["id"], "permissions/never-asked/withdraw", {})

    assert withdrawn.status_code == 204, withdrawn.text


async def test_usage_too_large_to_save_is_capped_and_the_turn_still_finishes(desk: Desk) -> None:
    _, turn = await _working(desk)

    finished = await desk.finish(turn["id"], reply="Done", usage={"inputTokens": 3_000_000_000, "outputTokens": 1})

    assert finished.status_code == 204, finished.text  # never a 500 the app would retry until the reply is lost
    [used] = await desk.usage()
    assert (used.input_tokens, used.output_tokens) == (2_147_483_647, 1)


async def test_a_successful_turn_without_a_final_reply_keeps_what_it_streamed(desk: Desk) -> None:
    thread, turn = await _working(desk)
    await desk.send_events(
        turn["id"], {"type": "text", "text": "I fixed the typo "}, {"type": "text", "text": "in auth.ts."}
    )

    finished = await desk.finish(turn["id"], reply="")

    assert finished.status_code == 204, finished.text
    reply = (await desk.messages(thread))[-1]
    assert reply["parts"][-1] == {"type": "text", "text": "I fixed the typo in auth.ts."}
