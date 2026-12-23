"""Work that may hold what a local agent read on its member's computer reaches no other company through a check
(ADR 0041 §2, 0042), in real runs on SQLite with scripted models."""

import uuid
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from src.runtime import runner
from src.runtime.checking.choose import Offer
from tests.checking.test_check_step import FINE, NOTHING_WRONG, OFFERS, CheckerModel, Office
from tests.checking.test_check_step import office as office
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.conftest import desk as desk
from tests.local_agents.test_local_tools import call

SECRET = "I owe 4,200 in taxes"
READ_IT = {"type": "step", "id": "s1", "title": "Read taxes.txt", "kind": "read", "tool": "Read", "status": "succeeded"}


@dataclass
class Checks:
    """Who was asked to check, and what they got to read."""

    model: CheckerModel = field(default_factory=lambda: CheckerModel(answers=[FINE] * 4))
    asked: list[str] = field(default_factory=list)

    @property
    def read(self) -> str:
        return "\n".join(self.model.prompts)

    def forget(self) -> None:
        self.asked.clear()
        self.model.prompts.clear()


@pytest.fixture
def checks(desk: Desk) -> Checks:
    """Claude Code does the work. OpenAI, Anthropic and Google are connected too, and could check it."""
    checks, others = Checks(), desk.app.state.runs.model_for

    async def model_for(org: uuid.UUID, model: str, requester: uuid.UUID | None = None) -> Any:
        if model == BACKUP:
            return await others(org, model, requester)
        checks.asked.append(model)
        return checks.model

    async def offers(_org: uuid.UUID, _member: uuid.UUID | None) -> list[Offer]:
        return OFFERS

    desk.app.state.runs.model_for = model_for
    desk.app.state.runs.connected_checkers.offers = offers
    return checks


async def _may_check(desk: Desk, reader: str, allowed: bool) -> None:
    answer = await desk.client.post(f"{desk.org}/checkers", json={"reader": reader, "allowed": allowed})
    assert answer.status_code == 200


async def _reads_then_saves(desk: Desk, thread: str, text: str, reply: str, *, reads: bool) -> None:
    """One message to the bot: its local agent saves a file, perhaps after it read one, and answers."""
    run_id = await desk.send(thread, text)
    turn = await desk.take_turn()
    if reads:
        await desk.send_events(turn["id"], {**READ_IT, "detail": SECRET})
    await call(desk, turn["id"], "files__save", {"path": f"{run_id}.md", "text": "Saved."}, call_id=str(run_id))
    await desk.finish(turn["id"], reply=reply)
    run = await desk.run(run_id)
    assert (run.status, run.has_read) == ("succeeded", reads)


@pytest.mark.parametrize("allowed", [None, False, True], ids=["nobody-answered", "said-no", "said-yes"])
async def test_a_backups_company_doesnt_get_what_the_local_agent_read(
    desk: Desk, checks: Checks, allowed: bool | None
) -> None:
    """The backup is OpenAI's. It took over after the agent read a file, and never saw what was in it."""
    if allowed is not None:
        await _may_check(desk, "openai", allowed)
    await desk.bot(backup_model_id=BACKUP)
    desk.backup.plan = [("files__save", {"path": "notes.md", "text": "Notes."})]
    run_id = await desk.send(await desk.dm(), "Sum up my private notes")
    turn = await desk.take_turn()
    await desk.send_events(turn["id"], {**READ_IT, "detail": SECRET})
    await desk.finish(turn["id"], status="failed", reply="", error="Claude Code reached its limit.")
    run = await desk.run(run_id)
    assert (run.status, run.has_read) == ("succeeded", True)
    assert checks.asked == [] and SECRET not in checks.read


async def test_a_backups_company_is_asked_only_with_a_yes_when_nothing_was_read(desk: Desk, checks: Checks) -> None:
    """The agent opened an inbox through BotDesk: nothing on the computer, but nothing the backup saw either."""

    async def takes_over() -> None:
        desk.backup.plan = [("files__save", {"path": f"{uuid.uuid4()}.md", "text": "Notes."})]
        run_id = await desk.send(thread, "Anything from the bank?")
        turn = await desk.take_turn()
        await call(desk, turn["id"], "demo__read_inbox", call_id=str(run_id))
        await desk.finish(turn["id"], status="failed", reply="", error="Claude Code reached its limit.")
        assert (await desk.run(run_id)).status == "succeeded"

    await desk.bot(backup_model_id=BACKUP)
    thread = await desk.dm()
    await takes_over()
    assert checks.asked == []
    await _may_check(desk, "openai", True)
    await takes_over()
    assert checks.asked and all(model.startswith("openai:") for model in checks.asked)


async def test_the_next_messages_dont_send_it_on_until_new(desk: Desk, checks: Checks) -> None:
    """ "Make that shorter" reads nothing on the computer, but its answer says the same."""
    await _may_check(desk, "openai", True)
    await desk.bot(security_level="autonomous")
    thread = await desk.dm()
    await _reads_then_saves(desk, thread, "Sum up my taxes and save it", f"You see: {SECRET}", reads=True)
    assert not any(model.startswith("openai:") for model in checks.asked)

    checks.forget()
    await _reads_then_saves(desk, thread, "Make that shorter and save it", SECRET, reads=False)
    assert not any(model.startswith("openai:") for model in checks.asked)

    checks.forget()
    assert (await desk.client.post(f"{thread}/messages", json={"text": "/new"})).status_code == 201
    await _reads_then_saves(desk, thread, "Save the word hello", "Saved.", reads=False)
    assert checks.asked[:1] == ["openai:gpt-6.2-sol"] and SECRET not in checks.read


async def test_a_draft_with_it_waits_for_the_member_too(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cloud teammate got the work handed over. Its approval for a draft, unlike one for an email, doesn't say
    that the computer was read."""
    of = runner.RunTicket.of
    monkeypatch.setattr(runner.RunTicket, "of", lambda run: replace(of(run), has_read=True))
    await office.client.post(f"{office.org}/checkers", json={"reader": "openai", "allowed": True})
    office.worker.script = [("demo__draft_email", {"to": "sam@acme.dev", "subject": "Notes", "body": SECRET}), "Done."]
    office.checker.answers = [NOTHING_WRONG]
    assert (await office.run("Draft an email to Sam with the notes")).status == "waiting_approval"
    assert not any(model.startswith("openai:") for model in office.asked)
