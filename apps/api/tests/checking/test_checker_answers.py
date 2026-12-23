"""Who may read bots' work to check it (ADR 0041 §2): the question, the answer, and taking it back."""

from tests.account.test_member_keys import _team
from tests.checking.test_check_step import SAVE, Office
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client


async def _checkers(office: Office) -> dict[str, bool]:
    answer = (await office.client.get(f"{office.org}/checkers")).json()
    return {checker["reader"]: checker["allowed"] for checker in answer["checkers"]}


async def _answer(office: Office, reader: str, allowed: bool) -> int:
    body = {"reader": reader, "allowed": allowed}
    return (await office.client.post(f"{office.org}/checkers", json=body)).status_code


async def _answered(office: Office) -> bool:
    return bool((await office.client.get(office.org)).json()["checkersAnswered"])


async def test_a_yes_lets_that_company_check_and_a_no_takes_it_back(office: Office) -> None:
    office.worker.script = [SAVE, "It ships on Thursday."] * 3
    await office.run()
    _, receipt = await office.last()
    assert receipt["offer"] == {"reader": "openai", "name": "GPT", "company": "OpenAI"}
    assert (await _checkers(office))["openai"] is False and not await _answered(office)

    assert await _answer(office, "openai", True) == 200
    assert (await _checkers(office))["openai"] is True and await _answered(office)
    await office.run()
    _, receipt = await office.last()
    assert (receipt["checker"]["name"], receipt["offer"]) == ("GPT", None)

    assert await _answer(office, "openai", False) == 200
    office.asked.clear()
    await office.run()
    _, receipt = await office.last()
    assert not [model for model in office.asked if model.startswith("openai:")]
    assert receipt["offer"] is None  # a no is an answer: nobody is asked again


async def test_answers_are_kept_one_company_at_a_time(office: Office) -> None:
    await _answer(office, "openai", True)
    await _answer(office, "google", True)
    await _answer(office, "openai", False)
    assert [reader for reader, allowed in (await _checkers(office)).items() if allowed] == ["google"]


async def test_a_company_whose_key_is_gone_can_still_be_taken_back(office: Office) -> None:
    await _answer(office, "groq", True)
    office.app.state.runs.connected_checkers.offers = _nobody
    found = (await office.client.get(f"{office.org}/checkers")).json()["checkers"]
    assert found == [{"reader": "groq", "name": None, "model": None, "company": "Groq", "allowed": True}]


async def _nobody(*_: object) -> list[object]:
    return []


async def test_only_companies_botdesk_can_name_are_answered(office: Office) -> None:
    for reader in ("everyone", "openrouter/everyone", "openai/x", "/openai", "mistral"):
        assert await _answer(office, reader, True) == 400, reader
    assert not await _answered(office)


async def test_members_see_who_may_check_but_only_owners_and_admins_answer() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (_, client):
        path, _, _ = await _team(client)  # Sara, a member, is signed in
        assert (await client.get(f"{path}/checkers")).json()["answered"] is False
        answer = await client.post(f"{path}/checkers", json={"reader": "openai", "allowed": True})
        assert answer.status_code == 403
        assert (await client.get(f"{path}/checkers")).json()["answered"] is False
