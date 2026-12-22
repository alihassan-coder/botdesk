"""Compaction of long runs: a run that has read a lot (web pages, files, command output) sends its older
tool results cut short, so each model call stays within what the model reads well and what it costs.
The latest results stay whole; the run's state keeps everything, only the call is lighter.

Kind to the provider's prompt cache: once a run's results (whole, as the state keeps them) pass the
budget, every result older than the latest few is cut, so from one step to the next only the result
that just stopped being one of the latest changes, near the end of the history. (Cutting "oldest first
until it fits" would change an early message at almost every step, and miss the cache each time.)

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
    """`messages` with every tool result but the latest KEEP_LATEST cut, once all results together
    pass MAX_RESULT_CHARS; with `tight`, every result but the latest cut, and the latest cut to
    TIGHT_LATEST. Results that aren't text (images) count, and are kept as they are."""
    if tight:
        messages = [message for message in messages if not _is_digest(message)]
    results = [i for i, message in enumerate(messages) if isinstance(message, ToolMessage)]
    if tight:
        older, latest = results[:-1], results[-1:]
    elif sum(len(str(messages[i].content)) for i in results) > MAX_RESULT_CHARS:
        older, latest = results[:-KEEP_LATEST], []
    else:
        return messages
    compacted = list(messages)
    for i in older:
        content = compacted[i].content
        if isinstance(content, str) and len(content) > CUT_TO * 2:
            compacted[i] = compacted[i].model_copy(update={"content": _cut(content, CUT_TO, _READ_BEFORE)})
    for i in latest:
        content = compacted[i].content
        if isinstance(content, str) and len(content) > TIGHT_LATEST:
            compacted[i] = compacted[i].model_copy(update={"content": _cut(content, TIGHT_LATEST, _TOO_BIG)})
    return compacted


def _is_digest(message: BaseMessage) -> bool:
    return isinstance(message, HumanMessage) and str(message.content).startswith(work_digest.OPEN)


def _cut(content: str, keep: int, why: str) -> str:
    close = content.rfind(_CLOSE)
    body, tail = (content[:close], content[close:]) if close != -1 else (content, "")
    note = f"\n[{len(body) - keep} more characters cut {why}]"
    return body[:keep] + note + tail
