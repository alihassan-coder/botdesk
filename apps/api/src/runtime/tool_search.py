"""On-demand tools (ADR 0024): a bot with more tools than fit in one model call gets its core
tools plus the ones it needs, and looks up the rest with `find_tools`. This module is the search:
keyword ranking (BM25) over a bot's own tools, in this process. No key, no service, no index to
keep: the bot's tools are read fresh every step, and a few hundred are ranked in well under a
millisecond.
"""

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from src.plugins.registry import RegisteredTool

# Up to this many tools, a bot gets all of them with every call, as before on-demand tools.
SMALL_TOOLSET = 40
# Above it: the tools a bot used most lately (over MOST_USED_WINDOW) are always offered, the ones
# best matching the message that started the run are offered from the first call, a search finds
# this many more, and no call ever gets more than this many, `find_tools` included (well under
# the 128 that OpenAI and Groq accept).
MOST_USED = 8
MOST_USED_WINDOW = timedelta(days=30)
PRESELECTED = 8
FOUND_PER_SEARCH = 5
MAX_TOOLS_PER_CALL = 60


def is_on_demand(tool_count: int) -> bool:
    """Whether a bot with this many tools gets them on demand. The run and the Tools tab both ask here."""
    return tool_count > SMALL_TOOLSET


# BM25's usual constants: how fast repeats of a word stop adding, and how much a long text is discounted.
_K1 = 1.5
_B = 0.75
# A word in the tool's own name or title says more about it than one in its description.
_NAME_WEIGHT = 3

_WORD = re.compile(r"[a-z0-9]+")
_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "get",
        "go",
        "has",
        "have",
        "i",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "please",
        "some",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "up",
        "us",
        "use",
        "using",
        "we",
        "what",
        "when",
        "which",
        "will",
        "with",
        "you",
        "your",
    ]
)


def _stem(word: str) -> str:
    """Plurals and the commonest endings folded, so "issues" finds "issue" and "listing" finds "list"."""
    for ending, keep in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("es", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: len(word) - len(ending)] + keep
    return word


def words(text: str) -> list[str]:
    """The words that count in `text`: lowercased, split at anything not a letter or digit (so
    `create_pull_request` is three words), common words dropped, endings folded."""
    return [_stem(word) for word in _WORD.findall(text.lower()) if word not in _STOP_WORDS]


def _document(tool: RegisteredTool, plugin_name: str) -> list[str]:
    name = words(f"{tool.spec.name} {tool.spec.title} {plugin_name}")
    return name * _NAME_WEIGHT + words(tool.spec.description)


def search(
    tools: Sequence[RegisteredTool], query: str, *, plugin_names: Mapping[str, str], limit: int
) -> list[RegisteredTool]:
    """The tools that best match `query`, best first, at most `limit`; none when no word matches.
    `plugin_names` gives each plugin id its name ("mcp-1a2b" → "Notion"), so it can be searched for."""
    asked = set(words(query))
    if not asked or not tools or limit < 1:
        return []
    documents = [Counter(_document(tool, plugin_names.get(tool.plugin_id, tool.plugin_id))) for tool in tools]
    average_length = sum(sum(document.values()) for document in documents) / len(documents)
    tools_with_word = Counter(word for document in documents for word in asked if word in document)
    scored: list[tuple[float, int]] = []
    for position, document in enumerate(documents):
        length = sum(document.values())
        score = 0.0
        for word in asked:
            count = document.get(word, 0)
            if not count:
                continue
            rarity = math.log(1 + (len(documents) - tools_with_word[word] + 0.5) / (tools_with_word[word] + 0.5))
            score += rarity * count * (_K1 + 1) / (count + _K1 * (1 - _B + _B * length / average_length))
        if score > 0:
            scored.append((score, position))
    scored.sort(key=lambda item: (-item[0], item[1]))  # ties keep the tools' own order
    return [tools[position] for _, position in scored[:limit]]


@dataclass(frozen=True)
class OfferedTools:
    """The tools one model call is offered, in a steady order, and (on demand) the bot's others."""

    tools: list[RegisteredTool]
    # The bot has more than this call gets: it's offered `find_tools`, and the prompt lists its plugins.
    on_demand: bool = False
    not_offered: list[RegisteredTool] = field(default_factory=list)


def tools_for_call(
    tools: Sequence[RegisteredTool], *, core_plugins: frozenset[str], most_used: Sequence[str], found: Sequence[str]
) -> OfferedTools:
    """Which of a bot's `tools` (in their steady order) go with a model call. Up to SMALL_TOOLSET,
    all of them. Above it: the core plugins' tools and the `most_used` (in the tools' order), then
    the `found` ones in the order they were found, so the start of the list doesn't change between
    steps (providers cache it). With `find_tools`, at most MAX_TOOLS_PER_CALL: when the found ones
    don't all fit, the oldest make room, so what a search just found is always offered. Names the
    bot doesn't have, and repeats, are ignored."""
    if not is_on_demand(len(tools)):
        return OfferedTools(list(tools))
    by_name = {tool.name: tool for tool in tools}
    most_used_names = set(most_used)
    room = MAX_TOOLS_PER_CALL - 1  # one place is `find_tools`'s
    always = [tool for tool in tools if tool.plugin_id in core_plugins or tool.name in most_used_names][:room]
    always_names = {tool.name for tool in always}
    found_tools: list[RegisteredTool] = []
    for name in dict.fromkeys(found):  # in order, each once
        if name in by_name and name not in always_names:
            found_tools.append(by_name[name])
    space = room - len(always)
    offered = always + (found_tools[-space:] if space > 0 else [])
    offered_names = {tool.name for tool in offered}
    return OfferedTools(offered, on_demand=True, not_offered=[tool for tool in tools if tool.name not in offered_names])


# The search tool a bot with on-demand tools is offered. Handled inside the run's graph, not as a
# plugin: it changes nothing in the world and only lists tools the bot already has.
FIND_TOOLS = "find_tools"
FIND_TOOLS_SPEC: dict[str, object] = {
    "type": "function",
    "function": {
        "name": FIND_TOOLS,
        "description": (
            'Look up more of your tools by what you need to do, for example "create a pull request" or '
            '"search pages". The tools it finds can be used from your next step until the end of this reply.'
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What you need to do, in a few words."}},
            "required": ["query"],
        },
    },
}
# A found tool's description in the answer is cut here: enough to choose by, not a manual.
_DESCRIPTION_CHARS = 200


def found_text(query: str, found: Sequence[RegisteredTool]) -> str:
    """What `find_tools` answers: the tools found, by the names the model calls them, or that none matched."""
    if not found:
        return f'No other tools match "{query}". Try other words, or say what you can\'t do with your tools.'
    lines = [
        f"- {tool.model_name}: {tool.spec.title}. {tool.spec.description[:_DESCRIPTION_CHARS]}".rstrip()
        for tool in found
    ]
    return "Found these tools; you can use them from your next step:\n" + "\n".join(lines)
