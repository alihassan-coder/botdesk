"""Which models take images, for the providers whose model list doesn't say.

OpenRouter and Anthropic say it themselves; OpenAI, Gemini and Groq only give ids, so their model
pages were read instead (2026-12-22). A new model of a known family counts as its family does.
"""

import re

# OpenAI: every chat model since GPT-4 Turbo reads images, except these.
_OPENAI_TEXT_ONLY = re.compile(r"^(gpt-3\.5|gpt-4($|-\d|-32k)|o1-mini|o1-preview|o3-mini|gpt-oss)|cyber")
# Gemma reads images since its third generation; its smallest sizes are text only.
_GEMMA_TEXT_ONLY = re.compile(r"^gemma-([12]\b|3-(270m|1b))")
# Groq serves open models one by one: the ones whose page lists image input.
_GROQ_VISION = re.compile(r"qwen/qwen3\.8|muse-spark|llama-4-(scout|maverick)")


def takes_images(kind: str, model: str) -> bool | None:
    """True or False for a built-in provider's model, None when there's no telling (a custom server's
    model, or OpenRouter's, whose list says)."""
    model = model.removeprefix("models/").lower()
    if kind == "anthropic":
        return True  # every Claude model the API still serves
    if kind == "openai":
        return _OPENAI_TEXT_ONLY.search(model) is None
    if kind == "gemini":
        return _GEMMA_TEXT_ONLY.search(model) is None
    if kind == "groq":
        return _GROQ_VISION.search(model) is not None
    return None
