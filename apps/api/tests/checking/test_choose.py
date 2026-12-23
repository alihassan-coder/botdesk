"""Who checks whose work (ADR 0041 §2): another company's AI once an owner or admin has said yes to it,
else another model of the same company, else nobody."""

import pytest

from src.runtime.checking.choose import (
    CHECKERS,
    CheckerChoice,
    Offer,
    choose_checkers,
    company_of,
    reader_name,
    readers_offered,
)

ANTHROPIC = Offer(
    "anthropic", "anthropic", {"claude-sonnet-5-6": "Claude Sonnet 5.6", "claude-opus-5-5": "Claude Opus"}
)
OPENAI = Offer("openai", "openai", {"gpt-6.2-sol": "GPT-6.2 Sol", "gpt-6.1-terra": "GPT-6.1 Terra"})
GEMINI = Offer("gemini", "gemini", {"gemini-3.8-flash": "Gemini 3.8 Flash"})
GROQ = Offer("groq", "groq", {"openai/gpt-oss-120b": "GPT OSS 120B", "qwen/qwen3.8-27b": "Qwen 3.8"})
OPENROUTER = Offer(
    "openrouter",
    "openrouter",
    {"anthropic/claude-sonnet-5.6": "Claude Sonnet 5.6", "openai/gpt-6.2-sol": "GPT-6.2 Sol"},
)
EVERYTHING = Offer("openrouter", "openrouter", None)
OWN_SERVER = Offer("custom-1", "custom", {"llama3.2": "llama3.2"})


EVERYONE = {"anthropic", "openai", "google", "groq", "openrouter/anthropic", "openrouter/openai", "openrouter/google"}


@pytest.mark.parametrize(
    ("worker", "offers", "expected"),
    [
        ("anthropic:claude-sonnet-5-6", [ANTHROPIC, OPENAI], "openai:gpt-6.2-sol"),
        ("openai:gpt-6.2-sol", [OPENAI, ANTHROPIC], "anthropic:claude-sonnet-5-6"),
        ("gemini:gemini-3.8-flash", [GEMINI, GROQ], "groq:openai/gpt-oss-120b"),
        ("openrouter:anthropic/claude-sonnet-5.6", [OPENROUTER], "openrouter:openai/gpt-6.2-sol"),
        ("openrouter:openai/gpt-6.1-terra", [OPENROUTER], "openrouter:anthropic/claude-sonnet-5.6"),
        # The company matters, not the provider: Claude through OpenRouter isn't a rival of Claude.
        ("openrouter:anthropic/claude-opus-5.5", [ANTHROPIC, GEMINI], "gemini:gemini-3.8-flash"),
        ("desktop:claude-code/sonnet", [ANTHROPIC, OPENAI], "openai:gpt-6.2-sol"),
        ("desktop:codex/gpt-6.2-codex", [ANTHROPIC, OPENAI], "anthropic:claude-sonnet-5-6"),
        ("desktop:copilot/claude-sonnet-5.5", [ANTHROPIC, OPENAI], "openai:gpt-6.2-sol"),
        ("custom-1:llama3.2", [OWN_SERVER, GEMINI], "gemini:gemini-3.8-flash"),
    ],
)
def test_another_companys_ai_checks_first_once_it_may(worker: str, offers: list[Offer], expected: str) -> None:
    chosen = choose_checkers(worker, offers, EVERYONE)
    assert (chosen.ready[0].model_id, chosen.ready[0].same_company) == (expected, False)
    assert chosen.offer is None
    # And without a yes, it's never among those asked.
    assert expected not in [choice.model_id for choice in choose_checkers(worker, offers).ready]


@pytest.mark.parametrize(
    ("worker", "offers", "expected"),
    [
        ("anthropic:claude-sonnet-5-6", [ANTHROPIC, OPENAI], "anthropic:claude-opus-5-5"),
        ("openai:gpt-6.1-sol", [OPENAI, ANTHROPIC], "openai:gpt-6.1-terra"),  # another line before another version
        ("desktop:claude-code/default", [ANTHROPIC, OPENAI], "anthropic:claude-sonnet-5-6"),
        ("openrouter:anthropic/claude-opus-5.5", [OPENROUTER], "openrouter:anthropic/claude-sonnet-5.6"),
    ],
)
def test_until_someone_says_yes_its_another_model_of_the_same_company(
    worker: str, offers: list[Offer], expected: str
) -> None:
    nobody: list[str] = []
    answers: list[list[str] | None] = [None, nobody]
    for allowed in answers:
        ready = choose_checkers(worker, offers, allowed).ready
        assert [choice.model_id for choice in ready][:1] == [expected]
        assert all(choice.same_company for choice in ready)


def test_a_yes_is_for_the_company_it_named_and_no_other() -> None:
    offers = [ANTHROPIC, OPENAI, GEMINI, OPENROUTER]
    ready = choose_checkers("anthropic:claude-sonnet-5-6", offers, ["google"]).ready
    assert [choice.reader for choice in ready] == ["google", "anthropic"]
    # Through OpenRouter, two companies read it: a yes to OpenAI alone doesn't cover that.
    ready = choose_checkers("anthropic:claude-sonnet-5-6", [OPENROUTER], ["openai"]).ready
    assert ready == []


