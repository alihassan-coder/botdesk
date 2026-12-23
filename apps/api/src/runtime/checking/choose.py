"""Which AI checks a run's work (ADR 0041 §2): another company's, once an owner or admin has said yes to
that company, else a different model of the company that did the work, else none.

A rival's model finds more, but it also gets to read the work. So what counts is who would **read** it: a
checker needs no yes when its provider reads this work already, and every other reader is asked for by name.

`choose_checkers` is the rule, a pure function: the model that did the work, what the connected providers
offer and who was said yes to → the checkers to ask, best first, and the one to offer. A choice is a model
id, so who may check can grow without touching the rest: a local agent of the requester would be offered as
`desktop:codex/…`, and the graph would hand it a second local turn instead of a call (ADR 0041, "A local
agent as the checker").
"""

import re
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.models.desktop import parse_local_agent_model


@dataclass(frozen=True)
class Company:
    name: str  # who makes the models: "OpenAI"
    family: str  # what people call them: "GPT"


COMPANIES = {
    "anthropic": Company("Anthropic", "Claude"),
    "openai": Company("OpenAI", "GPT"),
    "google": Company("Google", "Gemini"),
    "meta": Company("Meta", "Llama"),
    "alibaba": Company("Alibaba", "Qwen"),
    "mistral": Company("Mistral", "Mistral"),
    "deepseek": Company("DeepSeek", "DeepSeek"),
    "xai": Company("xAI", "Grok"),
    "moonshot": Company("Moonshot AI", "Kimi"),
}

# A model's own name says who made it, whichever provider serves it.
_MADE_BY = (
    (re.compile(r"claude"), "anthropic"),
    (re.compile(r"gpt|codex|(^|[/:])o[1-9]\b"), "openai"),
    (re.compile(r"gemini|gemma"), "google"),
    (re.compile(r"llama"), "meta"),
    (re.compile(r"qwen|qwq"), "alibaba"),
    (re.compile(r"mi[sx]tral|codestral|devstral|magistral"), "mistral"),
    (re.compile(r"deepseek"), "deepseek"),
    (re.compile(r"grok"), "xai"),
    (re.compile(r"kimi"), "moonshot"),
)
_AGENTS_MADE_BY = {"claude-code": "anthropic", "codex": "openai", "antigravity": "google"}

# Good at reading closely, at a price for everyday use rather than the provider's largest; best first.
CHECKERS: dict[str, tuple[str, ...]] = {
    "anthropic": ("claude-sonnet-5-6", "claude-sonnet-5-5", "claude-opus-5-5", "claude-sonnet-5", "claude-haiku-4-5"),
    "openai": ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-sol", "gpt-6.1-terra", "gpt-5.6-terra", "gpt-5.4", "gpt-5.4-mini"),
    "gemini": ("gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"),
    "openrouter": (
        "anthropic/claude-sonnet-5.6",
        "openai/gpt-6.2-sol",
        "google/gemini-helium",
        "anthropic/claude-opus-5.5",
        "openai/gpt-6.1-terra",
    ),
    "groq": ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile"),
}
# Between providers that could check, in this order: the makers' own first, free tiers last.
_PROVIDERS_FIRST = ("anthropic", "openai", "gemini", "openrouter", "groq")


@dataclass(frozen=True)
class Offer:
    """A connected provider and the models it offers now, by id. `models` is None when its list can't
    be read just now: then our own first choices stand in, and the call shows whether they work."""

    provider_id: str
    kind: str  # anthropic | openai | gemini | openrouter | groq | custom
    models: Mapping[str, str] | None = field(default=None)  # model id → its name


@dataclass(frozen=True)
class CheckerChoice:
    model_id: str  # "openai:gpt-6.2-sol"
    name: str  # what people call it: "GPT"
    model: str  # the model itself: "GPT-6.2 Sol"
    company: str
    same_company: bool  # as the AI that did the work (as far as we know)
    reader: str  # who gets to read the work: what an owner or admin says yes to
    reader_name: str  # in words: "OpenAI", "OpenAI through OpenRouter"

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "model": self.model,
            "company": self.company,
            "sameCompany": self.same_company,
            "modelId": self.model_id,
            "reader": self.reader,
            "readerName": self.reader_name,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "CheckerChoice":
        return cls(
            model_id=data["modelId"],
            name=data["name"],
            model=data["model"],
            company=data["company"],
            same_company=data["sameCompany"],
            reader=data["reader"],
            reader_name=data["readerName"],
        )


@dataclass(frozen=True)
class Chosen:
    ready: Sequence[CheckerChoice] = ()  # who may check now, best first
    offer: CheckerChoice | None = None  # who could, if an owner or admin said yes; None once anyone answered
    already: str | None = None  # who read the work by doing it; None: we can't tell

    def who_has_read_it(self) -> "Chosen":
        """For work that goes to nobody new, whoever an owner or admin allowed (`who_may_check`). So nobody new is
        offered either."""
        return Chosen([choice for choice in self.ready if choice.reader == self.already], None, self.already)


# (the model that did the work, whether it did all of it) → who may check it. The run's own organization and
# requester are in it.
Checkers = Callable[[str, bool], Awaitable[Chosen]]


def company_of(model_id: str) -> Company | None:
    """Who made the model behind "provider:model" (or a local agent's). None: we can't tell."""
    key = _made_by(model_id)
    return COMPANIES[key] if key else None


