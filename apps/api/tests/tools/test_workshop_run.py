"""`workshop.run` (ADR 0053): what's sent to the AI company's sandbox, what comes back into the bot's Files, what it
costs, and what's left there after it, also when it goes wrong or is stopped."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import NotDone, Retry
from pydantic import SecretStr
from sqlalchemy import select

from src.model_providers import sandboxes
from src.model_providers.sandboxes import SANDBOXES
from src.models import Bot, Run, ToolExecution, UsageRecord
from src.office import xlsx
from src.plugins.workshop import RUN_TIMEOUT_SECONDS
from src.runtime import toolset
from src.runtime.policy import decide
from src.services import code_work, document_text, made_files, usage_service
from tests.conftest import TEST_SETTINGS
from tests.support.bot_at_work import BotAtWork, a_bot_at_work
from tests.support.sandbox_fake import ANTHROPIC, OPENAI, FakeAnthropic, FakeOpenAI, FakeSandbox, refusal

HOSTS = {"anthropic": ANTHROPIC, "openai": OPENAI}
BOOK = xlsx.make([xlsx.Sheet("Sales", [["Month", "Sales"], ["Jan", 1200], ["Feb", 1350]])]).data
CSV = b"Month,Sales\nJan,1200\nFeb,1350\n"


@asynccontextmanager
async def _a_bot(
    model: str, *, backup: str = "", keys: tuple[str, ...] = (), **settings: Any
) -> AsyncIterator[BotAtWork]:
    """A bot on `model`, on a server that lends the keys of these companies, with `sales.csv` in its Files."""
    lent = {f"{kind}_api_key": SecretStr(f"test-{kind}-key-not-real-1234") for kind in keys}
    update = {**lent, "lend_server_keys": True, **settings}
    async with a_bot_at_work("Analyst", TEST_SETTINGS.model_copy(update=update)) as work:
        body = {"modelId": model, "backupModelId": backup}
        assert (await work.client.patch(f"{work.org}/bots/{work.bot['id']}", json=body)).status_code == 200
        await work.call("files.save", path="data/sales.csv", text=CSV.decode())
        work.providers.requests.clear()
        yield work


async def _usage(work: BotAtWork) -> list[UsageRecord]:
    async with work.app.state.sessionmaker() as db:
        return list(await db.scalars(select(UsageRecord)))


async def _spent(work: BotAtWork, usd: float) -> None:
    async with work.app.state.sessionmaker() as db:
        usage_service.record(
            db,
            org_id=work.ctx.org_id,
            bot_id=work.ctx.bot_id,
            run_id=None,
            provider="openai",
            model_id="openai:x",
            input_tokens=1,
            output_tokens=1,
            cost_usd=usd,
        )
        await db.commit()


async def _file(work: BotAtWork, path: str) -> bytes | None:
    stored: bytes | None = await work.app.state.runs.files.stored(work.ctx, path=path, shared=False)
    return stored


async def test_claude_works_on_the_files_and_what_it_makes_is_kept() -> None:
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        claude = FakeAnthropic({"Report.xlsx": BOOK, "scratch.txt": b"notes"})
        work.providers.answer(ANTHROPIC, handler=claude)
        args: dict[str, Any] = {"task": "Total the sales.", "files": ["data/sales.csv"], "make": ["out/report.xlsx"]}
        done = await work.call("workshop.run", call_id="one", **args)

        assert claude.given == {"sales.csv": CSV}
        [asked] = claude.asked
        assert asked["model"] == "claude-opus-5-6"  # the bot's own
        assert asked["tools"] == [{"type": "code_execution_20250825", "name": "code_execution"}]
        assert asked["container"]["skills"] == [{"type": "anthropic", "skill_id": "xlsx", "version": "latest"}]
        assert {"type": "container_upload", "file_id": "file_001"} in asked["messages"][0]["content"]
        assert "report.xlsx" in asked["system"] and "$OUTPUT_DIR" in asked["system"]

        assert (done["answer"], done["worked_out_by"]) == ("The total is 2,550.", "Anthropic")
        [made] = done["files"]  # what wasn't asked for stays out
        assert made["path"] == "out/report.xlsx" and await _file(work, "out/report.xlsx") == BOOK
        assert sorted(claude.deleted) == ["Report.xlsx", "sales.csv", "scratch.txt"]  # nothing is left there

        [used] = await _usage(work)
        assert (used.model_id, used.input_tokens, used.output_tokens) == ("anthropic:claude-opus-5-6", 2_000, 500)
        assert used.cost_usd is not None and float(used.cost_usd) > SANDBOXES["anthropic"].price(0) > 0.004

        tool = work.app.state.runs.registry.get("workshop.run").spec
        ctx = work.as_call("one")
        assert (await tool.confirm(tool.args_model(**args), done, ctx)).confirmed
        assert (await tool.undo(tool.args_model(**args), done, ctx)).undone
        assert await _file(work, "out/report.xlsx") is None


async def test_a_long_task_goes_on_after_a_pause_in_the_same_sandbox() -> None:
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        claude = FakeAnthropic({"a.csv": b"early"}, {}, {"a.csv": b"late", "b.csv": b"b"}, text="In a.csv and b.csv.")
        work.providers.answer(ANTHROPIC, handler=claude)
        await work.call("files.save", path="b.csv", text="before")
        done = await work.call("workshop.run", call_id="two", task="Split it.")
        assert [each["path"] for each in done["files"]] == ["a.csv", "b.csv"]  # none were asked for: those it names
        assert await _file(work, "a.csv") == b"late"
        first, second, third = claude.asked
        assert "container" not in first
        assert second["container"] == third["container"] == {"id": "container_1"}
        assert [message["role"] for message in third["messages"]] == ["user", "assistant", "assistant"]
        assert (await _usage(work))[0].input_tokens == 6_000

        tool = work.app.state.runs.registry.get("workshop.run").spec
        assert (await tool.confirm(None, done, work.ctx)).detail == "BotDesk read all 2 files back, and they open."
        assert (await tool.undo(None, done, work.as_call("two"))).detail == "All 2 files are back the way they were."
        assert (await _file(work, "a.csv"), await _file(work, "b.csv")) == (None, b"before")


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
async def test_a_sandbox_that_is_gone_is_replaced_once(kind: str) -> None:
    async with _a_bot(f"{kind}:any-model", keys=(kind,)) as work:
        fake: FakeSandbox = FakeAnthropic({}, {"a.csv": b"a"}) if kind == "anthropic" else FakeOpenAI({"a.csv": b"a"})
        gone_at = 2 if kind == "anthropic" else 1

        async def gone(turn: int) -> httpx.Response | None:
            return refusal(400, "invalid_request_error", "Container is expired.") if turn == gone_at else None

        fake.before = gone
        work.providers.answer(HOSTS[kind], handler=fake)
        done = await work.call("workshop.run", task="Make a.csv", make=["a.csv"])
        assert [each["path"] for each in done["files"]] == ["a.csv"]
        if isinstance(fake, FakeOpenAI):
            assert fake.containers == 2 and fake.deleted == ["cntr_1", "cntr_2"]


async def test_openai_works_in_a_container_that_is_deleted_after() -> None:
    async with _a_bot("openai:gpt-6.3-astra", keys=("openai",)) as work:
        openai = FakeOpenAI({"chart.png": b"\x89PNG not really", "report.xlsx": BOOK})
        work.providers.answer(OPENAI, handler=openai)
        done = await work.call("workshop.run", task="Chart it.", files=["data/sales.csv"], make=["report.xlsx"])
        assert openai.given == {"sales.csv": CSV} and openai.deleted == ["cntr_1"]
        [asked] = openai.asked
        assert asked["tools"] == [{"type": "code_interpreter", "container": "cntr_1"}]
        assert (asked["model"], asked["store"]) == ("gpt-6.3-astra", False)
        assert [each["path"] for each in done["files"]] == ["report.xlsx"] and done["answer"] == "The total is 2,550."
        [used] = await _usage(work)
        assert used.cost_usd is not None and float(used.cost_usd) == pytest.approx(0.0075 + 0.016 + 0.02)


@pytest.mark.parametrize("breaks", [AttributeError("no such part"), TimeoutError()])
async def test_a_file_that_breaks_its_reader_doesnt_take_the_others_along(
    monkeypatch: pytest.MonkeyPatch, breaks: Exception
) -> None:
    def reader(_data: bytes) -> int:
        raise breaks

    monkeypatch.setattr(document_text, "_pages_of", reader)
    async with _a_bot("openai:gpt-6-luna", keys=("openai",)) as work:
        work.providers.answer(OPENAI, handler=FakeOpenAI({"odd.pdf": b"%PDF-1.7", "good.csv": b"a,b"}))
        done = await work.call("workshop.run", task="Make two.", make=["odd.pdf", "good.csv"])
        assert [each["path"] for each in done["files"]] == ["good.csv"]
        assert "odd.pdf was made, but it doesn't open" in done["note"]


async def test_a_file_too_big_or_damaged_isnt_kept_and_the_bot_is_told() -> None:
    async with _a_bot("openai:gpt-6-luna", keys=("openai",), file_max_mb=1) as work:
        openai = FakeOpenAI({"big.csv": b"x" * 1_100_000, "bad.xlsx": b"not a zip", "good.csv": b"a,b"})
        work.providers.answer(OPENAI, handler=openai)
        done = await work.call("workshop.run", task="Make three.", make=["big.csv", "bad.xlsx", "good.csv"])
        assert [each["path"] for each in done["files"]] == ["good.csv"]
        assert "big.csv is too big" in done["note"] and "bad.xlsx was made, but it doesn't open" in done["note"]
        assert not any("/file_001/content" in str(request.url) for request in work.providers.requests)

        openai.makes = [{"bad.xlsx": b"not a zip"}]
        with pytest.raises(NotDone, match=r"doesn't open.*It said: The total"):
            await work.call("workshop.run", task="Make it.", make=["bad.xlsx"])


async def test_no_credit_at_one_company_goes_on_with_the_backups() -> None:
    async with _a_bot("anthropic:claude-opus-5-6", backup="openai:gpt-6-luna", keys=("anthropic", "openai")) as work:
        no_credit = refusal(400, "invalid_request_error", "Your credit balance is too low to access the API.")
        work.providers.answer(ANTHROPIC, handler=lambda _request: no_credit)
        work.providers.answer(OPENAI, handler=FakeOpenAI())
        assert (await work.call("workshop.run", task="Add it up."))["worked_out_by"] == "OpenAI"
        work.providers.answer(
            OPENAI, handler=lambda _request: refusal(429, "insufficient_quota", "Too much.", "credit_balance_exhausted")
        )
        with pytest.raises(NotDone, match=r"Anthropic: 400: Your credit balance is too low.*OpenAI: 429") as told:
            await work.call("workshop.run", task="Add it up.")
        assert told.value.retry == Retry.never()  # waiting buys no credit


async def test_a_key_that_may_only_chat_isnt_called_wrong() -> None:
    async with _a_bot("gemini:gemini-3.5-flash", keys=("gemini",)) as work:
        work.providers.answer(OPENAI, {"data": [{"id": "gpt-6-luna"}]})
        saved = await work.client.put(f"{work.org}/providers/openai", json={"apiKey": "test-openai-key-not-real-1234"})
        assert saved.status_code == 200, saved.text
        before = (await work.client.get(f"{work.org}/providers")).json()
        work.providers.answer(
            OPENAI, handler=lambda _request: refusal(401, "invalid_request_error", "Missing scopes: api.containers")
        )
        with pytest.raises(NotDone, match="its key isn't allowed to run code there"):
            await work.call("workshop.run_at_openai", task="Add it up.")
        assert (await work.client.get(f"{work.org}/providers")).json() == before


async def test_a_model_that_cant_run_code_is_replaced_by_one_that_can() -> None:
    async with _a_bot("anthropic:claude-old", keys=("anthropic",)) as work:
        claude = FakeAnthropic()

        async def only_newer(turn: int) -> httpx.Response | None:
            return refusal(400, "invalid_request_error", "claude-old doesn't support this tool") if turn == 1 else None

        claude.before = only_newer
        work.providers.answer(ANTHROPIC, handler=claude)
        await work.call("workshop.run", task="Add it up.")
        assert [asked["model"] for asked in claude.asked] == ["claude-old", "claude-sonnet-5-6"]
        assert [used.model_id for used in await _usage(work)] == ["anthropic:claude-sonnet-5-6"]


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
async def test_stop_in_the_middle_counts_what_was_used_and_leaves_nothing_there(kind: str) -> None:
    async with _a_bot(f"{kind}:any-model", keys=(kind,)) as work:
        fake: FakeSandbox = FakeAnthropic() if kind == "anthropic" else FakeOpenAI()
        working = asyncio.Event()

        async def for_ever(_turn: int) -> httpx.Response | None:
            working.set()
            await asyncio.Event().wait()
            return None

        fake.before = for_ever
        work.providers.answer(HOSTS[kind], handler=fake)
        call = asyncio.create_task(work.call("workshop.run", task="Add it up.", files=["data/sales.csv"]))
        await asyncio.wait_for(working.wait(), 5)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        assert fake.deleted == (["sales.csv"] if kind == "anthropic" else ["cntr_1"])
        [used] = await _usage(work)
        assert used.estimated and used.cost_usd is not None
        assert float(used.cost_usd) == pytest.approx(SANDBOXES[kind].price(0), rel=0.01)


async def test_its_offered_only_with_a_key_that_can_do_it() -> None:
    async def offered(work: BotAtWork) -> set[str]:
        runs = work.app.state.runs
        async with runs.sessionmaker() as db:
            tools = await toolset.load(db, runs.registry, work.ctx.run_id, settings=runs.settings)
        assert tools.get("workshop.write") is not None  # always
        return {tool.name for tool in tools.tools() if tool.name.startswith("workshop.run")}

    async def add_key(work: BotAtWork, kind: str) -> None:
        work.providers.answer(HOSTS[kind], {"data": [{"id": "gpt-6-luna"}]})
        body = {"apiKey": f"test-{kind}-key-not-real-1234"}
        assert (await work.client.put(f"{work.org}/providers/{kind}", json=body)).status_code == 200

    async with _a_bot("gemini:gemini-3.5-flash", keys=("gemini", "openai")) as work:
        assert await offered(work) == set()  # nobody chose to spend the server's OpenAI key
        with pytest.raises(NotDone, match="takes an Anthropic or OpenAI key"):
            await work.call("workshop.run", task="Add it up.")
        with pytest.raises(NotDone, match="no OpenAI key"):
            await work.call("workshop.run_at_openai", task="Add it up.")
        await add_key(work, "openai")
        assert await offered(work) == {"workshop.run_at_openai"}  # another company than its own: it's in the name

        async with work.app.state.sessionmaker() as db:  # never another company for a bot on a custom server
            bot = await db.get(Bot, work.ctx.bot_id)
            bot.model_id = f"custom-{uuid.uuid4()}:llama3.2"
            await db.commit()
        assert await offered(work) == set()
        with pytest.raises(NotDone, match="own server"):
            await work.call("workshop.run_at_openai", task="Add it up.")
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        await add_key(work, "openai")
        assert await offered(work) == {"workshop.run"}


async def test_files_go_to_another_company_only_through_the_tool_that_asks() -> None:
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        work.providers.answer(OPENAI, {"data": [{"id": "gpt-6-luna"}]})
        body = {"apiKey": "test-openai-key-not-real-1234"}
        await work.client.put(f"{work.org}/providers/openai", json=body)
        work.providers.requests.clear()
        no_credit = refusal(400, "invalid_request_error", "Your credit balance is too low to access the API.")
        work.providers.answer(ANTHROPIC, handler=lambda _request: no_credit)
        openai = FakeOpenAI()
        work.providers.answer(OPENAI, handler=openai)
        with pytest.raises(NotDone, match="credit balance"):
            await work.call("workshop.run", task="Add it up.", files=["data/sales.csv"])
        assert work.providers.calls_to(OPENAI) == 0

        done = await work.call("workshop.run_at_openai", task="Add it up.", files=["data/sales.csv"])
        assert done["worked_out_by"] == "OpenAI" and openai.given == {"sales.csv": CSV}

        spec = work.app.state.runs.registry.get("workshop.run_at_openai").spec
        card = spec.summary(spec.args_model(task="Add it up.", files=["data/sales.csv"]))
        assert card == "Send data/sales.csv to OpenAI and work it out there with code: Add it up."
        asks = [decide(level, spec.risk, tainted=tainted).decision for level, tainted in ASKS_FIRST]
        assert asks == ["deny", "ask", "auto", "ask"]


ASKS_FIRST: list[tuple[Any, bool]] = [
    ("read-only", False),
    ("ask-before-acting", False),
    ("autonomous", False),
    ("autonomous", True),
]


async def test_a_bot_out_of_budget_doesnt_start() -> None:
    async with _a_bot("openai:gpt-6-luna", keys=("openai",)) as work:
        body = {"monthlyBudgetUsd": 1}
        assert (await work.client.patch(f"{work.org}/bots/{work.bot['id']}", json=body)).status_code == 200
        await _spent(work, 0.9)  # what's left is less than such a task may cost
        work.providers.answer(OPENAI, handler=FakeOpenAI())
        with pytest.raises(NotDone, match="budget"):
            await work.call("workshop.run", task="Add it up.")
        assert work.providers.calls_to(OPENAI) == 0


@pytest.mark.parametrize(("make", "ends"), [(["a.csv"], "kept"), ([], "refused")])
async def test_the_budget_is_checked_before_every_turn(make: list[str], ends: str) -> None:
    """A long task is several paid calls. What the first ones cost isn't in the books yet."""
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        assert (
            await work.client.patch(f"{work.org}/bots/{work.bot['id']}", json={"monthlyBudgetUsd": 1})
        ).status_code == 200
        await _spent(work, 0.72)  # room for two turns of 2 cents, with the 25 a task may cost
        claude = FakeAnthropic({"a.csv": b"early"}, {}, {}, {}, {}, {"a.csv": b"late"})
        work.providers.answer(ANTHROPIC, handler=claude)
        if ends == "kept":
            done = await work.call("workshop.run", task="Split it.", make=make)
            assert await _file(work, "a.csv") == b"early"
            assert "budget" in done["note"] and "isn't finished" in done["note"]
        else:
            with pytest.raises(NotDone, match="budget"):
                await work.call("workshop.run", task="Split it.", make=make)
        assert len(claude.asked) == 2
        assert [used.input_tokens for used in await _usage(work) if used.model_id != "openai:x"] == [4_000]


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
async def test_a_turn_that_is_never_answered_is_counted_and_not_sent_again(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _Clock()
    monkeypatch.setattr(sandboxes, "monotonic", clock)
    model, backup = ("claude-opus-5-6", "openai:gpt-6-luna") if kind == "anthropic" else ("gpt-6.2-sol", "")
    async with _a_bot(f"{kind}:{model}", backup=backup, keys=("anthropic", "openai")) as work:
        fake: FakeSandbox = FakeAnthropic({}, {}) if kind == "anthropic" else FakeOpenAI()
        last = 2 if kind == "anthropic" else 1

        async def silence(turn: int) -> httpx.Response | None:
            if turn < last:
                return None
            clock.now += 120
            raise httpx.ReadTimeout("no answer")

        fake.before = silence
        work.providers.answer(HOSTS[kind], handler=fake)
        with pytest.raises(NotDone, match=r"may have been done.*paid for") as told:
            await work.call("workshop.run", task="Add it up.", files=["data/sales.csv"])
        assert told.value.retry == Retry.never()
        assert len(fake.asked) == last and (kind == "openai" or work.providers.calls_to(OPENAI) == 0)
        [used] = await _usage(work)
        assert used.estimated and used.model_id == f"{kind}:{model}"
        assert used.output_tokens >= 120 * 60 and used.input_tokens > used.output_tokens
        assert used.cost_usd is not None and float(used.cost_usd) > 0.1


async def test_a_company_we_never_reached_costs_nothing_and_the_backup_does_it() -> None:
    async with _a_bot("anthropic:claude-opus-5-6", backup="openai:gpt-6-luna", keys=("anthropic", "openai")) as work:

        def unreachable(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route")

        work.providers.answer(ANTHROPIC, handler=unreachable)
        work.providers.answer(OPENAI, handler=FakeOpenAI())
        assert (await work.call("workshop.run", task="Add it up."))["worked_out_by"] == "OpenAI"
        assert [used.model_id for used in await _usage(work)] == ["openai:gpt-6-luna"]
        work.providers.answer(OPENAI, handler=unreachable)
        with pytest.raises(NotDone) as told:
            await work.call("workshop.run", task="Add it up.")
        assert told.value.retry == Retry.later()


async def test_it_ends_by_itself_before_its_time_is_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tool's own limit would cut it off without a word about what it may have cost."""
    assert code_work.LONGEST_SECONDS + 2 * code_work.CLEAN_UP_SECONDS <= RUN_TIMEOUT_SECONDS
    monkeypatch.setattr(code_work, "LONGEST_SECONDS", 1.0)
    async with _a_bot("anthropic:claude-opus-5-6", keys=("anthropic",)) as work:
        claude = FakeAnthropic()

        async def for_ever(_turn: int) -> httpx.Response | None:
            await asyncio.Event().wait()
            return None

        claude.before = for_ever
        work.providers.answer(ANTHROPIC, handler=claude)
        with pytest.raises(NotDone, match=r"may have been done.*paid for") as told:
            await work.call("workshop.run", task="Add it up.", files=["data/sales.csv"])
        assert told.value.retry == Retry.never() and claude.deleted == ["sales.csv"]
        assert [used.estimated for used in await _usage(work)] == [True]


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
async def test_only_what_was_asked_for_or_is_named_is_fetched(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    makes = {"data.csv": b"123456", "Sum.csv": b"123456", "cache.bin": b"x" * 100}

    def fetched(work: BotAtWork) -> int:
        count = sum(str(request.url).endswith("/content") for request in work.providers.requests)
        work.providers.requests.clear()
        return count

    async with _a_bot(f"{kind}:any-model", keys=(kind,)) as work:
        fake: Any = FakeAnthropic if kind == "anthropic" else FakeOpenAI
        work.providers.answer(HOSTS[kind], handler=fake(makes, text="It's in `sum.csv`, from metadata.csv."))
        done = await work.call("workshop.run", task="Add it up.")
        assert [each["path"] for each in done["files"]] == ["Sum.csv"] and fetched(work) == 1
        assert "data.csv, cache.bin" in done["note"] and "`make`" in done["note"]

        monkeypatch.setattr(sandboxes, "MOST_FETCHED", 10)
        work.providers.answer(HOSTS[kind], handler=fake(makes))
        done = await work.call("workshop.run", task="Add it up.", make=["data.csv", "sum.csv"])
        assert [each["path"] for each in done["files"]] == ["data.csv"] and fetched(work) == 1
        assert "sum.csv wasn't fetched" in done["note"]


@pytest.mark.parametrize(
    ("args", "says"),
    [
        ({"files": ["gone.csv"]}, r"no file called gone\.csv"),
        ({"make": ["report"]}, "no ending"),
        ({"make": ["a/x.csv", "b/X.csv"]}, "both called"),
        ({"make": ["../x.csv"]}, "."),
    ],
)
async def test_a_call_that_cant_work_says_so_before_anything_is_sent(args: dict[str, Any], says: str) -> None:
    async with _a_bot("openai:gpt-6-luna", keys=("openai",)) as work:
        with pytest.raises(NotDone, match=says):
            await work.call("workshop.run", task="Add it up.", **args)
        assert work.providers.requests == []


async def test_its_files_stand_with_the_reply() -> None:
    async with _a_bot("openai:gpt-6-luna", keys=("openai",)) as work:
        work.providers.answer(OPENAI, handler=FakeOpenAI({"a.csv": b"a", "b.csv": b"b"}))
        done = await work.call("workshop.run", task="Split it.", make=["a.csv", "b.csv"])
        async with work.app.state.sessionmaker() as db:
            run = await db.get(Run, work.ctx.run_id)
            db.add(
                ToolExecution(
                    org_id=run.org_id,
                    run_id=run.id,
                    tool_call_id="call-9",
                    tool_name="workshop.run",
                    args={},
                    args_hash="0" * 64,
                    result=done,
                    status="succeeded",
                )
            )
            await db.commit()
            assert [card["path"] for card in await made_files.cards(db, run)] == ["a.csv", "b.csv"]
