"""Why a pasted key didn't work, in words that say what to do next."""

from src.model_providers import BUILT_IN, ProviderError, spec_for
from src.services.provider_service import ProviderAccess

# How each provider's keys start: the usual mistake is pasting one provider's key into another's box.
_KEYS_START_WITH = {"sk-ant-": "anthropic", "sk-or-": "openrouter", "gsk_": "groq", "AIza": "gemini"}


def _whose_key(api_key: str) -> str | None:
    return next((kind for start, kind in _KEYS_START_WITH.items() if api_key.startswith(start)), None)


def why_it_failed(connection: ProviderAccess, error: ProviderError) -> str:
    return f"That key didn't work: {_reason(connection, error)}"


def _reason(connection: ProviderAccess, error: ProviderError) -> str:
    if connection.kind == "custom":
        return str(error)
    name, spec = connection.name, spec_for(connection.kind)
    if error.code == "provider_key_invalid":
        owner = _whose_key(connection.api_key)
        if owner and owner != connection.kind:
            return f"it looks like a key for {BUILT_IN[owner].name}, not {name}."
        return f"{name} doesn't accept it. Copy the whole key again from {spec.keys_page}, or make a new one there."
    if error.code == "provider_no_credit":
        return (
            f"{name} knows it, but the account has no credit left. Add some at {spec.billing_page}, "
            "then check the key again."
        )
    if error.status == 403:  # a country, an API that's switched off, a restricted key: only they know
        return f"{name} refused it ({str(error).rstrip('.')})."
    return f"{str(error).rstrip('.')}. Try again in a minute."
