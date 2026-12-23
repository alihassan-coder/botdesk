"""Models & keys without HTTP routes: encryption, the SSRF guard, adapters, the cache, and which
key a run uses."""

import asyncio
import uuid
from typing import Any

import httpx
import httpx2
import openai
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from src.core.config import Settings
from src.core.database import utcnow
from src.core.secrets import SecretBox, SecretUnreadable, build_secret_box
from src.core.url_guard import UnsafeUrl, check_base_url
from src.model_providers import ModelInfo, Pricing, ProviderError, adapter_for, scrub
from src.model_providers.preferred import PREFERRED
from src.models import ProviderCredential
from src.runtime.chat_model import ModelResolver, ModelUnavailable, StandInModel, describe_model_error
from src.services import provider_service
from src.services.model_catalog import ModelCatalog
from src.services.provider_service import ProviderAccess
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up

# Encryption


def test_keys_round_trip_and_only_the_same_secret_reads_them() -> None:
    box = SecretBox("a long random secret for tests")
    token = box.encrypt("sk-live-123456")
    assert "sk-live-123456" not in token
    assert box.decrypt(token) == "sk-live-123456"
    assert box.encrypt("sk-live-123456") != token  # a fresh IV each time
    with pytest.raises(SecretUnreadable):
        SecretBox("another secret").decrypt(token)
    assert "secret" not in repr(box)


STRONG_SECRET = "a-random-secret-of-at-least-32-characters"


def test_production_refuses_to_start_without_a_secret_key() -> None:
    with pytest.raises(RuntimeError, match="SECRET_KEY is not set"):
        build_secret_box(Settings(environment="production", _env_file=None))
    development = build_secret_box(Settings(environment="development", _env_file=None))
    assert development.decrypt(build_secret_box(Settings(environment="test", _env_file=None)).encrypt("x")) == "x"


def test_an_unset_environment_fails_closed_without_a_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """ENVIRONMENT left out reads as development, but a forgotten setting mustn't put a real
    server on the public development key."""
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY is not set"):
        build_secret_box(Settings(_env_file=None))
    assert build_secret_box(Settings(secret_key=SecretStr(STRONG_SECRET), _env_file=None))


def test_a_short_secret_key_is_refused_outside_development_and_test() -> None:
    with pytest.raises(RuntimeError, match="too short"):
        build_secret_box(Settings(environment="production", secret_key=SecretStr("short-secret"), _env_file=None))
    assert build_secret_box(Settings(environment="production", secret_key=SecretStr(STRONG_SECRET), _env_file=None))
    assert build_secret_box(Settings(environment="development", secret_key=SecretStr("short"), _env_file=None))


def test_rotating_the_secret_key_keeps_saved_keys_readable() -> None:
    old_secret = "the-old-secret-key-of-32-characters-or-more"
    saved = SecretBox(old_secret).encrypt("sk-saved-before-rotation")
    settings = Settings(
        environment="production",
        secret_key=SecretStr(STRONG_SECRET),
        secret_key_old=SecretStr(f"an-even-older-one, {old_secret}"),
        _env_file=None,
    )
    box = build_secret_box(settings)
    assert box.decrypt(saved) == "sk-saved-before-rotation"
    # Saving again encrypts with the new key: the old one alone can't read it any more.
    resaved = box.encrypt(box.decrypt(saved))
    assert SecretBox(STRONG_SECRET).decrypt(resaved) == "sk-saved-before-rotation"
    with pytest.raises(SecretUnreadable):
        SecretBox(old_secret).decrypt(resaved)


# The SSRF guard


async def test_only_http_and_https_addresses_without_passwords() -> None:
    for url in ("ftp://example.com/v1", "file:///etc/passwd", "localhost:11434", "http://"):
        with pytest.raises(UnsafeUrl, match="http"):
            await check_base_url(url, allow_private=True)
    with pytest.raises(UnsafeUrl, match="user name"):
        await check_base_url("https://me:secret@example.com/v1", allow_private=True)
    assert await check_base_url(" http://localhost:11434/v1/ ", allow_private=True) == "http://localhost:11434/v1"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434/v1",
        "http://10.0.0.5/v1",
        "http://192.168.1.20:8000/v1",
        "http://169.254.169.254/latest",  # cloud metadata
        "http://[::1]:8000/v1",
        "http://100.64.0.1/v1",  # carrier-grade NAT
        "http://0.0.0.0/v1",
    ],
)
async def test_private_addresses_are_refused_unless_allowed(url: str) -> None:
    with pytest.raises(UnsafeUrl, match="private network"):
        await check_base_url(url, allow_private=False)
    assert await check_base_url(url, allow_private=True) == url