def test_a_provider_that_runs_others_models_itself_needs_no_yes_for_its_own_work() -> None:
    (first, *_) = choose_checkers("groq:openai/gpt-oss-120b", [GROQ]).ready
    assert (first.model_id, first.company, first.reader) == ("groq:qwen/qwen3.8-27b", "Alibaba", "groq")


def test_the_offer_names_the_company_and_stops_once_anyone_answered() -> None:
    offers = [ANTHROPIC, OPENAI, GEMINI]
    offer = choose_checkers("anthropic:claude-sonnet-5-6", offers).offer
    assert offer is not None and (offer.name, offer.reader, offer.reader_name) == ("GPT", "openai", "OpenAI")
    assert choose_checkers("anthropic:claude-sonnet-5-6", offers, []).offer is None  # No is an answer too
    assert choose_checkers("anthropic:claude-sonnet-5-6", [ANTHROPIC]).offer is None  # nobody to offer
    through = choose_checkers("anthropic:claude-sonnet-5-6", [OPENROUTER]).offer
    assert through is not None and through.reader_name == "OpenAI through OpenRouter"


@pytest.mark.parametrize(
    ("worker", "offers"),
    [
        ("anthropic:claude-sonnet-5-6", []),
        ("anthropic:claude-sonnet-5-6", [OWN_SERVER]),
        ("anthropic:claude-sonnet-5-6", [Offer("anthropic", "anthropic", {"claude-sonnet-5-6": "Claude Sonnet 5.6"})]),
        ("anthropic:claude-sonnet-5-6", [OPENAI, GEMINI]),
        ("custom-1:llama3.2", [OPENAI]),  # work kept on their own server stays there
        ("desktop:copilot/claude-sonnet-5.5", [ANTHROPIC]),  # GitHub's, whoever made the model
        ("openai:gpt-6.2-sol", [Offer("openai", "openai", {"gpt-image-2": "Images"})]),
        # Open-weight models: OpenRouter has whoever is free serve them, and not their maker.
        ("openrouter:openai/gpt-oss-120b", [EVERYTHING]),
        ("openrouter:openai/gpt-oss-20b:free", [EVERYTHING]),
        ("openrouter:google/gemma-4-31b-it", [EVERYTHING]),
        # Someone else's model with a known name in it, or a name we don't know: nobody can say who served it.
        ("openrouter:acme/claude-gpt-6-gemini-merge", [EVERYTHING]),
        ("openrouter:openai/something-new", [EVERYTHING]),
        ("openrouter:openrouter/auto", [EVERYTHING]),
    ],
)
def test_else_nobody(worker: str, offers: list[Offer]) -> None:
    assert choose_checkers(worker, offers).ready == []


def test_through_openrouter_only_models_their_makers_serve_may_check() -> None:
    """Else a yes to "OpenAI through OpenRouter" would let a company nobody named read the work."""
    for model in CHECKERS["openrouter"]:
        maker = choose_checkers(f"openrouter:{model}", [EVERYTHING]).already
        assert maker == f"openrouter/{model.partition('/')[0]}"


def test_when_a_providers_list_cant_be_read_our_first_choices_are_tried() -> None:
    chosen = choose_checkers("anthropic:claude-sonnet-5-6", [Offer("openai", "openai", None)], ["openai"])
    assert [choice.model_id for choice in chosen.ready] == ["openai:gpt-6.2-sol"]


def test_the_next_best_follows_in_case_the_first_cant_be_reached() -> None:
    choices = choose_checkers("anthropic:claude-sonnet-5-6", [GEMINI, ANTHROPIC, OPENAI], EVERYONE).ready
    assert [choice.name for choice in choices] == ["GPT", "Gemini", "Claude"]
    assert CheckerChoice.from_json(choices[0].as_json()) == choices[0]


def test_the_settings_list_everyone_who_could_read_the_work() -> None:
    readers = [choice.reader for choice in readers_offered([OPENROUTER, GROQ, ANTHROPIC, OPENAI, OWN_SERVER])]
    assert readers == ["anthropic", "openai", "openrouter/anthropic", "openrouter/openai", "groq"]
    assert reader_name("groq") == "Groq"


@pytest.mark.parametrize(
    ("model_id", "company"),
    [
        ("groq:llama-3.3-70b-versatile", "Meta"),
        ("openai:o3", "OpenAI"),
        ("openrouter:x-ai/grok-5", "xAI"),
        ("openrouter:openrouter/auto", None),
        ("desktop:opencode/default", None),
        ("desktop:antigravity/default", "Google"),
        ("custom-1:my-finetune", None),
        ("", None),
    ],
)
def test_who_made_a_model(model_id: str, company: str | None) -> None:
    found = company_of(model_id)
    assert (found.name if found else None) == company
