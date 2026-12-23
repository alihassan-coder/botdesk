"""Claude's chat model: LangChain's `ChatAnthropic` with BotDesk's HTTP rules.

Kept apart from `anthropic.py` because the Anthropic SDK takes seconds to import: it loads
the first time a run talks to Claude, not when the API starts.
"""

import asyncio
from functools import cached_property
from typing import Any

import anthropic
import httpx2
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import LanguageModelInput

from src.model_providers.base import CHAT_TIMEOUT
from src.model_providers.prompt_cache import CACHE_CONTROL, has_cache_points, with_cache_control

# The Anthropic SDK runs on httpx2 (and refuses httpx objects), so its timeout is its own type.
_SDK_TIMEOUT = anthropic.Timeout(**CHAT_TIMEOUT.as_dict())


# The longest wait a provider may ask for (`retry-after`) that the SDK sits out before trying again,
# as the OpenAI SDK does. The Anthropic SDK waits as long as asked, even hours, with the run silent;
# past this the call fails at once and the run says when to try again.
LONGEST_RETRY_WAIT_SECONDS = 120.0


def _asks_too_long(wait: float | None) -> bool:
    return wait is not None and wait > LONGEST_RETRY_WAIT_SECONDS


class _Client(anthropic.Client):
    def _should_retry(self, response: httpx2.Response) -> bool:
        return not _asks_too_long(self._parse_retry_after_header(response.headers)) and super()._should_retry(response)


class _AsyncClient(anthropic.AsyncClient):
    def _should_retry(self, response: httpx2.Response) -> bool:
        return not _asks_too_long(self._parse_retry_after_header(response.headers)) and super()._should_retry(response)


class _NoRedirectAsyncClient(anthropic.DefaultAsyncHttpxClient):
    """The SDK's client, closed when garbage-collected (like the SDK's own wrapper)."""

    def __del__(self) -> None:
        try:
            if not self.is_closed:
                asyncio.get_running_loop().create_task(self.aclose())
        except Exception:  # noqa: S110 - no running loop: nothing to close on
            pass


class SafeChatAnthropic(ChatAnthropic):
    """`ChatAnthropic` whose HTTP clients never follow redirects and always time out, and whose SDK
    clients wait at most LONGEST_RETRY_WAIT_SECONDS when a rate limit asks them to.

    The Anthropic SDK's clients follow redirects by default, and `ChatAnthropic` takes no HTTP
    client of its own, so these two properties (which build the SDK clients) are replaced.
    api.anthropic.com is a fixed public address, so this is for consistency with the other
    providers: no model call anywhere in BotDesk follows a redirect."""

    @cached_property
    def _client(self) -> anthropic.Client:
        params = {**self._client_params, "timeout": _SDK_TIMEOUT}
        http = anthropic.DefaultHttpxClient(base_url=params["base_url"], timeout=_SDK_TIMEOUT, follow_redirects=False)
        return _Client(**params, http_client=http)

    @cached_property
    def _async_client(self) -> anthropic.AsyncClient:
        params = {**self._client_params, "timeout": _SDK_TIMEOUT}
        http = _NoRedirectAsyncClient(base_url=params["base_url"], timeout=_SDK_TIMEOUT, follow_redirects=False)
        return _AsyncClient(**params, http_client=http)

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        """A prompt that will be sent again (`prompt_cache.py`) is kept: up to each of its marks, and up to its
        end, which Anthropic moves along as the run grows (the top-level `cache_control`)."""
        messages = self._convert_input(input_).to_messages()
        if has_cache_points(messages):
            messages = with_cache_control(messages)
            kwargs = {"cache_control": dict(CACHE_CONTROL), **kwargs}
        payload: dict[str, Any] = super()._get_request_payload(messages, stop=stop, **kwargs)
        return payload
