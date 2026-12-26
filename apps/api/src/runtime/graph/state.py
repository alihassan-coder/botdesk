"""What a run keeps between its steps (saved by the checkpointer after every node). Fields added
later are read with `.get`, so a run paused before they existed still resumes."""

from typing import Annotated, Any, TypedDict

from src.runtime.helpers import Finding, HelperJob, merge_findings


class CallState(TypedDict, total=False):
    """The tool call going through the pipeline now."""

    toolCallId: str
    tool: str
    executionId: str
    decision: str  # auto | ask | deny | invalid, then approved | denied after the gate
    approvalId: str | None
    refusal: str | None  # what the model is told when the call doesn't run
    result: str | None  # what the model is told when it ran
    failed: bool  # it ran and failed (the loop guard counts these)


class RunState(TypedDict, total=False):
    bot_name: str
    instructions: str
    model_id: str
    security_level: str
    # The bot's and the run's own level without the ceiling (missing in old checkpoints: the same
    # as `security_level`), so a refusal can say the organization's ceiling caused it.
    own_security_level: str
    tainted: bool
    member_id: str | None
    group: bool  # a group chat: messages are labelled with who wrote them (missing in old checkpoints: a DM)
    guest: bool  # pulled into someone's DM by an @mention (ADR 0009; missing in old checkpoints: no)
    hop: int  # 0 when a person's message started the run (missing in old checkpoints: 0)
    memory_on: bool  # the bot's memory switch when the run started (missing in old checkpoints)
    # Oldest first, ending with the trigger: {"fromThisBot", "text", "authorType", "author", "messageId",
    # "fromPerson"}, and "work" with a reply of this bot that used tools (`work_digest`). Checkpoints saved
    # before speaker labels have only the first two, before local agents no "messageId", before ADR 0037 no
    # "fromPerson".
    history: list[dict[str, Any]]
    # The chat's summary of messages older than `history` (ADR 0019; missing in old checkpoints: none).
    summary: str | None
    # Where "today" is for this run, an IANA zone (missing in old checkpoints, or None: UTC).
    timezone: str | None
    memories: list[str]
    # The time the run was told in its prompt, which stays as it was, and when it was last told a later one
    # (ISO; both missing in older checkpoints: told at the next step).
    today: str
    told_time_at: str
    reply_message_id: str
    reply: str  # the text of every model step so far, joined
    turns: list[dict[str, Any]]  # this run's tool round trips, as LangChain message dicts
    pending_calls: list[dict[str, Any]]  # tool calls not handled yet: {"id", "name", "args"}
    call: CallState
    # Approvals asked for in this run. Kept for checkpoints already saved; the reply's cards
    # now come from the tool calls recorded in the database (`reply_cards`).
    approval_ids: list[str]
    # Handoffs (ADR 0014); all missing in older checkpoints.
    handoff_task_ids: list[str]  # tasks handed off in this stretch, not waited for yet
    shown_execution_ids: list[str]  # tool calls whose cards are in an earlier message of this run
    # A child run's task: {"taskId", "fromBotName", "fromBotHandle", "requesterName"}.
    task: dict[str, Any] | None
    teammates: list[dict[str, Any]]  # {"name", "handle", "role"}: the org's other bots, by name
    more_teammates: int  # how many more bots the organization has than `teammates` lists
    # Messages sent with "send now" that this run has taken into `turns` (ADR 0022; missing in older
    # checkpoints: none), so one taken just before a restart is read again, never twice.
    taken_message_ids: list[str]
    # On-demand tools (ADR 0024; missing in older checkpoints: none): the bot's most used tools when
    # the run started, and the tools found for this run (matching its message, then `find_tools`), in order.
    most_used_tools: list[str]
    found_tools: list[str]
    # How many tokens of apps' tools go with each call (ADR 0049), by what the model of its first step reads.
    # Kept for the whole run, so the tools offered don't change under a provider's cache.
    app_tokens_limit: int
    # Skills (ADR 0025; missing in older checkpoints: none): the bot's skills when the run started,
    # {"name", "description"}, as its system prompt lists them. `read_skill` reads them fresh.
    skills: list[dict[str, str]]
    # What people taught the bot (ADR 0062; missing in older checkpoints: nothing), as it was when the run started:
    # {"everyone": […], "own": […]}, the sentences. One taught meanwhile counts from the next run on.
    taught: dict[str, list[str]]
    # The backup model (missing in older checkpoints: none): answers when `model_id`'s provider can't
    # serve us, then becomes `model_id` for the rest of the run, and this is emptied.
    backup_model_id: str
    # Its plan as last shown (`update_plan`): [{"step", "status"}] (missing in older checkpoints: none).
    plan: list[dict[str, str]]
    # What its local turn waited for, as a part of the reply (ADR 0040); missing or None: nothing.
    waited: dict[str, Any] | None
    # Steps not counted against the step limit (FREE_STEPS; missing in older checkpoints: none).
    free_steps: int
    # The model answered with nothing and was reminded to answer (`ANSWER_REMINDER`, once per run):
    # `answer_again` for the step that reminded it, `reminded` from then on (missing in older checkpoints: no).
    answer_again: bool
    reminded: bool
    # Why the run stopped at its limit, once it has answered with what it had (`limit_stop.py`); None again
    # after Continue (missing in older checkpoints: it didn't).
    limit_stop: str | None
    continued: bool  # someone pressed Continue: what it writes joins a message people have read
    # Its conversation was sent to memory (so a run that is continued doesn't send it twice).
    remembered: bool
    # Tool calls in a row that failed or were refused, for the loop guard (missing in older checkpoints: 0).
    failures_in_a_row: int
    # Addresses from the open web opened without asking since the run read outside text (ADR 0037; missing in
    # older checkpoints: 0). Kept here so a pause, a resume or Continue doesn't start the count again.
    given_opened: int
    # The bot's [model, backup] as last read (missing in older checkpoints): when they change mid-run,
    # the next step takes them; while they don't, a backup that took over keeps the run.
    configured_models: list[str]
    # Whether `run_reads` ran the step's next calls together (else they go one at a time). Transient.
    read_together: bool
    # The check of the answer (ADR 0041; missing in older checkpoints: not checked yet): {"state": sent_back |
    # done, and while it's sent back "firstAnswer", "findings", "checker", "receipt"}, and the reply's
    # `receipt` part, if there's anything to say.
    check: dict[str, Any]
    receipt: dict[str, Any] | None
    # Helpers (ADR 0047; missing in older checkpoints: none): how many the run has sent out, the ones being sent
    # out now, and what each brought back so far. The only field several nodes write in one step, so it merges.
    helpers_used: int
    helper_jobs: list[HelperJob]
    findings: Annotated[dict[str, Finding], merge_findings]
    # The bot came back by itself and found nothing new (ADR 0054): the run ends without a message.
    quiet: bool
    # At its limit and going on by itself: the round that comes next (ADR 0054; None again once it began).
    next_round: int | None
    # Someone pressed Stop after the answer was written: it's saved, but starts no other bot.
    stopped: bool
