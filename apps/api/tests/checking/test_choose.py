"""Who checks whose work (ADR 0041 §2): another company's AI first, then another model of the same
company, else nobody."""

import pytest

from src.runtime.checking.choose import CheckerChoice, Offer, choose_checkers, company_of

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
OWN_SERVER = Offer("custom-1", "custom", {"llama3.2": "llama3.2"})


@pytest.mark.parametrize(
    ("worker", "offers", "expected"),
    [
        ("anthropic:claude-sonnet-5-6", [ANTHROPIC, OPENAI], "openai:gpt-6.2-sol"),
        ("openai:gpt-6.2-sol", [OPENAI, ANTHROPIC], "anthropic:claude-sonnet-5-6"),
        ("gemini:gemini-3.8-flash", [GEMINI, GROQ], "groq:openai/gpt-oss-120b"),
        ("groq:openai/gpt-oss-120b", [GROQ], "groq:qwen/qwen3.8-27b"),  # one provider, two companies' models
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
def test_another_companys_ai_checks_first(worker: str, offers: list[Offer], expected: str) -> None:
    first = choose_checkers(worker, offers)[0]
    assert (first.model_id, first.same_company) == (expected, False)


@pytest.mark.parametrize(
    ("worker", "offers", "expected"),
    [
        ("anthropic:claude-sonnet-5-6", [ANTHROPIC], "anthropic:claude-opus-5-5"),
        ("openai:gpt-6.1-sol", [OPENAI], "openai:gpt-6.1-terra"),  # another line before another version
        ("desktop:claude-code/default", [ANTHROPIC], "anthropic:claude-sonnet-5-6"),
    ],
)
def test_else_another_model_of_the_same_company_and_it_says_so(worker: str, offers: list[Offer], expected: str) -> None:
    first = choose_checkers(worker, offers)[0]
    assert (first.model_id, first.same_company) == (expected, True)


@pytest.mark.parametrize(
    ("worker", "offers"),
    [
        ("anthropic:claude-sonnet-5-6", []),
        ("anthropic:claude-sonnet-5-6", [OWN_SERVER]),
        ("anthropic:claude-sonnet-5-6", [Offer("anthropic", "anthropic", {"claude-sonnet-5-6": "Claude Sonnet 5.6"})]),
        ("openai:gpt-6.2-sol", [Offer("openai", "openai", {"gpt-image-2": "Images"})]),
    ],
)
def test_else_nobody(worker: str, offers: list[Offer]) -> None:
    assert choose_checkers(worker, offers) == []


def test_when_a_providers_list_cant_be_read_our_first_choice_is_tried() -> None:
    (first, *rest) = choose_checkers("anthropic:claude-sonnet-5-6", [Offer("openai", "openai", None)])
    assert first.model_id == "openai:gpt-6.2-sol" and rest == []


def test_the_next_best_follows_in_case_the_first_doesnt_answer() -> None:
    choices = choose_checkers("anthropic:claude-sonnet-5-6", [GEMINI, ANTHROPIC, OPENAI])
    assert [choice.name for choice in choices] == ["GPT", "Gemini", "Claude"]
    first = choices[0].as_json()
    assert (first["name"], first["model"], first["company"], first["sameCompany"]) == (
        "GPT",
        "GPT-6.2 Sol",
        "OpenAI",
        False,
    )
    assert CheckerChoice.from_json(first) == choices[0]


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
