"""Pasting a key tests it the way a bot will use it, and says in plain words what's wrong with it."""

import json
import uuid
from collections.abc import Callable

import httpx
import pytest

from src.model_providers.base import ModelInfo, Pricing
from src.model_providers.preferred import PREFERRED, preferred_model
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up

Handler = Callable[[httpx.Request], httpx.Response]


def provider(models: list[dict[str, object]], *, hello: httpx.Response | None = None, asked: list[str]) -> Handler:
    """Lists `models` to anyone, and answers a chat with `hello`. `asked` collects the models it was asked."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": models})
        asked.append(json.loads(request.content)["model"])
        return hello or httpx.Response(200, json={"choices": [{"message": {"content": "Hi."}}]})

    return answer


async def _paste(client: httpx.AsyncClient, kind: str, key: str) -> httpx.Response:
    me = await sign_up(client)
    return await client.put(f"/api/v1/orgs/{me['organizations'][0]['id']}/providers/{kind}", json={"apiKey": key})


async def test_a_working_key_is_tried_on_the_model_a_bot_would_use(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    asked: list[str] = []
    providers.answer("api.openai.com", handler=provider([{"id": "gpt-4o"}, {"id": "gpt-6.1-sol"}], asked=asked))
    assert (await _paste(client, "openai", "test-openai-key-not-real-1234")).status_code == 200
    assert asked == ["gpt-6.1-sol"]


@pytest.mark.parametrize(
    ("kind", "host", "listed", "refusal", "says"),
    [
        (
            "anthropic",
            "api.anthropic.com",
            "claude-sonnet-5-6",
            httpx.Response(
                400,
                json={
                    "type": "error",
                    "error": {
                        "type": "invalid_request_error",
                        "message": "Your credit balance is too low to access the Anthropic API.",
                    },
                },
            ),
            "Anthropic knows it, but the account has no credit left. Add some at platform.claude.com/settings/billing",
        ),
        (
            "openai",
            "api.openai.com",
            "gpt-6.2-sol",
            httpx.Response(429, json={"error": {"code": "credit_balance_exhausted", "message": "No credit."}}),
            "OpenAI knows it, but the account has no credit left.",
        ),
    ],
)
async def test_an_account_without_credit_is_told_so_and_nothing_is_saved(
    client: httpx.AsyncClient,
    providers: FakeProviders,
    kind: str,
    host: str,
    listed: str,
    refusal: httpx.Response,
    says: str,
) -> None:
    providers.answer(host, handler=provider([{"id": listed}], hello=refusal, asked=[]))
    refused = await _paste(client, kind, "test-key-not-real-1234")
    assert refused.status_code == 400
    assert says in refused.json()["detail"]
    org_id = (await client.get("/api/v1/auth/me")).json()["organizations"][0]["id"]
    listed_providers = (await client.get(f"/api/v1/orgs/{org_id}/providers")).json()
    assert not any(p["connected"] for p in listed_providers)


async def test_geminis_400_for_a_wrong_key_reads_like_any_wrong_key(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    body = {"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}
    providers.answer("generativelanguage.googleapis.com", body, status=400)
    refused = await _paste(client, "gemini", "test-gemini-key-not-real-1234")
    assert "Google Gemini doesn't accept it. Copy the whole key again" in refused.json()["detail"]


async def test_another_providers_key_is_recognised(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    providers.answer("api.openai.com", {"error": {"message": "Incorrect API key provided"}}, status=401)
    refused = await _paste(client, "openai", "gsk_test-not-real-1234")
    assert refused.json()["detail"] == "That key didn't work: it looks like a key for Groq, not OpenAI."


async def test_a_busy_model_says_nothing_about_the_key(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    busy = httpx.Response(503, json={"error": {"message": "Overloaded"}})
    providers.answer("api.groq.com", handler=provider([{"id": "openai/gpt-oss-120b"}], hello=busy, asked=[]))
    assert (await _paste(client, "groq", "gsk_test-not-real-1234")).status_code == 200


async def test_openrouter_is_asked_about_the_key_since_it_lists_its_models_to_anyone(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/key"):
            return httpx.Response(401, json={"error": {"message": "User not found.", "code": 401}})
        return httpx.Response(200, json={"data": [{"id": "openrouter/auto"}]})

    providers.answer("openrouter.ai", handler=answer)
    refused = await _paste(client, "openrouter", "sk-or-test-not-real-1234")
    assert "OpenRouter doesn't accept it." in refused.json()["detail"]


async def test_an_openrouter_account_that_never_paid_gets_the_free_models(providers: FakeProviders) -> None:
    asked: list[str] = []
    free, paid = {"prompt": "0", "completion": "0"}, {"prompt": "0.000002", "completion": "0.00001"}
    listing = provider(
        [{"id": "anthropic/claude-sonnet-5.6", "pricing": paid}, {"id": "openrouter/free", "pricing": free}],
        asked=asked,
    )

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"is_free_tier": True}})
        return listing(request)

    providers.answer("openrouter.ai", handler=answer)
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        assert (await _paste(client, "openrouter", "sk-or-test-not-real-1234")).status_code == 200
        assert asked == ["openrouter/free"]

        org_id = uuid.UUID((await client.get("/api/v1/auth/me")).json()["organizations"][0]["id"])
        listed = (await client.get(f"/api/v1/orgs/{org_id}/models")).json()
        assert [model["id"] for model in listed["models"]] == ["openrouter:openrouter/free"]
        assert listed["default"]["id"] == "openrouter:openrouter/free"
        # A member whose own account did pay runs the others: budgets still need their price.
        price = await app.state.runs.price_for(org_id, "openrouter:anthropic/claude-sonnet-5.6", None)
        assert price.pricing == Pricing(2.0, 10.0)


@pytest.mark.parametrize("when", ["listing", "asking"])
async def test_a_403_is_said_in_the_providers_words(
    client: httpx.AsyncClient, providers: FakeProviders, when: str
) -> None:
    """A country, an API that's switched off, a restricted key: not a wrong key."""
    disabled = httpx.Response(403, json={"error": {"message": "Generative Language API is disabled in project 123."}})
    if when == "listing":
        providers.answer("generativelanguage.googleapis.com", handler=lambda _: disabled)
        refused = await _paste(client, "gemini", "test-gemini-key-not-real-1234")
        assert refused.json()["detail"] == (
            "That key didn't work: Google Gemini refused it (403: Generative Language API is disabled in project 123)."
        )
    else:  # the list loaded, so the key is known: one model that says no doesn't refuse it
        answer = provider([{"id": "models/gemini-helium"}], hello=disabled, asked=[])
        providers.answer("generativelanguage.googleapis.com", handler=answer)
        assert (await _paste(client, "gemini", "test-gemini-key-not-real-1234")).status_code == 200


