"""`workshop.run` (ADR 0053): a task worked out with code in an AI company's own sandbox, and what came of it kept
in the bot's folder.

It goes to a company the organization already chose, like a web search (`web_tools`): the bot's own provider, its
backup model's, then another one whose key the organization (or the person asking) added. Never the server's own
key when nobody chose that provider, and never another company for a bot on a custom server."""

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
from src.model_providers.sandboxes import SANDBOXES, Call, Given, Task, Work, may_pass, refuses_the_model
from src.models import Bot, ProviderCredential, Run
from src.plugins.workshop import RunArgs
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
_NO_KEY = (
    "This bot can't run code: that takes an Anthropic or OpenAI key, which an owner or admin can add in Models & keys. "
    "Files can be made without one, with workshop.write."
)


async def companies(
    db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID, run_id: uuid.UUID, settings: Settings
) -> tuple[list[str], tuple[str, str], uuid.UUID | None]:
    """The providers to ask for this bot, in order; its own model and its backup; and who asked."""
    model_id, backup_id, requester_id = (
        await db.execute(
            select(Bot.model_id, Bot.backup_model_id, Run.requester_id)
            .join(Run, Run.bot_id == Bot.id)
            .where(Run.id == run_id, Bot.id == bot_id, Bot.org_id == org_id)
        )
    ).one()
    chosen = (model_id or settings.default_model_id or "", backup_id or "")
    kinds = [each.partition(":")[0] for each in chosen]
    others = [] if kinds[0].startswith("custom") else list(SANDBOXES)
    return [kind for kind in dict.fromkeys([*kinds, *others]) if kind in SANDBOXES], chosen, requester_id


async def is_there_one(db: AsyncSession, run: Run, settings: Settings) -> bool:
    """Whether a key here can do it: `workshop.run` is only offered then."""
    kinds, chosen, requester_id = await companies(db, run.org_id, run.bot_id, run.id, settings)
    own = {each.partition(":")[0] for each in chosen}
    if any(kind in own and provider_service.env_connection(settings, kind) is not None for kind in kinds):
        return True
    whose = or_(ProviderCredential.user_id.is_(None), ProviderCredential.user_id == requester_id)
    saved = select(ProviderCredential.id).where(
        ProviderCredential.org_id == run.org_id, ProviderCredential.provider.in_(kinds), whose
    )
    return await db.scalar(saved.limit(1)) is not None


class CodeWork:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, secrets: SecretBox, files: FileTools
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._secrets = secrets
        self._files = files
        self.transport: httpx.AsyncBaseTransport | None = None  # main.py's outbound network (tests)

    async def run(self, ctx: ToolContext, args: RunArgs) -> ToolResult:
        wanted = _by_name(args.make)
        task = Task(args.task, await self._given(ctx, args), list(wanted), self._settings.file_max_mb * MB)
        problems: list[str] = []
        later = False
        for access, models in await self._keys(ctx, problems):
            try:
                work = await self._work(ctx, access, models, task)
            except ProviderError as error:
                logger.info("Code with %s failed for bot %s: %s", access.kind, ctx.bot_id, error)
                problems.append(f"{access.name}: {str(error).rstrip('.')}.")
                later = later or may_pass(error)
                if error.status is None:
                    break  # it may well have worked on it: twice would cost twice, and take too long
                continue
            return await self._result(ctx, args, access, work, wanted)
        if problems:
            raise NotDone(
                f"The code couldn't be run. {' '.join(problems)}", retry=Retry.later() if later else Retry.never()
            )
        raise NotDone(_NO_KEY, retry=Retry.never())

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

    async def _keys(self, ctx: ToolContext, problems: list[str]) -> list[tuple[ProviderAccess, list[str]]]:
        """The keys to use, in order, each with the models to ask: the bot's own when it's that company's."""
        found = []
        async with self._sessionmaker() as db:
            kinds, chosen, requester_id = await companies(db, ctx.org_id, ctx.bot_id, ctx.run_id, self._settings)
            for kind in kinds:
                own = [each.partition(":")[2] for each in chosen if each.partition(":")[0] == kind]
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

    async def _work(self, ctx: ToolContext, access: ProviderAccess, models: Sequence[str], task: Task) -> Work:
        async with self._sessionmaker() as db:
            budget = await usage_service.check_budget(
                db, org_id=ctx.org_id, bot_id=ctx.bot_id, estimate_usd=ESTIMATE_USD, now=utcnow()
            )
        if budget.stop:
            raise NotDone(budget.stop, retry=Retry.never())
        for model in models:
            work, began = Work(), time.monotonic()
            ended = False
            try:
                async with httpx.AsyncClient(transport=self.transport, follow_redirects=False) as http:
                    call = Call(http, access.api_key, SANDBOXES[access.kind].headers(access.api_key))
                    await SANDBOXES[access.kind].work(call, model, task, work)
                ended = True
                return work
            except ProviderError as error:
                if model == models[-1] or work.input_tokens or not refuses_the_model(error):
                    raise
                logger.info("%s can't run code (%s), so another model does", model, error)
            finally:
                # Stop and the time limit end up here too: what was used is counted, and what we sent is deleted.
                seconds = time.monotonic() - began
                await asyncio.shield(self._settle(ctx, access, model, work, seconds, estimated=not ended))
        raise AssertionError("a company has at least one model")

    async def _settle(
        self, ctx: ToolContext, access: ProviderAccess, model: str, work: Work, seconds: float, *, estimated: bool
    ) -> None:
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
        price = pricing.table_price(access.kind, model, at=utcnow())
        cost = pricing.cost_usd(price, work.input_tokens, work.output_tokens) or 0.0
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
                    cost_usd=cost + SANDBOXES[access.kind].price(seconds),
                    estimated=estimated or price is None,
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
            if work.refused:
                raise NotDone("The AI that runs the code won't do this task.", retry=Retry.never())
            said = f" It said: {answer[:1_500]}" if answer else ""
            raise NotDone(f"{why}{said}", retry=Retry.other_arguments("task"))
        if not saved and not answer:
            raise NotDone(
                "It ended without an answer. Say the task in smaller steps.", retry=Retry.other_arguments("task")
            )
        notes = [*left]
        missing = [path for path in wanted.values() if path not in {each["path"] for each in saved}]
        if missing and not left:
            notes.append(f"It didn't make {', '.join(missing)}.")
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
        """The files it made, in the bot's folder: those asked for, or all of them when none were named. With why
        each of the others isn't there."""
        saved: list[ToolResult] = []
        left = [f"{name} is too big to keep here." for name in work.too_big if not wanted or name.lower() in wanted]
        for name, data in _asked_for(work.files, wanted):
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


def _asked_for(files: Mapping[str, bytes], wanted: Mapping[str, str]) -> list[tuple[str, bytes]]:
    if not wanted:
        return list(files.items())
    found = {name.lower(): data for name, data in files.items() if name.lower() in wanted}
    for missing in [name for name in wanted if name not in found]:  # another name, when it's clear which it is
        ending = PurePosixPath(missing).suffix
        same = [each for each in files if each.lower() not in wanted and PurePosixPath(each).suffix.lower() == ending]
        if len(same) == 1 and sum(PurePosixPath(name).suffix == ending for name in wanted) == 1:
            found[missing] = files[same[0]]
    return [(name, found[name]) for name in wanted if name in found]


async def _opens(data: bytes, kind: str) -> bool:
    if not data:
        return False
    if document_text.opens_here(kind):
        return await document_text.contents_of(data, kind) is not None
    return True