async def test_host_names_are_checked_by_what_they_resolve_to() -> None:
    async def private(_host: str) -> list[str]:
        return ["93.184.216.34", "10.1.2.3"]  # one private address is enough to refuse

    async def public(_host: str) -> list[str]:
        return ["93.184.216.34"]

    async def missing(_host: str) -> list[str]:
        raise OSError("no such host")

    with pytest.raises(UnsafeUrl, match="private network"):
        await check_base_url("https://sneaky.example/v1", allow_private=False, resolve=private)
    assert await check_base_url("https://models.example/v1", allow_private=False, resolve=public)
    with pytest.raises(UnsafeUrl, match="couldn't find"):
        await check_base_url("https://nowhere.example/v1", allow_private=False, resolve=missing)


def test_private_model_urls_are_refused_everywhere_unless_asked() -> None:
    for environment in ("development", "test", "production"):
        assert not Settings(environment=environment, _env_file=None).allow_private_model_urls
    assert Settings(environment="development", allow_private_model_urls=True, _env_file=None).allow_private_model_urls


async def test_a_custom_server_on_a_private_address_is_refused(providers: FakeProviders) -> None:
    catalog = ModelCatalog(httpx.AsyncClient(transport=httpx.MockTransport(providers.handle)), allow_private_urls=False)
    local = ProviderAccess("custom-1", "custom", "Ollama", "", base_url="http://127.0.0.1:11434/v1")
    with pytest.raises(UnsafeUrl):
        await catalog.fetch(local)
    assert providers.requests == []  # never called


# Adapters


async def _list(kind: str, body: object) -> list[ModelInfo]:
    async def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        return await adapter_for(kind).list_models(http, "key", None)  # type: ignore[arg-type]


async def test_openrouter_keeps_names_context_and_prices_per_million_tokens() -> None:
    body = {
        "data": [
            {
                "id": "anthropic/claude-opus-5.5",
                "name": "Anthropic: Claude Opus 5.5",
                "context_length": 1_000_000,
                "pricing": {"prompt": "0.000005", "completion": "0.000025"},
            },
            {"id": "openrouter/auto", "name": "Auto Router", "context_length": 2_000_000, "pricing": {"prompt": "-1"}},
        ]
    }
    claude, auto = await _list("openrouter", body)
    assert claude == ModelInfo("anthropic/claude-opus-5.5", "Anthropic: Claude Opus 5.5", 1_000_000, Pricing(5.0, 25.0))
    assert auto.pricing is None  # "it varies"


async def test_anthropic_says_how_much_each_model_reads_and_writes() -> None:
    rows = [
        {"id": "claude-opus-5-6", "max_input_tokens": 1_000_000, "max_tokens": 128_000},
        {"id": "claude-next", "max_input_tokens": None, "max_tokens": None},  # it may not know
    ]
    known, unknown = await _list("anthropic", {"data": rows})
    assert (known.context_window, known.max_output) == (1_000_000, 128_000)
    assert (unknown.context_window, unknown.max_output) == (None, None)


@pytest.mark.parametrize(
    ("model", "listed", "told"),
    [
        ("claude-sonnet-5-6", 128_000, 128_000),
        ("claude-sonnet-5-6", None, 64_000),  # LangChain doesn't know it: it would say 4,096
        ("claude-opus-5-6", None, 64_000),
        ("claude-haiku-4-5", None, 64_000),  # LangChain knows it
    ],
)
def test_claude_is_told_it_may_write_a_whole_answer(model: str, listed: int | None, told: int) -> None:
    """Anthropic counts thinking too: at 4,096, a long answer or a file being saved stopped in the middle."""
    claude = adapter_for("anthropic").chat_model(model, "test-anthropic-not-real-1234", None, max_output=listed)
    assert isinstance(claude, ChatAnthropic)
    assert claude._get_request_payload("Write the report")["max_tokens"] == told