async def test_testing_a_key_during_an_outage_leaves_it_as_it_was(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    providers.answer("api.groq.com", handler=provider([{"id": "openai/gpt-oss-120b"}], asked=[]))
    assert (await _paste(client, "groq", "gsk_test-not-real-1234")).status_code == 200
    org_id = (await client.get("/api/v1/auth/me")).json()["organizations"][0]["id"]
    test = f"/api/v1/orgs/{org_id}/providers/groq/test"

    providers.answer("api.groq.com", {"error": {"message": "Overloaded"}}, status=503)
    outage = (await client.post(test)).json()
    assert (outage["ok"], outage["provider"]["status"]) == (False, "ok")
    assert "503: Overloaded" in outage["error"]

    providers.answer("api.groq.com", {"error": {"message": "Invalid API Key"}}, status=401)
    revoked = (await client.post(test)).json()
    assert (revoked["ok"], revoked["provider"]["status"]) == (False, "invalid")


def test_the_preferred_model_is_the_first_one_on_offer() -> None:
    def info(model: str) -> ModelInfo:
        return ModelInfo(model, model, pricing=Pricing(1.0, 2.0))

    newest, before = PREFERRED["anthropic"][:2]
    assert preferred_model("anthropic", [info(before), info(newest)]) == info(newest)
    assert preferred_model("anthropic", [info("claude-old"), info(before)]) == info(before)
    assert preferred_model("custom", [info("llama3.2"), info("qwen3")]) == info("llama3.2")
    assert preferred_model("openai", []) is None
    # The list can't be read just now: our first choice, but nobody knows a custom server's models.
    unread = preferred_model("gemini", None)
    assert unread is not None and unread.model == PREFERRED["gemini"][0]
    assert preferred_model("custom", None) is None


def test_a_custom_server_never_gets_a_model_that_cant_chat() -> None:
    def info(model: str) -> ModelInfo:
        return ModelInfo(model, model)

    others = [
        info(model)
        for model in ("nomic-embed-text", "all-minilm:l6-v2", "BAAI/bge-m3", "bge-reranker-v2", "intfloat/e5-large")
    ]
    assert preferred_model("custom", [*others, info("gemma4"), info("llama3.2")]) == info("gemma4")
    assert preferred_model("custom", others) is None
