"""On-demand tools (ADR 0024, 0049): a bot whose tools take too much of a model call gets its core
tools plus the ones it needs, and looks up the rest with `find_tools`. This module is the search:
keyword ranking (BM25) over a bot's own tools, in this process. No key, no service, no index to
keep: the bot's tools are read fresh every step, and a few hundred are ranked in well under a
millisecond.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from src.plugins.registry import RegisteredTool

# Up to this many tools, a bot gets all of them with every call (ADR 0059).
SMALL_TOOLSET = 50
# Above it: the tools a bot used most lately (over MOST_USED_WINDOW) are always offered, the ones
# best matching the message that started the run are offered from the first call, a search finds
# this many more, and no call ever gets more than this many, `find_tools` included (well under
# the 128 that OpenAI and Groq accept).
MOST_USED = 8
MOST_USED_WINDOW = timedelta(days=30)
PRESELECTED = 8
FOUND_PER_SEARCH = 5
MAX_TOOLS_PER_CALL = 60
# The apps' tools (all but the core plugins') may take this share of what the model can read at once, and
# never more than this many tokens, however much it reads: they're paid for with every step.
WINDOW_SHARE = 0.1
MAX_APP_TOKENS = 20_000
UNKNOWN_WINDOW = 128_000  # what a provider's list doesn't say (OpenAI's, many custom servers')


def app_tokens_limit(context_window: int | None) -> int:
    """How many tokens of apps' tools go with every call of a model that reads `context_window` tokens."""
    return min(int((context_window or UNKNOWN_WINDOW) * WINDOW_SHARE), MAX_APP_TOKENS)


DEFAULT_LIMIT = app_tokens_limit(None)


def is_on_demand(tool_count: int, app_tokens: int, limit: int) -> bool:
    """Whether a bot with this many tools, whose apps' tools take `app_tokens`, gets them on demand. The run
    and the Tools tab both ask here."""
    return app_tokens > 0 and (tool_count > SMALL_TOOLSET or app_tokens > limit)


def definition_tokens(definition: Mapping[str, Any]) -> int:
    """About how many tokens a tool's definition takes in a model call: a token is roughly 4
    characters of its JSON (models' own counts differ a little; this is for comparing)."""
    return math.ceil(len(json.dumps(definition, separators=(",", ":"), ensure_ascii=False)) / 4)


def tool_tokens(tool: RegisteredTool) -> int:
    return definition_tokens(tool.for_model())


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
    documents = [_document(tool, plugin_names.get(tool.plugin_id, tool.plugin_id)) for tool in tools]
    return [tools[position] for position in rank(documents, query, limit=limit)]


def rank(texts: Sequence[Sequence[str]], query: str, *, limit: int) -> list[int]:
    """Which of these texts (each its `words`) best match `query`: their positions, best first."""
    asked = set(words(query))
    if not asked or not texts or limit < 1:
        return []
    documents = [Counter(text) for text in texts]
    average_length = sum(sum(document.values()) for document in documents) / len(documents)
    texts_with_word = Counter(word for document in documents for word in asked if word in document)
    scored: list[tuple[float, int]] = []
    for position, document in enumerate(documents):
        length = sum(document.values())
        score = 0.0
        for word in asked:
            count = document.get(word, 0)
            if not count:
                continue
            rarity = math.log(1 + (len(documents) - texts_with_word[word] + 0.5) / (texts_with_word[word] + 0.5))
            score += rarity * count * (_K1 + 1) / (count + _K1 * (1 - _B + _B * length / average_length))
        if score > 0:
            scored.append((score, position))
    scored.sort(key=lambda item: (-item[0], item[1]))  # ties keep the texts' own order
    return [position for _, position in scored[:limit]]


@dataclass(frozen=True)
class OfferedTools:
    """The tools one model call is offered, in a steady order, and (on demand) the bot's others."""

    tools: list[RegisteredTool]
    # The bot has more than this call gets: it's offered `find_tools`, and the prompt lists its plugins.
    on_demand: bool = False
    not_offered: list[RegisteredTool] = field(default_factory=list)


def tools_for_call(
    tools: Sequence[RegisteredTool],
    *,
    core_plugins: frozenset[str],
    most_used: Sequence[str],
    found: Sequence[str],
    limit: int = DEFAULT_LIMIT,
) -> OfferedTools:
    """Which of a bot's `tools` (in their steady order) go with a model call: all of them, unless they're many
    or big (`is_on_demand`, `limit` tokens for the apps'). Then the core plugins' tools and the `most_used`
    (the most used first; in the tools' order), then the `found` ones in the order they were found, so the
    start of the list doesn't change between steps (providers cache it). With `find_tools`, at most
    MAX_TOOLS_PER_CALL, and `limit` tokens of apps' tools, half of them for the most used: when the found ones
    don't all fit, the oldest make room, so what a search just found is always offered. Names the bot doesn't
    have, and repeats, are ignored."""
    apps = {tool.name: tool for tool in tools if tool.plugin_id not in core_plugins}
    tokens = {name: tool_tokens(tool) for name, tool in apps.items()}
    if not is_on_demand(len(tools), sum(tokens.values()), limit):
        return OfferedTools(list(tools))
    used = set(_that_fit([name for name in dict.fromkeys(most_used) if name in apps], tokens, limit // 2))
    room = MAX_TOOLS_PER_CALL - 1  # one place is `find_tools`'s
    always = [tool for tool in tools if tool.name not in apps or tool.name in used][:room]
    always_names = {tool.name for tool in always}
    newest = [name for name in reversed(list(dict.fromkeys(found))) if name in apps and name not in always_names]
    left = limit - sum(tokens[name] for name in used)
    fit = _that_fit(newest[: room - len(always)], tokens, left, at_least=1)
    offered = always + [apps[name] for name in reversed(fit)]
    offered_names = {tool.name for tool in offered}
    return OfferedTools(offered, on_demand=True, not_offered=[tool for tool in tools if tool.name not in offered_names])


def best_that_fit(tools: Sequence[RegisteredTool], limit: int) -> list[RegisteredTool]:
    """Of a search's `tools`, best first, as many as one search may add: half of what fits a call, so the
    next search leaves these in place. Always the best one, however big."""
    names = _that_fit([tool.name for tool in tools], {t.name: tool_tokens(t) for t in tools}, limit // 2, at_least=1)
    return list(tools[: len(names)])


def _that_fit(names: Sequence[str], tokens: Mapping[str, int], limit: int, *, at_least: int = 0) -> list[str]:
    """`names` from the first on, for as long as they fit `limit` tokens together."""
    taken: list[str] = []
    total = 0
    for name in names:
        total += tokens[name]
        if total > limit and len(taken) >= at_least:
            break
        taken.append(name)
    return taken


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
