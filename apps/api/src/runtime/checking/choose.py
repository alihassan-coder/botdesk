"""Which AI checks a run's work (ADR 0041 §2): one from another company than the AI that did it, else
another model of the same company, else none.

`choose_checkers` is the rule, a pure function: the model that did the work and what the connected
providers offer → the checkers to ask, best first. A choice is a model id, so who may check can grow
without touching the rest: a local agent of the requester would be offered as `desktop:codex/…`, and the
graph would hand it a second local turn instead of a call (ADR 0041, "A local agent as the checker").
"""

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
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

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "model": self.model,
            "company": self.company,
            "sameCompany": self.same_company,
            "modelId": self.model_id,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "CheckerChoice":
        return cls(data["modelId"], data["name"], data["model"], data["company"], data["sameCompany"])


# (the model that did the work) → who may check it, best first. The run's own organization and requester
# are already in it.
Checkers = Callable[[str], Awaitable[Sequence[CheckerChoice]]]


def company_of(model_id: str) -> Company | None:
    """Who made the model behind "provider:model" (or a local agent's). None: we can't tell."""
    model = model_id.partition(":")[2].lower()
    found = next((company for pattern, company in _MADE_BY if pattern.search(model)), None)
    if found is None and (local := parse_local_agent_model(model_id)):
        found = _AGENTS_MADE_BY.get(local.agent)
    return COMPANIES[found] if found else None


def choose_checkers(worker_model_id: str, offers: Sequence[Offer]) -> list[CheckerChoice]:
    """Another company's models first (one per provider, in `_PROVIDERS_FIRST`'s order), then the same
    company's, another line of models before another version of the same one. Never the worker itself.
    Custom servers aren't asked: BotDesk can't tell how good or how fast what they serve is."""
    worker = company_of(worker_model_id)
    worker_model = _bare(worker_model_id)
    others: list[CheckerChoice] = []
    same: list[tuple[bool, CheckerChoice]] = []
    for offer in sorted(offers, key=lambda offer: _rank(offer.kind)):
        choices = [_choice(offer, model, worker) for model in CHECKERS.get(offer.kind, ()) if _offers(offer, model)]
        usable = [choice for choice in choices if choice is not None and _bare(choice.model_id) != worker_model]
        if other := next((choice for choice in usable if not choice.same_company), None):
            others.append(other)
        same += [(_line(choice.model_id) == _line(worker_model_id), choice) for choice in usable if choice.same_company]
    return others + [choice for _, choice in sorted(same, key=lambda pair: pair[0])]


def _rank(kind: str) -> int:
    return _PROVIDERS_FIRST.index(kind) if kind in _PROVIDERS_FIRST else len(_PROVIDERS_FIRST)


def _offers(offer: Offer, model: str) -> bool:
    return offer.models is None or model in offer.models


def _choice(offer: Offer, model: str, worker: Company | None) -> CheckerChoice | None:
    model_id = f"{offer.provider_id}:{model}"
    company = company_of(model_id)
    if company is None:
        return None
    name = (offer.models or {}).get(model) or model
    return CheckerChoice(model_id, company.family, name, company.name, same_company=company == worker)


def _bare(model_id: str) -> str:
    """The model itself, spelled one way: "openrouter:anthropic/claude-sonnet-5.6" is "claude-sonnet-5-6"."""
    return model_id.partition(":")[2].rpartition("/")[2].lower().replace(".", "-")


def _line(model_id: str) -> str:
    """The model without its version: "gpt-6.2-sol" and "gpt-6.1-sol" are one line."""
    return re.sub(r"-?\d+", "", _bare(model_id))