async def test_gemini_keeps_chat_models_and_drops_the_models_prefix() -> None:
    body = {
        "data": [
            {"id": "models/gemini-3-pro"},
            {"id": "models/gemini-embedding-001"},
            {"id": "models/imagen-4.0-generate-001"},
            {"id": "models/gemini-2.5-flash-preview-tts"},
        ]
    }
    assert [m.model for m in await _list("gemini", body)] == ["gemini-3-pro"]


def test_only_openai_itself_is_asked_through_its_responses_api() -> None:
    """LangChain moves models with OpenAI-like names there by itself; other servers may not have it."""
    for kind in ("openrouter", "groq", "gemini", "custom"):
        chat = adapter_for(kind).chat_model("gpt-5.3-codex", "test-key-not-real-1234", "https://models.example/v1")
        assert isinstance(chat, ChatOpenAI)
        assert chat._use_responses_api({"tools": [{"type": "function"}]}) is False


async def test_provider_errors_never_carry_the_key() -> None:
    key = "sk-proj-SECRET00000000000000000000"

    async def refuse(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {key}"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as http:
        with pytest.raises(ProviderError) as caught:
            await adapter_for("openai").list_models(http, key, None)
    assert key not in str(caught.value)
    assert str(caught.value) == "401: Incorrect API key provided: [key]"


def test_scrub_removes_key_like_text_and_keeps_messages_short() -> None:
    assert scrub("bad key sk-ant-api03-abc123xyz, skipping") == "bad key [key], skipping"
    assert scrub("AIzaSyD-0123456789abcdef is wrong") == "[key] is wrong"
    assert len(scrub("x " * 500)) == 200


def test_run_errors_never_carry_the_key_whatever_its_format() -> None:
    """A custom server's key can look like anything, so the pattern scrub can't be relied on:
    the key the failed request sent is taken out exactly."""
    key = "my-ollama-pass"  # matches no key pattern
    headers = {"Authorization": f"Bearer {key}"}
    request = httpx.Request("POST", "https://models.example/v1/chat/completions", headers=headers)

    class ServerError(Exception):
        def __init__(self, message: str) -> None:
            super().__init__(message)
            self.request = request

    try:
        try:
            raise ServerError(f"upstream said: bad token {key}")
        except ServerError as cause:
            raise RuntimeError(f"wrapped: {cause}") from cause  # how LangChain re-raises
    except RuntimeError as error:
        message = describe_model_error(error)
    assert key not in message
    assert message == "The model couldn't reply: wrapped: upstream said: bad token [key]"
    explicit = describe_model_error(Exception("echo hunter2-pass"), "hunter2-pass")
    assert explicit == "The model couldn't reply: echo [key]"


def test_run_errors_say_what_to_do() -> None:
    class AuthError(Exception):
        status_code = 401

    assert "refused the API key" in describe_model_error(AuthError("Incorrect API key provided: sk-abc12345"))
    tools = describe_model_error(Exception("Error code: 400 - model does not support tools"))
    assert tools == "This model can't use tools. Pick another model in the bot's settings."
    other = describe_model_error(Exception("boom with gsk_abcdefghij123"))
    assert other == "The model couldn't reply: boom with [key]"


class _Status(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def test_the_errors_bots_hit_most_say_what_to_change() -> None:
    # Real messages from providers (Groq, OpenAI, Anthropic, Gemini).
    too_large = describe_model_error(
        _Status(
            413,
            "Error code: 413 - Request too large for model `openai/gpt-oss-120b` "
            "on tokens per minute (TPM): Limit 8000, Requested 63453",
        )
    )
    assert too_large.startswith("This request is too big for the model")
    assert "Tools tab" in too_large

    too_many_tools = describe_model_error(_Status(400, "Error code: 400 - 'tools' : maximum number of items is 128"))
    assert (
        too_many_tools
        == "This bot has more tools than the model accepts (128 at most). Switch some off in its Tools tab."
    )

    for long in (
        "This model's maximum context length is 128000 tokens",
        "prompt is too long: 230000 tokens > 200000 maximum",
    ):
        assert describe_model_error(_Status(400, long)).startswith(
            "The chat and the bot's tools are longer than this model can read"
        )

    for down in (
        _Status(503, "Service Unavailable"),
        _Status(529, "Overloaded"),
        _Status(500, "Internal server error"),
    ):
        assert describe_model_error(down) == "The model provider had a problem on its side. Try again in a moment."


def test_openrouter_and_gemini_wordings_are_understood_too() -> None:
    no_tool_endpoint = _Status(404, "No endpoints found that support tool use. Try disabling tools.")
    assert (
        describe_model_error(no_tool_endpoint)
        == "This model can't use tools. Pick another model in the bot's settings."
    )
    gemini_too_long = _Status(
        400, "The input token count (1048577) exceeds the maximum number of tokens allowed (1048576)."
    )
    assert describe_model_error(gemini_too_long).startswith(
        "The chat and the bot's tools are longer than this model can read"
    )


def _rate_limited(
    message: str, *, headers: dict[str, str] | None = None, code: str = "rate_limit_exceeded"
) -> Exception:
    """What the OpenAI SDK raises on a 429 (Groq, OpenAI and Gemini all answer BotDesk through it)."""
    body = {"message": message, "type": "tokens", "code": code}
    request = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx2.Response(429, headers=headers or {}, request=request)
    return openai.RateLimitError(f"Error code: 429 - {{'error': {body}}}", response=response, body=body)


def test_a_rate_limit_says_how_long_the_provider_asks_to_wait() -> None:
    # The provider SDKs already wait out a short limit; what ends a run says when to try again.
    groq_minute = _rate_limited(
        "Rate limit reached for model `llama-3.3-70b-versatile` in organization `org_test` service tier `on_demand` "
        "on tokens per minute (TPM): Limit 12000, Used 11500, Requested 1200. Please try again in 3.5s.",
        headers={"retry-after": "8"},  # the header is read first
    )
    assert describe_model_error(groq_minute) == (
        "The model provider says we're over its rate limit. Try again in 8 seconds, "
        "or pick another model in the bot's settings."
    )
    groq_day = _rate_limited(
        "Rate limit reached for model `llama-3.3-70b-versatile` in organization `org_test` service tier `on_demand` "
        "on requests per day (RPD): Limit 1000, Used 1000, Requested 1. Please try again in 14m24.5s."
    )
    assert "Try again in 15 minutes," in describe_model_error(groq_day)
    gemini_body = [
        {
            "error": {
                "code": 429,
                "message": "You exceeded your current quota, please check your plan and billing details.\n"
                "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
                "limit: 10\nPlease retry in 25.418377337s.",
                "status": "RESOURCE_EXHAUSTED",
            }
        }
    ]
    gemini = openai.RateLimitError(
        f"Error code: 429 - {gemini_body}",
        response=httpx2.Response(429, request=httpx2.Request("POST", "https://generativelanguage.googleapis.com")),
        body=gemini_body,
    )
    assert "Try again in 26 seconds," in describe_model_error(gemini)


@pytest.mark.parametrize(
    ("said", "words"),
    [
        ("502ms", "1 second"),
        ("7.56s", "8 seconds"),
        ("1m12.5s", "73 seconds"),
        ("14m24.5s", "15 minutes"),
        ("2h3m1.2s", "2 hours 4 minutes"),
    ],
)
def test_the_wait_is_said_in_words_people_read(said: str, words: str) -> None:
    error = _rate_limited(f"Rate limit reached on tokens per minute (TPM). Please try again in {said}.")
    assert f"Try again in {words}," in describe_model_error(error)
    capitalised = _rate_limited(f"Rate limit reached on tokens per minute (TPM). Try again in {said}.")
    assert f"Try again in {words}," in describe_model_error(capitalised)


def test_a_key_out_of_credit_is_not_told_to_wait() -> None:
    out_of_credit = _rate_limited(
        "You exceeded your current quota, please check your plan and billing details.",
        code="insufficient_quota",
        headers={"retry-after": "20"},  # waiting won't bring credit back
    )
    assert describe_model_error(out_of_credit) == (
        "The model provider says this API key is out of credit or over its plan's quota. Add credit with the "
        "provider, or use another key in Settings → Models & keys."
    )
    no_hint = _rate_limited("Too many requests")
    assert describe_model_error(no_hint) == (
        "The model provider says we're over its rate limit or quota. Try again in a little while."
    )


@pytest.mark.parametrize(("retry_after", "requests"), [("0.01", 3), ("3600", 1)], ids=["short", "an-hour"])
async def test_claude_waits_out_a_short_rate_limit_but_never_an_hour(
    monkeypatch: pytest.MonkeyPatch, retry_after: str, requests: int
) -> None:
    """The Anthropic SDK waits as long as `retry-after` asks, even hours, with the run silent all the
    while. BotDesk's Claude client waits at most two minutes, like the OpenAI SDK; past that the run
    ends at once and says when to try again."""
    import anthropic

    from src.model_providers import anthropic_chat

    sent: list[httpx2.Request] = []

    def rate_limited(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        error = {"type": "rate_limit_error", "message": "This request would exceed your rate limit."}
        return httpx2.Response(429, headers={"retry-after": retry_after}, json={"type": "error", "error": error})

    def on_fake_network(**kwargs: Any) -> anthropic.DefaultAsyncHttpxClient:
        return anthropic.DefaultAsyncHttpxClient(**kwargs, transport=httpx2.MockTransport(rate_limited))

    monkeypatch.setattr(anthropic_chat, "_NoRedirectAsyncClient", on_fake_network)
    claude = adapter_for("anthropic").chat_model("claude-sonnet-5-5", "test-anthropic-not-real-1234", None)
    with pytest.raises(anthropic.RateLimitError) as raised:
        async with asyncio.timeout(10):
            await claude.ainvoke("Hello")
    assert len(sent) == requests
    if retry_after == "3600":
        assert "Try again in 60 minutes," in describe_model_error(raised.value)


def test_the_claude_models_botdesk_picks_are_ones_anthropic_still_serves() -> None:
    """Bots that don't name a model use the one BotDesk picks. The Anthropic SDK lists the models it
    retires, with the date they stop: we must never pick one of them (claude-sonnet-4-5 stopped on
    2026-11-30). After an SDK upgrade this fails if one of ours is on its way out."""
    from anthropic.resources.messages.messages import DEPRECATED_MODELS

    retired = {model: DEPRECATED_MODELS[model] for model in PREFERRED["anthropic"] if model in DEPRECATED_MODELS}
    assert not retired, f"Take these out of model_providers/preferred.py: {retired}"


def test_only_a_model_that_cant_use_tools_is_called_one() -> None:
    # A tool's schema the provider didn't accept is not "this model can't use tools".
    schema = describe_model_error(
        _Status(400, "Invalid schema for function 'notion_search': tools[57] 'format' is not supported")
    )
    assert schema != "This model can't use tools. Pick another model in the bot's settings."
    assert schema.startswith("The model couldn't reply:")


# The cache


async def test_the_cache_expires_and_follows_key_changes(providers: FakeProviders) -> None:
    providers.answer("api.groq.com", {"data": [{"id": "llama-3.3-70b-versatile"}]})
    now = [1000.0]
    http = httpx.AsyncClient(transport=httpx.MockTransport(providers.handle))
    catalog = ModelCatalog(http, allow_private_urls=False, ttl_seconds=600, clock=lambda: now[0])
    org = uuid.uuid4()
    groq = ProviderAccess("groq", "groq", "Groq", "gsk_one")

    await catalog.models(org, groq)
    await catalog.models(org, groq)
    assert providers.calls_to("api.groq.com") == 1
    await catalog.models(uuid.uuid4(), groq)  # another organization has its own entry
    assert providers.calls_to("api.groq.com") == 2
    await catalog.models(org, ProviderAccess("groq", "groq", "Groq", "gsk_two"))  # a replaced key
    assert providers.calls_to("api.groq.com") == 3
    now[0] += 601
    await catalog.models(org, ProviderAccess("groq", "groq", "Groq", "gsk_two"))
    assert providers.calls_to("api.groq.com") == 4


# Which key a run uses


def _key_of(model: ChatOpenAI) -> str:
    assert isinstance(model.openai_api_key, SecretStr)
    return model.openai_api_key.get_secret_value()


async def test_a_run_uses_the_org_key_then_the_server_key_then_the_stand_in(providers: FakeProviders) -> None:
    settings = TEST_SETTINGS.model_copy(
        update={"openai_api_key": SecretStr("sk-from-the-environment"), "lend_server_keys": True}
    )
    async with api_client(settings, providers) as (app, client):
        me = await sign_up(client)
        org_id = uuid.UUID(me["organizations"][0]["id"])
        resolve = ModelResolver(settings, app.state.sessionmaker, app.state.secrets)

        from_env = await resolve(org_id, "openai:gpt-5.5")
        assert isinstance(from_env, ChatOpenAI)
        assert _key_of(from_env) == "sk-from-the-environment"
        assert isinstance(await resolve(org_id, "anthropic:claude-opus-5-5"), StandInModel)
        default = await resolve(org_id, "")  # the default is a model of the provider that has a key
        assert isinstance(default, ChatOpenAI)
        assert default.model_name == PREFERRED["openai"][0]

        async with app.state.sessionmaker() as db:
            for kind, key in (("openai", "sk-org-openai-key"), ("anthropic", "sk-ant-org-key")):
                connection = ProviderAccess(kind, kind, kind, key)  # type: ignore[arg-type]
                await provider_service.save_credential(
                    db,
                    org_id=org_id,
                    user_id=uuid.UUID(me["user"]["id"]),
                    connection=connection,
                    secrets=app.state.secrets,
                    verified_at=utcnow(),
                )
            await db.commit()

        from_org = await resolve(org_id, "openai:gpt-5.5")
        assert isinstance(from_org, ChatOpenAI)
        assert _key_of(from_org) == "sk-org-openai-key"
        claude = await resolve(org_id, "anthropic:claude-opus-5-5")
        assert isinstance(claude, ChatAnthropic)
        assert claude.anthropic_api_key.get_secret_value() == "sk-ant-org-key"

        # Another organization doesn't get this one's keys.
        assert isinstance(await resolve(uuid.uuid4(), "anthropic:claude-opus-5-5"), StandInModel)

        # A key saved under another SECRET_KEY can't be read: the run fails with a clear message.
        other_box = ModelResolver(settings, app.state.sessionmaker, SecretBox("a different secret"))
        with pytest.raises(ModelUnavailable, match="can't be read"):
            await other_box(org_id, "openai:gpt-5.5")


async def test_a_run_tells_claude_how_much_its_provider_lets_it_write(providers: FakeProviders) -> None:
    lent = {"anthropic_api_key": SecretStr("test-anthropic-not-real-1234"), "lend_server_keys": True}
    settings = TEST_SETTINGS.model_copy(update=lent)
    async with api_client(settings, providers) as (app, _):
        org_id, catalog = uuid.uuid4(), app.state.models
        key = ProviderAccess("anthropic", "anthropic", "Anthropic", "test-anthropic-not-real-1234")
        catalog.remember(org_id, key, [ModelInfo("claude-opus-5-6", "Claude Opus 5.6", max_output=100_000)])
        resolve = ModelResolver(settings, app.state.sessionmaker, app.state.secrets, catalog)

        listed = await resolve(org_id, "anthropic:claude-opus-5-6")
        unlisted = await resolve(org_id, "anthropic:claude-sonnet-5-6")

        assert isinstance(listed, ChatAnthropic) and isinstance(unlisted, ChatAnthropic)
        assert (listed.max_tokens, unlisted.max_tokens) == (100_000, 64_000)


async def test_two_first_saves_at_once_end_as_one_key_not_a_500(
    providers: FakeProviders, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two admins save the first OpenAI key at the same moment: both look, find no row, and
    insert. The second insert hits the unique index and becomes an update of the first row."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org_id, user_id = uuid.UUID(me["organizations"][0]["id"]), uuid.UUID(me["user"]["id"])

        async def save(key: str) -> ProviderCredential:
            async with app.state.sessionmaker() as db:
                saved = await provider_service.save_credential(
                    db,
                    org_id=org_id,
                    user_id=user_id,
                    connection=ProviderAccess("openai", "openai", "OpenAI", key),
                    secrets=app.state.secrets,
                    verified_at=utcnow(),
                )
                await db.commit()
                return saved

        await save("sk-first-admins-key-1111")
        real_find = provider_service.find_credential
        looks = 0

        async def did_not_see_it_yet(*args: Any, **kwargs: Any) -> ProviderCredential | None:
            nonlocal looks
            looks += 1
            return None if looks == 1 else await real_find(*args, **kwargs)  # the look before the insert

        monkeypatch.setattr(provider_service, "find_credential", did_not_see_it_yet)
        second = await save("sk-second-admins-key-2222")
        assert looks == 2  # it did insert, hit the index, and looked again
        assert second.key_hint == "2222"
        async with app.state.sessionmaker() as db:
            rows = await real_find(db, org_id, provider_service.Target("openai"))
            assert rows is not None and rows.key_hint == "2222"
            assert len(await provider_service.list_credentials(db, org_id)) == 1
