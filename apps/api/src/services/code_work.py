"""`workshop.run` (ADR 0053): a task worked out with code in an AI company's own sandbox, and what came of it kept
in the bot's folder.

It goes to the company the bot already works with: its model's, or its backup model's. When that one has no sandbox,
another company whose key the organization (or the person asking) added can do it, through a tool of its own
(`workshop.run_at_openai`) that counts as sending something out, so a person is asked first (`offered`). Never the
server's own key when nobody chose that provider, and never another company for a bot on a custom server.

Every turn of it is paid. The budget is looked at before each one, with what the turns before it cost; one that was
never answered is counted by a guess on the high side, and the bot is told not to send it again."""

import asyncio
import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath

import httpx
from botdesk_plugin_sdk import NotDone, Retry, ToolContext, ToolResult
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import AppError
from src.core.secrets import SecretBox
from src.model_providers import ProviderError
from src.model_providers.sandboxes import SANDBOXES, Call, Given, NoMoney, Task, Work, may_pass, refuses_the_model
from src.models import Bot, ProviderCredential, Run
from src.plugins.workshop import COMPANIES, WORKSHOP_RUN, RunArgs, run_at
from src.services import document_text, file_service, pricing, provider_service, usage_service
from src.services.file_tools import FileTools, ToolFailed
from src.services.provider_service import ProviderAccess
from src.services.text_parts import part_of
from src.storage import StorageError

logger = logging.getLogger(__name__)

MB = 1024 * 1024
MOST_GIVEN_MB = 60  # all the files of one call together: they're in memory
ESTIMATE_USD = 0.25  # checked against the budget before it starts: a report from a workbook, on a middle model
CLEAN_UP_SECONDS = 15.0
LONGEST_SECONDS = 560.0  # all of it; the tool's own limit is later, and could say nothing about what it cost
_MOST_NAMED = 10
_NO_KEY = (
    "This bot can't run code: that takes an Anthropic or OpenAI key, which an owner or admin can add in Models & keys. "
    "Files can be made without one, with workshop.write."
)
_MAY_BE_PAID = (
    "The work may have been done there and paid for, but its answer never came. Don't send the same task again: tell "
    "the person, or give a smaller part of it."
)


async def _models_of(
    db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID, run_id: uuid.UUID, settings: Settings
) -> tuple[tuple[str, str], uuid.UUID | None]:
    """The bot's own model and its backup (`openai:gpt-6-luna`), and who asked."""
    model_id, backup_id, requester_id = (
        await db.execute(
            select(Bot.model_id, Bot.backup_model_id, Run.requester_id)
            .join(Run, Run.bot_id == Bot.id)
            .where(Run.id == run_id, Bot.id == bot_id, Bot.org_id == org_id)
        )
    ).one()
    return (model_id or settings.default_model_id or "", backup_id or ""), requester_id


def _kind(model_id: str) -> str:
    return model_id.partition(":")[0]


async def offered(db: AsyncSession, run: Run, settings: Settings) -> frozenset[str]:
    """Which of the tools that run code this run gets: `workshop.run` when a key of the bot's own company can do it,
    else one for each other company that can. None at all without a key."""
    chosen, requester_id = await _models_of(db, run.org_id, run.bot_id, run.id, settings)
    whose = or_(ProviderCredential.user_id.is_(None), ProviderCredential.user_id == requester_id)
    saved = set(
        await db.scalars(
            select(ProviderCredential.provider).where(
                ProviderCredential.org_id == run.org_id, ProviderCredential.provider.in_(SANDBOXES), whose
            )
        )
    )
    for kind in {_kind(each) for each in chosen} & set(SANDBOXES):
        if kind in saved or provider_service.env_connection(settings, kind) is not None:
            return frozenset({WORKSHOP_RUN})
    if _kind(chosen[0]).startswith("custom"):
        return frozenset()
    return frozenset(run_at(kind) for kind in saved)


