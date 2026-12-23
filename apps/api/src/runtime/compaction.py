"""Compaction of long runs: a run that has read a lot (web pages, files, command output) sends its older
tool results cut short, so each model call stays within what the model reads well and what it costs.
The latest results stay whole; the run's state keeps everything, only the call is lighter.

Kind to the provider's prompt cache, which keeps a prompt only up to the first thing that changed
(`model_providers/prompt_cache.py`): results are cut in one go. When what the run still sends of them passes
the budget, every result older than the latest few is cut; then nothing changes until the budget is passed
again, several results later. (Cutting one more at each step would send the rest anew each time.)

`tight` is the last resort, for a call the provider refused as too big (a small model, or a free tier
that takes few tokens at once): every result but the latest is cut, and the latest too, and the digests of
earlier replies' work (`work_digest.py`) are left out.

A cut result keeps its start and says what was cut. Outside text stays inside its <untrusted-content>
label (its closing tag is put back), so a cut never lets it read as if the system were talking."""

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage

from src.runtime import work_digest

# Tool results a run may have read in all, in characters (about 25k tokens), before older ones are cut.
MAX_RESULT_CHARS = 100_000
KEEP_LATEST = 3  # the latest results are never cut: they're what the bot is working with now
CUT_TO = 600  # what an older result keeps
TIGHT_LATEST = 4_000  # what the latest result keeps when the request was too big
_CLOSE = "\n</untrusted-content>"
_READ_BEFORE = "to keep this task light. You read them earlier in this task."
_TOO_BIG = "because the whole result is too big for this model. Ask for a smaller part if you need more."


def compact(messages: list[BaseMessage], *, tight: bool = False) -> list[BaseMessage]:
    """`messages` with the older tool results cut, each time the results pass MAX_RESULT_CHARS together; with
    `tight`, every result but the latest cut, and the latest cut to TIGHT_LATEST. Results that aren't text
    (images) count, and are kept as they are. What was cut for the first messages stays cut when more follow."""
    if tight:
        messages = [message for message in messages if not _is_digest(message)]
    results = [i for i, message in enumerate(messages) if isinstance(message, ToolMessage)]
    compacted = list(messages)
    if tight:
        for i in results[:-1]:
            compacted[i] = _shortened(compacted[i], CUT_TO, _READ_BEFORE)
        for i in results[-1:]:
            compacted[i] = _shortened(compacted[i], TIGHT_LATEST, _TOO_BIG, longer_than=TIGHT_LATEST)
        return compacted
    # As the run went: each result came in, and when that was too much, the older ones were cut.
    sent = 0
    for count, newest in enumerate(results, start=1):
        sent += len(str(compacted[newest].content))
        if sent <= MAX_RESULT_CHARS:
            continue
        for i in results[: max(count - KEEP_LATEST, 0)]:
            whole = len(str(compacted[i].content))
            compacted[i] = _shortened(compacted[i], CUT_TO, _READ_BEFORE)
            sent -= whole - len(str(compacted[i].content))
    return compacted


def _shortened(message: BaseMessage, keep: int, why: str, *, longer_than: int = CUT_TO * 2) -> BaseMessage:
    """The message with its text cut to `keep` characters, unless it's hardly longer than that."""
    content = message.content
    if not isinstance(content, str) or len(content) <= longer_than:
        return message
    return message.model_copy(update={"content": _cut(content, keep, why)})


def _is_digest(message: BaseMessage) -> bool:
    return isinstance(message, HumanMessage) and str(message.content).startswith(work_digest.OPEN)


def _cut(content: str, keep: int, why: str) -> str:
    close = content.rfind(_CLOSE)
    body, tail = (content[:close], content[close:]) if close != -1 else (content, "")
    note = f"\n[{len(body) - keep} more characters cut {why}]"
    return body[:keep] + note + tail
