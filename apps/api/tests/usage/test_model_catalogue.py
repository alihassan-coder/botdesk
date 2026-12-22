"""What the model list says about each model: which take images, which can work as a bot's model."""

import httpx
import pytest

from src.model_providers import ModelInfo, ProviderKind, adapter_for
from src.model_providers.vision import takes_images
from src.services.model_catalog import model_out


async def _list(kind: ProviderKind, rows: list[dict[str, object]]) -> dict[str, ModelInfo]:
    async def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": rows})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        return {info.model: info for info in await adapter_for(kind).list_models(http, "key", None)}


async def test_openrouter_says_which_models_take_images() -> None:
    models = await _list(
        "openrouter",
        [
            {
                "id": "anthropic/claude-sonnet-5.6",
                "architecture": {"input_modalities": ["text", "image", "file"]},
                "supported_parameters": ["max_tokens", "tools"],
            },
            {
                "id": "openai/gpt-oss-120b",
                "architecture": {"input_modalities": ["text"]},
                "supported_parameters": ["tools"],
            },
            {"id": "old/model"},  # says neither
        ],
    )
    assert {model: info.vision for model, info in models.items()} == {
        "anthropic/claude-sonnet-5.6": True,
        "openai/gpt-oss-120b": False,
        "old/model": None,
    }


async def test_openrouter_models_no_bot_can_work_with_are_left_out() -> None:
    models = await _list(
        "openrouter",
        [
            {"id": "openai/gpt-6.2-cyber", "supported_parameters": ["max_tokens"]},  # can't call tools
            {"id": "openai/gpt-6.2-sol:batch", "supported_parameters": ["tools"]},  # only for batches
            {"id": "openai/gpt-6.2-sol", "supported_parameters": ["tools"]},
        ],
    )
    assert list(models) == ["openai/gpt-6.2-sol"]


async def test_claude_says_it_itself() -> None:
    models = await _list(
        "anthropic",
        [
            {"id": "claude-sonnet-5-6", "capabilities": {"image_input": {"supported": True}}},
            {"id": "claude-text-only", "capabilities": {"image_input": {"supported": False}}},
            {"id": "claude-haiku-5-5", "capabilities": None},
        ],
    )
    assert [info.vision for info in models.values()] == [True, False, True]


@pytest.mark.parametrize(
    ("kind", "model", "sees"),
    [
        ("openai", "gpt-6.2-sol", True),
        ("openai", "gpt-4o-mini", True),
        ("openai", "gpt-3.5-turbo", False),
        ("openai", "gpt-4-0613", False),
        ("openai", "o3-mini", False),
        ("gemini", "gemini-helium", True),
        ("gemini", "gemma-3-1b-it", False),
        ("gemini", "gemma-4-31b-it", True),
        ("groq", "qwen/qwen3.8-27b", True),
        ("groq", "openai/gpt-oss-120b", False),
        ("custom", "llama3.2:latest", None),
    ],
)
def test_other_providers_models_are_known_by_family(kind: str, model: str, sees: bool | None) -> None:
    assert takes_images(kind, model) is sees


async def test_the_models_answer_carries_the_flag() -> None:
    models = await _list("openai", [{"id": "gpt-6.2-sol"}, {"id": "gpt-3.5-turbo"}])
    assert {model_out("openai", info).id: model_out("openai", info).vision for info in models.values()} == {
        "openai:gpt-6.2-sol": True,
        "openai:gpt-3.5-turbo": False,
    }
