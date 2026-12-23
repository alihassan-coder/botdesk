"""Who may read bots' work to check it (ADR 0041 §2): the question, the answer, and taking it back."""

import httpx

from tests.account.test_member_keys import _team
from tests.account.test_members import _sign_in
from tests.checking.test_check_step import SAVE, Office
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client
from tests.usage.test_providers import OPENAI_KEY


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
    gone = {"reader": "groq", "name": None, "model": None, "company": "Groq", "allowed": True}
    assert found == [{**gone, "onMembersKeys": False}]


async def _nobody(*_: object) -> list[object]:
    return []


async def test_only_companies_botdesk_can_name_are_answered(office: Office) -> None:
    for reader in ("everyone", "openrouter/everyone", "openai/x", "/openai", "mistral"):
        assert await _answer(office, reader, True) == 400, reader
    assert not await _answered(office)


async def test_a_key_a_member_added_for_themselves_is_said_to_everyone_the_same_and_never_whose(
    providers: FakeProviders,
) -> None:
    """Sara's own OpenAI key checks work Sara asks for: nobody may read "nobody looks", nor that it's hers."""
    async with api_client(TEST_SETTINGS, providers) as (_, client):
        path, _, _ = await _team(client)
        models = {"data": [{"id": "gpt-6.2-sol", "object": "model"}]}
        providers.answer("api.openai.com", handler=lambda _: httpx.Response(200, json=models))
        assert (await client.put(f"{path}/me/providers/openai", json={"apiKey": OPENAI_KEY})).status_code == 200
        sara_sees = (await client.get(f"{path}/checkers")).json()
        await _sign_in(client, "ali@acme.dev")
        ali_sees = (await client.get(f"{path}/checkers")).json()
        found = {"reader": "openai", "name": "GPT", "model": None, "company": "OpenAI", "allowed": False}
        assert sara_sees == ali_sees == {"answered": False, "checkers": [{**found, "onMembersKeys": True}]}

        assert (await client.put(f"{path}/providers/openai", json={"apiKey": OPENAI_KEY})).status_code == 200
        (shared,) = (await client.get(f"{path}/checkers")).json()["checkers"]
        assert shared["model"] and not shared["onMembersKeys"]  # now it looks at everyone's


async def test_members_see_who_may_check_but_only_owners_and_admins_answer() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (_, client):
        path, _, _ = await _team(client)  # Sara, a member, is signed in
        assert (await client.get(f"{path}/checkers")).json()["answered"] is False
        answer = await client.post(f"{path}/checkers", json={"reader": "openai", "allowed": True})
        assert answer.status_code == 403
        assert (await client.get(f"{path}/checkers")).json()["answered"] is False
