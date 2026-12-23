"""The default model (ADR 0046): what a bot without a model of its own uses, for whoever asks it.

Decided each time a run starts, so a key added or removed today counts today:

1. the model the organization chose in Settings → Models & keys, when the person asking can use it;
2. the server's DEFAULT_MODEL_ID, the same way;
3. the best model of a provider the organization has a key for, then of one the person has their own
   key for;
4. the person's own AI tool on a plan, ready on their computer (ADR 0033): only when no key is there at
   all, so nobody's plan is spent while the organization pays for a model, and only for a message they
   wrote themselves, in a run that hasn't read outside text.

Never a provider without a key. Nothing left: no default, and the run says what to do.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.errors import AppError
from src.core.secrets import SecretBox
from src.model_providers import BUILT_IN, ModelInfo, ProviderError
from src.model_providers.preferred import preferred_model
from src.models import Organization
from src.models.desktop import LocalAgentModel, is_local_agent_model, parse_local_agent_model
from src.services import desktop_service, provider_service
from src.services.desktop_service import BotInChat
from src.services.model_catalog import ModelCatalog
from src.services.provider_service import ProviderAccess

# Which provider's model to pick when several are connected.
PROVIDER_ORDER = ("anthropic", "openai", "gemini", "openrouter", "groq", "custom")

ModelsOf = Callable[[ProviderAccess], Awaitable[Sequence[ModelInfo] | None]]
KnownModels = Callable[[ProviderAccess], Sequence[ModelInfo] | None]

# Which of a person's own local agents may be the default. "any": one somebody chose, or their plan by
# itself. "chosen": only one somebody chose. "none": keys only.
LocalAgents = Literal["any", "chosen", "none"]


@dataclass(frozen=True)
class DefaultModel:
    id: str  # "provider:model", or "desktop:<agent>/<model>"
    name: str
    # "organization": chosen in Settings (or by DEFAULT_MODEL_ID). "picked": BotDesk chose it.
    # "your_plan": the person's own AI tool, since there's no key.
    source: Literal["organization", "picked", "your_plan"]


@dataclass(frozen=True)
class Choices:
    """What there is to choose from, for one person in one organization."""

    chosen: Sequence[str] = ()  # models someone chose, first wins
    keys: Sequence[ProviderAccess] = ()  # the organization's
    own_keys: Sequence[ProviderAccess] = ()  # the person's, for providers the organization has none for
    agents: Sequence[LocalAgentModel] = ()  # their ready local agents, for when one was chosen
    plans: Sequence[LocalAgentModel] = ()  # those of them BotDesk may start by itself, best first
    unreadable: str | None = None  # why a saved key can't be used, ready to show


async def decide(choices: Choices, models_of: ModelsOf, known_models: KnownModels) -> DefaultModel | None:
    """The rule above. `models_of` asks a provider for its models now (None: it doesn't say).
    `known_models` is what we already know of them: a chosen model needs only its name, and no run
    should wait for a provider's list for that."""
    connected = {key.provider_id: key for key in (*choices.own_keys, *choices.keys)}
    for model_id in filter(None, choices.chosen):
        if is_local_agent_model(model_id):
            wanted = parse_local_agent_model(model_id)
            if wanted and any(agent.agent == wanted.agent for agent in choices.agents):
                return DefaultModel(model_id, _agent_model_name(wanted), "organization")
            continue
        provider_id, _, model = model_id.partition(":")
        if key := connected.get(provider_id):
            return DefaultModel(model_id, _name_in(known_models(key), model), "organization")
    for key in (*_best_first(choices.keys), *_best_first(choices.own_keys)):
        if best := preferred_model(key.kind, await models_of(key)):
            return DefaultModel(f"{key.provider_id}:{best.model}", best.name, "picked")
    # A key that can't be read is still a key: whoever added it finds out, instead of a plan starting.
    if choices.plans and not choices.unreadable:
        return DefaultModel(choices.plans[0].id, choices.plans[0].agent_name, "your_plan")
    return None


def _best_first(keys: Sequence[ProviderAccess]) -> list[ProviderAccess]:
    """A key whose last test failed is only tried when there's no other."""
    return sorted(keys, key=lambda key: (not key.working, PROVIDER_ORDER.index(key.kind)))


def _name_in(models: Sequence[ModelInfo] | None, model: str) -> str:
    return next((info.name for info in models or () if info.model == model), model)


def _agent_model_name(local: LocalAgentModel) -> str:
    return local.agent_name if local.model == "default" else f"{local.agent_name} · {local.model}"


async def choices_for(
    db: AsyncSession,
    settings: Settings,
    secrets: SecretBox,
    org_id: uuid.UUID,
    member_id: uuid.UUID | None,
    *,
    local_agents: LocalAgents = "any",
    chat: BotInChat | None = None,
) -> Choices:
    """What a run `member_id` asks for can use (None: nobody in particular, so only the organization's
    keys). Local agents only ever take a run's first step, and a plan nobody chose starts only for a
    message its owner wrote (`LocalAgents`). `chat`: where the run is, which decides the computer a turn goes to."""
    org = await db.get(Organization, org_id)
    chosen = [org.default_model_id or "" if org else "", settings.default_model_id]
    keys, unreadable = await provider_service.connections(db, org_id, settings, secrets)
    if member_id is None:
        return Choices(chosen, keys, unreadable=_first_problem(unreadable))
    own, own_unreadable = await provider_service.connections(db, org_id, settings, secrets, member_id=member_id)
    shared = {key.provider_id for key in keys}
    ready = await desktop_service.ready_agents(db, member_id, chat) if local_agents != "none" else []
    return Choices(
        chosen,
        keys,
        [key for key in own if key.provider_id not in shared],
        agents=[agent.model for agent in ready],
        plans=[agent.model for agent in ready if agent.on_a_plan] if local_agents == "any" else [],
        unreadable=_first_problem(unreadable | own_unreadable),
    )


def _first_problem(unreadable: Mapping[str, str]) -> str | None:
    for provider_id, why in unreadable.items():
        spec = BUILT_IN.get(provider_id)
        return f"{spec.name if spec else 'A custom server'}: {why}"
    return None


async def pick(org_id: uuid.UUID, choices: Choices, catalog: ModelCatalog | None) -> DefaultModel | None:
    """The default among `choices`, reading the providers' lists from the catalogue. It may ask a
    provider, so no transaction should be open."""

    async def models_of(key: ProviderAccess) -> Sequence[ModelInfo] | None:
        if catalog is None:
            return None
        try:
            return await catalog.models(org_id, key)
        except (ProviderError, AppError):  # down, or an address we may not call: the run will say
            return known_models(key)

    def known_models(key: ProviderAccess) -> Sequence[ModelInfo] | None:
        return catalog.cached(org_id, key.provider_id) if catalog else None

    return await decide(choices, models_of, known_models)