class CodeWork:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, secrets: SecretBox, files: FileTools
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._secrets = secrets
        self._files = files
        self.transport: httpx.AsyncBaseTransport | None = None  # main.py's outbound network (tests)

    async def run(self, ctx: ToolContext, args: RunArgs, company: str = "") -> ToolResult:
        """`company`: another than the bot's own, that a person said yes to. Empty: its own, and only those."""
        wanted = _by_name(args.make)
        task = Task(args.task, await self._given(ctx, args), list(wanted), self._settings.file_max_mb * MB)
        problems: list[str] = []
        later = False
        ends = asyncio.get_running_loop().time() + LONGEST_SECONDS
        for access, models in await self._keys(ctx, problems, company):
            try:
                work = await self._work(ctx, access, models, task, ends)
            except ProviderError as error:  # nothing was paid for yet, so the next one may do it
                logger.info("Code with %s failed for bot %s: %s", access.kind, ctx.bot_id, error)
                problems.append(f"{access.name}: {str(error).rstrip('.')}.")
                later = later or may_pass(error)
                continue
            return await self._result(ctx, args, access, work, wanted)
        if problems:
            raise NotDone(
                f"The code couldn't be run. {' '.join(problems)}", retry=Retry.later() if later else Retry.never()
            )
        name = COMPANIES.get(company)
        raise NotDone(f"There's no {name} key here for this bot." if name else _NO_KEY, retry=Retry.never())

    async def _given(self, ctx: ToolContext, args: RunArgs) -> list[Given]:
        """The files to work on, from the bot's folder or the shared one."""
        given: list[Given] = []
        for path in dict.fromkeys(args.files):
            data = None
            for shared in (args.shared, not args.shared):
                try:
                    data = await self._files.stored(ctx, path=path, shared=shared)
                except AppError as error:
                    raise ToolFailed(error.message, retry=Retry.other_arguments("files")) from None
                if data is not None:
                    break
            if data is None:
                raise ToolFailed(
                    f"There's no file called {path} in your Files. List them to see what's there.",
                    retry=Retry.other_arguments("files"),
                )
            name = PurePosixPath(path).name
            if any(name == other.name for other in given):  # from another folder
                name = f"{len(given) + 1}-{name}"
            given.append(Given(name, data, file_service.content_type_of(path)))
        if sum(len(file.data) for file in given) > MOST_GIVEN_MB * MB:
            raise ToolFailed(
                f"Together those files are over {MOST_GIVEN_MB} MB. Give fewer at once.",
                retry=Retry.other_arguments("files"),
            )
        return given

    async def _keys(
        self, ctx: ToolContext, problems: list[str], company: str
    ) -> list[tuple[ProviderAccess, list[str]]]:
        """The keys to use, in order, each with the models to ask: the bot's own when it's that company's."""
        found = []
        async with self._sessionmaker() as db:
            chosen, requester_id = await _models_of(db, ctx.org_id, ctx.bot_id, ctx.run_id, self._settings)
            if company and _kind(chosen[0]).startswith("custom"):
                raise NotDone(
                    "This bot works on your organization's own server, so nothing of it goes to another company.",
                    retry=Retry.never(),
                )
            kinds = [company] if company else list(dict.fromkeys(_kind(each) for each in chosen))
            for kind in kinds:
                if kind not in SANDBOXES:
                    continue
                own = [each.partition(":")[2] for each in chosen if _kind(each) == kind]
                try:
                    access = await provider_service.connection_for(
                        db, ctx.org_id, kind, self._settings, self._secrets, requester_id=requester_id
                    )
                except ProviderError as error:
                    problems.append(f"{kind}: {str(error).rstrip('.')}.")
                    continue
                if access is not None and (own or access.source != "env"):
                    found.append((access, list(dict.fromkeys([*own, *SANDBOXES[kind].models]))))
        return found

    async def _work(
        self, ctx: ToolContext, access: ProviderAccess, models: Sequence[str], task: Task, ends: float
    ) -> Work:
        """Raises `ProviderError` when it went wrong before anything was paid for, so another company may do it."""
        sandbox = SANDBOXES[access.kind]
        for model in models:
            work, began = Work(), time.monotonic()
            ended = False

            async def may_go_on(work: Work = work, model: str = model, began: float = began) -> None:
                so_far = self._cost(access, model, work, time.monotonic() - began) if work.started else 0.0
                async with self._sessionmaker() as db:
                    budget = await usage_service.check_budget(
                        db, org_id=ctx.org_id, bot_id=ctx.bot_id, estimate_usd=so_far + ESTIMATE_USD, now=utcnow()
                    )
                if budget.stop:
                    raise NoMoney(budget.stop)

            try:
                await may_go_on()  # before the files go there
                async with (
                    asyncio.timeout_at(ends),
                    httpx.AsyncClient(transport=self.transport, follow_redirects=False) as http,
                ):
                    call = Call(http, access.api_key, sandbox.headers(access.api_key), may_go_on)
                    await sandbox.work(call, model, task, work)
                ended = True
                return work
            except NoMoney as error:
                raise NotDone(str(error), retry=Retry.never()) from None
            except (ProviderError, TimeoutError) as error:
                said = str(error).rstrip(".") if isinstance(error, ProviderError) else "it took too long"
                if work.waiting:
                    raise NotDone(f"{access.name}: {said}. {_MAY_BE_PAID}", retry=Retry.never()) from error
                if isinstance(error, TimeoutError) and not work.input_tokens:
                    raise NotDone(f"{access.name}: it took too long to begin.", retry=Retry.later()) from error
                if work.input_tokens:
                    raise NotDone(
                        f"The code couldn't be run to its end. {access.name}: {said}. What it did until then is paid "
                        "for, so tell the person before you try again.",
                        retry=Retry.never(),
                    ) from error
                assert isinstance(error, ProviderError)
                if model == models[-1] or not refuses_the_model(error):
                    raise
                logger.info("%s can't run code (%s), so another model does", model, error)
            finally:
                # Stop and the time limit end up here too: what was used is counted, and what we sent is deleted.
                seconds = time.monotonic() - began
                await asyncio.shield(self._settle(ctx, access, model, work, seconds, estimated=not ended))
        raise AssertionError("a company has at least one model")

    @staticmethod
    def _cost(access: ProviderAccess, model: str, work: Work, seconds: float) -> float:
        price = pricing.table_price(access.kind, model, at=utcnow())
        tokens = pricing.cost_usd(price, work.input_tokens, work.output_tokens) or 0.0
        return tokens + SANDBOXES[access.kind].price(seconds)

    async def _settle(
        self, ctx: ToolContext, access: ProviderAccess, model: str, work: Work, seconds: float, *, estimated: bool
    ) -> None:
        work.guess_the_rest()
        if work.started or work.input_tokens:
            await self._record(ctx, access, model, work, seconds, estimated=estimated)
        if not work.leftovers:
            return
        try:
            async with (
                asyncio.timeout(CLEAN_UP_SECONDS),
                httpx.AsyncClient(transport=self.transport, follow_redirects=False) as http,
            ):
                call = Call(http, access.api_key, SANDBOXES[access.kind].headers(access.api_key))
                await asyncio.gather(*(call.delete(url) for url in work.leftovers))
        except (TimeoutError, httpx.HTTPError) as error:  # they go by themselves within the hour
            logger.warning("Files of run %s are still at %s for now: %s", ctx.run_id, access.kind, error)

    async def _record(
        self, ctx: ToolContext, access: ProviderAccess, model: str, work: Work, seconds: float, *, estimated: bool
    ) -> None:
        priced = pricing.table_price(access.kind, model, at=utcnow()) is not None
        try:
            async with self._sessionmaker() as db:
                usage_service.record(
                    db,
                    org_id=ctx.org_id,
                    bot_id=ctx.bot_id,
                    run_id=ctx.run_id,
                    provider=access.provider_id,
                    model_id=f"{access.kind}:{model}",
                    input_tokens=work.input_tokens,
                    output_tokens=work.output_tokens,
                    cost_usd=self._cost(access, model, work, seconds),
                    estimated=estimated or not priced,
                )
                await db.commit()
        except Exception:  # what was made matters more than its bookkeeping
            logger.exception("Couldn't record the usage of code for run %s", ctx.run_id)

    async def _result(
        self, ctx: ToolContext, args: RunArgs, access: ProviderAccess, work: Work, wanted: Mapping[str, str]
    ) -> ToolResult:
        saved, left = await self._keep(ctx, args, work, wanted)
        answer, more = part_of(work.text.strip(), 0)
        if wanted and not saved:
            why = " ".join(left) or f"It didn't make {', '.join(wanted.values())}."
            if work.stopped:
                raise NotDone(f"{work.stopped} The task isn't finished. {why}", retry=Retry.never())
            if work.refused:
                raise NotDone("The AI that runs the code won't do this task.", retry=Retry.never())
            said = f" It said: {answer[:1_500]}" if answer else ""
            raise NotDone(f"{why}{said}", retry=Retry.other_arguments("task"))
        if not saved and not answer:
            if work.stopped:
                raise NotDone(f"{work.stopped} The task isn't finished.", retry=Retry.never())
            raise NotDone(
                "It ended without an answer. Say the task in smaller steps.", retry=Retry.other_arguments("task")
            )
        notes = [f"{work.stopped} So the task isn't finished.", *left] if work.stopped else [*left]
        missing = [path for path in wanted.values() if path not in {each["path"] for each in saved}]
        if missing and not left:
            notes.append(f"It didn't make {', '.join(missing)}.")
        if work.others:
            more_of_them = len(work.others) - _MOST_NAMED
            named = ", ".join(work.others[:_MOST_NAMED]) + (f" and {more_of_them} more" if more_of_them > 0 else "")
            notes.append(f"It also made {named}: not fetched, and gone now. Name in `make` what you want back.")
        if work.cut_short:
            notes.append("It was cut short, so check whether this is all of it.")
        if more:
            notes.append("Its answer was longer than this.")
        return {
            "answer": answer,
            "files": saved,
            "worked_out_by": access.name,
            **({"note": " ".join(notes)} if notes else {}),
        }

    async def _keep(
        self, ctx: ToolContext, args: RunArgs, work: Work, wanted: Mapping[str, str]
    ) -> tuple[list[ToolResult], list[str]]:
        """What was fetched, in the bot's folder. With why each of the others isn't there."""
        saved: list[ToolResult] = []
        left = [*work.left]
        for name, data in work.files.items():
            path = wanted.get(name.lower(), name)
            kind = file_service.content_type_of(path)
            if not await _opens(data, kind):
                left.append(f"{name} was made, but it doesn't open, so it wasn't kept.")
                continue
            try:
                saved.append(
                    await self._files.save_made(ctx, path=path, data=data, kind=kind, shared=args.shared, part=path)
                )
            except (ToolFailed, AppError, StorageError) as error:
                left.append(f"{name} couldn't be kept: {str(error).rstrip('.')}.")
        return saved, left


def _by_name(paths: Sequence[str]) -> dict[str, str]:
    """The path of each file to make, by its name alone: the sandbox has no folders of ours."""
    wanted: dict[str, str] = {}
    for path in paths:
        try:
            clean = file_service.clean_path(path)
        except AppError as error:
            raise ToolFailed(error.message, retry=Retry.other_arguments("make")) from None
        name = PurePosixPath(clean).name
        if not PurePosixPath(name).suffix:
            raise ToolFailed(
                f"{path} has no ending, which says what kind of file it is: report.xlsx, chart.png.",
                retry=Retry.other_arguments("make"),
            )
        if name.lower() in wanted:
            raise ToolFailed(f"Two files to make are both called {name}.", retry=Retry.other_arguments("make"))
        wanted[name.lower()] = clean
    return wanted


async def _opens(data: bytes, kind: str) -> bool:
    if not data:
        return False
    if document_text.opens_here(kind):
        return await document_text.contents_of(data, kind) is not None
    return True