def _made_by(model_id: str) -> str | None:
    model = model_id.partition(":")[2].lower()
    found = next((company for pattern, company in _MADE_BY if pattern.search(model)), None)
    if found is None and (local := parse_local_agent_model(model_id)):
        found = _AGENTS_MADE_BY.get(local.agent)
    return found


# Providers that run the models themselves: whoever made a model, only they read what it's sent.
_RUN_THEIR_OWN = {"anthropic": "anthropic", "openai": "openai", "gemini": "google", "groq": "groq"}
_READER_NAMES = {"groq": "Groq", **{key: company.name for key, company in COMPANIES.items()}}


def reader_of(kind: str, made_by: str | None) -> str | None:
    """Who reads what a model of this provider is sent. OpenRouter passes it on, so there it's both."""
    if kind == "openrouter":
        return f"openrouter/{made_by}" if made_by else None
    return _RUN_THEIR_OWN.get(kind)


def reader_name(reader: str) -> str:
    through, _, company = reader.rpartition("/")
    return f"{_READER_NAMES[company]} through OpenRouter" if through else _READER_NAMES[company]


def is_reader(reader: str) -> bool:
    """Someone `reader_of` can name, so an answer about them means something."""
    through, slash, company = reader.rpartition("/")
    return company in COMPANIES if through == "openrouter" else not slash and company in _RUN_THEIR_OWN.values()


# What OpenRouter gets from the maker alone. Models with open weights (gpt-oss, Gemma, Llama and most others) are
# served by whichever company is free, so their maker may never see the work. A name that isn't here may be one.
_SERVED_BY_THEIR_MAKER = re.compile(r"anthropic/claude-|openai/(gpt-\d|o\d)|google/gemini-")


def _reads_already(worker_model_id: str) -> str | None:
    """Who has read this work already, by doing it. None: we can't tell, so everyone needs a yes."""
    if local := parse_local_agent_model(worker_model_id):
        return _AGENTS_MADE_BY.get(local.agent)
    provider, _, model = worker_model_id.partition(":")
    if provider == "openrouter" and not _SERVED_BY_THEIR_MAKER.match(model.lower()):
        return None
    return reader_of(provider, _made_by(worker_model_id))


def choose_checkers(
    worker_model_id: str, offers: Sequence[Offer], allowed: Collection[str] | None = None, *, did_it_all: bool = True
) -> Chosen:
    """`allowed`: the readers an owner or admin said yes to; None: nobody has answered yet. `did_it_all`: False when
    another AI did a part of the work, so the worker's company hasn't read all of it.

    Another company's models first (one per provider, in `_PROVIDERS_FIRST`'s order), then the same
    company's, another line of models before another version of the same one. Never the worker itself.
    Custom servers aren't asked: BotDesk can't tell how good or how fast what they serve is."""
    already = _reads_already(worker_model_id) if did_it_all else None
    others: list[CheckerChoice] = []
    same: list[CheckerChoice] = []
    offered: list[CheckerChoice] = []
    for offer in sorted(offers, key=lambda offer: _rank(offer.kind)):
        choices = list(_choices(offer, worker_model_id))
        ready = [choice for choice in choices if choice.reader == already or choice.reader in (allowed or ())]
        others += [choice for choice in ready if not choice.same_company][:1]
        same += [choice for choice in ready if choice.same_company]
        offered += [choice for choice in choices if choice not in ready and not choice.same_company][:1]
    same.sort(key=lambda choice: _line(choice.model_id) == _line(worker_model_id))
    return Chosen([*others, *same], offered[0] if offered and allowed is None else None, already)


def readers_offered(offers: Sequence[Offer]) -> list[CheckerChoice]:
    """Everyone the connected providers could have check, one choice per reader, for the settings."""
    readers: dict[str, CheckerChoice] = {}
    for offer in sorted(offers, key=lambda offer: _rank(offer.kind)):
        for choice in _choices(offer, ""):
            readers.setdefault(choice.reader, choice)
    return list(readers.values())


def _choices(offer: Offer, worker_model_id: str) -> Iterator[CheckerChoice]:
    """The provider's models that could check, best first, without the one that did the work."""
    worker = _made_by(worker_model_id)
    for model in CHECKERS.get(offer.kind, ()):
        model_id = f"{offer.provider_id}:{model}"
        made_by = _made_by(model_id)
        reader = reader_of(offer.kind, made_by)
        offers_it = offer.models is None or model in offer.models
        if not offers_it or made_by is None or reader is None or _bare(model_id) == _bare(worker_model_id):
            continue
        yield CheckerChoice(
            model_id=model_id,
            name=COMPANIES[made_by].family,
            model=(offer.models or {}).get(model) or model,
            company=COMPANIES[made_by].name,
            same_company=made_by == worker,
            reader=reader,
            reader_name=reader_name(reader),
        )


def _rank(kind: str) -> int:
    return _PROVIDERS_FIRST.index(kind) if kind in _PROVIDERS_FIRST else len(_PROVIDERS_FIRST)


def _bare(model_id: str) -> str:
    """The model itself, spelled one way: "openrouter:anthropic/claude-sonnet-5.6" is "claude-sonnet-5-6"."""
    return model_id.partition(":")[2].rpartition("/")[2].lower().replace(".", "-")


def _line(model_id: str) -> str:
    """The model without its version: "gpt-6.2-sol" and "gpt-6.1-sol" are one line."""
    return re.sub(r"-?\d+", "", _bare(model_id))
