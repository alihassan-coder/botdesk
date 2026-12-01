"""Compaction of long runs: a run that has read a lot (web pages, files, command output) sends its older
tool results cut short, so each model call stays within what the model reads well and what it costs.
The latest results stay whole; the run's state keeps everything, only the call is lighter.

Kind to the provider's prompt cache: once a run's results (whole, as the state keeps them) pass the
budget, every result older than the latest few is cut, so from one step to the next only the result
that just stopped being one of the latest changes, near the end of the history. (Cutting "oldest first
until it fits" would change an early message at almost every step, and miss the cache each time.)

A cut result keeps its start and says what was cut. Outside text stays inside its <untrusted-content>
label (its closing tag is put back), so a cut never lets it read as if the system were talking."""

from langchain_core.messages import BaseMessage, ToolMessage

# Tool results a run may have read in all, in characters (about 25k tokens), before older ones are cut.
MAX_RESULT_CHARS = 100_000
KEEP_LATEST = 3  # the latest results are never cut: they're what the bot is working with now
CUT_TO = 600  # what an older result keeps
_CLOSE = "\n</untrusted-content>"


def compact(messages: list[BaseMessage]) -> list[BaseMessage]:
    """`messages` with every tool result but the latest KEEP_LATEST cut, once all results together
    pass MAX_RESULT_CHARS. Results that aren't text (images) count, and are kept as they are."""
    results = [i for i, message in enumerate(messages) if isinstance(message, ToolMessage)]
    if sum(len(str(messages[i].content)) for i in results) <= MAX_RESULT_CHARS:
        return messages
    compacted = list(messages)
    for i in results[:-KEEP_LATEST]:
        content = compacted[i].content
        if isinstance(content, str) and len(content) > CUT_TO * 2:
            compacted[i] = compacted[i].model_copy(update={"content": _cut(content)})
    return compacted


def _cut(content: str) -> str:
    close = content.rfind(_CLOSE)
    body, tail = (content[:close], content[close:]) if close != -1 else (content, "")
    note = f"\n[{len(body) - CUT_TO} more characters cut to keep this task light. You read them earlier in this task.]"
    return body[:CUT_TO] + note + tail
