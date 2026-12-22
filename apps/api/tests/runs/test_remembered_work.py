"""A bot remembers its work (`work_digest`), in real runs on SQLite: what its tools found is there in the
next message, as data, with its taint, and only for the bot that did it."""

from langchain_core.messages import AIMessage, HumanMessage

from src.runtime.compaction import compact
from src.runtime.prompt import HistoryLine, build_prompt
from src.runtime.work_digest import OPEN, Call, digest
from tests.tools.test_given_addresses import Web, search, web

__all__ = ["web"]  # the fixture


async def test_the_next_message_reads_what_the_tools_found(web: Web) -> None:
    web.net.results["invoice Acme"] = [{"id": "inv-4471", "title": "Invoice 4471", "url": "https://acme.example/4471"}]
    await web.send("Find the Acme invoice", search("invoice Acme"))
    run = await web.send("Send that to Sara")

    prompt = web.model.prompts[-1]
    (work,) = [m for m in prompt if isinstance(m, HumanMessage) and m.text.startswith(OPEN)]
    assert "net.search" in work.text and "inv-4471" in work.text and "https://acme.example/4471" in work.text
    assert '<untrusted-content source="net.search">' in work.text
    reply = prompt[prompt.index(work) + 1]  # right before the reply it belongs to
    assert isinstance(reply, AIMessage) and reply.text == "Done."
    assert run.tainted  # what it reads came from outside, one message later too


async def test_people_never_see_the_digest(web: Web) -> None:
    web.net.results["x"] = [{"id": "inv-4471"}]
    await web.send("Look", search("x"))
    listed = await web.client.get(f"{web.chat}/messages")
    assert "inv-4471" not in listed.text and '"work"' not in listed.text


async def test_a_reply_without_tools_has_none(web: Web) -> None:
    await web.send("Hi")
    await web.send("Hi again")
    assert not any(m.text.startswith(OPEN) for m in web.model.prompts[-1])


def _reply(number: int) -> HistoryLine:
    found = {"items": [{"id": f"r{number}-{i}", "text": "words " * 30} for i in range(12)]}
    work = digest([Call(tool="crm.search", args={"q": str(number)}, status="succeeded", result=found)])
    return HistoryLine(from_this_bot=True, text=f"Reply {number}", work=work)


def test_the_newest_replies_keep_more_of_their_work_than_older_ones() -> None:
    history = [_reply(number) for number in range(5)]
    prompt = build_prompt(bot_name="Sam", instructions="", memories=[], history=history)
    sizes = [len(m.text) for m in prompt if m.text.startswith(OPEN)]
    assert len(sizes) == 5
    assert max(sizes[:3]) < min(sizes[3:]) / 2


def test_a_request_too_big_for_the_model_leaves_the_digests_out() -> None:
    prompt = build_prompt(bot_name="Sam", instructions="", memories=[], history=[_reply(1), _reply(2)])
    assert any(m.text.startswith(OPEN) for m in compact(prompt))
    tight = compact(prompt, tight=True)
    assert not any(m.text.startswith(OPEN) for m in tight)
    assert [m.text for m in tight if isinstance(m, AIMessage)] == ["Reply 1", "Reply 2"]


def test_another_bots_reply_carries_no_digest_of_ours() -> None:
    line = HistoryLine(from_this_bot=False, text="Hi", author_type="bot", author="Ana (@ana)", work=_reply(1).work)
    prompt = build_prompt(bot_name="Sam", instructions="", memories=[], history=[line])
    assert not any(m.text.startswith(OPEN) for m in prompt)
