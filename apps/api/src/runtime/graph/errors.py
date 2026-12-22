"""Why a run stops early: each error carries what people see and, where Continue can help, a code."""

from src.model_providers.problems import ProblemCode


class RunError(Exception):
    """A run can't go on. The message is shown to people as the run's error."""


class ModelCallFailed(RunError):
    """A model call failed. `backup_may_answer`: its provider or model can't serve us now (down, busy,
    over a limit, the key refused) and nothing reached the chat, so the bot's backup model may answer.
    `refusal`: the provider refused a tool call the model made, saying this, and nothing reached the
    chat, so the model may fix the call and try again. `too_big`: the provider refused the request for
    its size and nothing reached the chat, so a shorter one may be sent instead. `no_pictures`: the model
    doesn't take the pictures it was shown, so it may be asked without them. `code`: the run's error
    code, so the web can offer the button that fixes it (`model_providers/problems.py`)."""

    no_pictures = False

    def __init__(
        self,
        message: str,
        *,
        backup_may_answer: bool,
        refusal: str | None = None,
        too_big: bool = False,
        code: ProblemCode | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.backup_may_answer = backup_may_answer
        self.refusal = refusal
        self.too_big = too_big


class NoModel(RunError):
    """The bot has no model of its own and there's no default for whoever asked. The run fails at once
    with `code` "no_model", so the web can offer to add a key, or "provider_key_invalid" when there is
    a key but it can't be read."""

    def __init__(self, message: str, code: ProblemCode | None = "no_model") -> None:
        super().__init__(message)
        self.code = code


class LimitReached(RunError):
    """The run used its steps or its time, and its model gave no last answer either (`limit_stop.py`).
    It fails with `code` "limit", so the web can offer to carry on (Continue)."""

    code = "limit"


class BudgetReached(RunError):
    """The bot or its organization is out of budget this month. The run fails with `code` "budget",
    so the web can show the message with a way to raise the budget."""

    code = "budget"


class LocalAgentUnavailable(RunError):
    """No desktop of the run's requester could do its local turn (ADR 0033), and the bot has no backup
    model. The run fails with `code` "local_agent_unavailable", so the web can point at the backup model."""

    code = "local_agent_unavailable"


class RunStopped(Exception):
    """Someone pressed Stop."""
