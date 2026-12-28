"""Organizations and who belongs to them."""

import uuid
from dataclasses import dataclass
from typing import cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.errors import BadRequest, Conflict, Forbidden, NotFound
from src.core.handles import NAME_TRIES, handle_prefix, make_handle, slugify
from src.models import Membership, Organization, User
from src.models.bot import SecurityLevel
from src.runtime.policy import HIGHEST_WITHOUT_A_PERSON, LEVEL_NAMES, looser_than, strictest_level
from src.schemas.organization import MemberOut, OrgOut
from src.services import channel_service, lesson_service, offer_service, provider_service, thread_service

SLUG_TAKEN = "That address is taken. Try another."
SLUG_ROOM = 56  # a slug made from a name: short enough for "-NN" within the column's 64


FULL_ACCESS_OWNERS_ONLY = "Only owners can allow Full access."
NO_FULL_ACCESS_DEFAULT = "New bots never start at Full access. Give it to each bot that needs it."


def above_the_ceiling(ceiling: SecurityLevel, level: SecurityLevel | None = None) -> str:
    who = (
        "Only owners can allow Full access, in Settings → Security."
        if level == "full-access"
        else "Owners and admins can raise it in Settings → Security."
    )
    return f"This organization's highest security level is {LEVEL_NAMES[ceiling]}. {who}"


def require_under_ceiling(org: Organization, level: SecurityLevel, *, ceiling: SecurityLevel | None = None) -> None:
    """No bot, and no default for new bots, above the organization's ceiling (ADR 0004).
    `ceiling`: the one being saved with it, when it changes in the same request."""
    ceiling = ceiling or cast("SecurityLevel", org.max_security_level)
    if looser_than(level, ceiling):
        raise BadRequest(above_the_ceiling(ceiling, level))


def require_may_raise_ceiling(org: Organization, ceiling: SecurityLevel | None, role: str) -> None:
    """Only an owner allows Full access (ADR 0030 §3). Saving the ceiling it already has, or
    lowering it, is not allowing it."""
    allowing = (
        ceiling is not None and looser_than(ceiling, HIGHEST_WITHOUT_A_PERSON) and org.max_security_level != ceiling
    )
    if allowing and role != "owner":
        raise Forbidden(FULL_ACCESS_OWNERS_ONLY)


@dataclass(frozen=True)
class MemberRemoved:
    """What removing someone did, for the caller to finish: their own model keys here, deleted
    (provider id, key id each), and what it did to the organization's groups."""

    keys: list[tuple[str, uuid.UUID]]
    groups: thread_service.LeftGroups


def org_out(org: Organization, role: str) -> OrgOut:
    return OrgOut.model_validate(
        {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "role": role,
            "monthly_budget_usd": org.monthly_budget_usd,
            "default_security_level": org.default_security_level,
            "max_security_level": org.max_security_level,
            "history_summaries": org.history_summaries,
            "history_retention_days": org.history_retention_days,
            "default_model_id": org.default_model_id,
            "checkers_answered": org.checker_companies is not None,
        }
    )


async def create_personal_org(db: AsyncSession, owner: User) -> Organization:
    """Everyone starts with their own organization, which they own."""
    return await create_org(db, owner, name=f"{owner.name.split()[0]}'s team")


async def create_org(db: AsyncSession, owner: User, *, name: str, slug: str | None = None) -> Organization:
    """A new organization, owned by whoever creates it. Without a chosen address, one is made
    from the name (with -2, -3… when taken); a chosen address must be free."""
    name = name.strip()
    if not name:
        raise BadRequest("Give the organization a name.")
    if slug and await db.scalar(select(Organization.id).where(Organization.slug == slug)):
        raise Conflict(SLUG_TAKEN)
    for tries_left in reversed(range(NAME_TRIES)):
        org = Organization(name=name, slug=slug or await _free_slug(db, name))
        try:
            async with db.begin_nested():
                db.add(org)
                await db.flush()
            break
        except IntegrityError as error:  # someone else took the address at the same moment
            if slug or not tries_left:
                raise Conflict(SLUG_TAKEN) from error
    db.add(Membership(org_id=org.id, user_id=owner.id, role="owner"))
    return org


async def _free_slug(db: AsyncSession, name: str) -> str:
    base = slugify(name)[:SLUG_ROOM].strip("-")
    taken = set(await db.scalars(select(Organization.slug).where(Organization.slug.like(handle_prefix(base)))))
    return make_handle(base, taken)


async def orgs_for_user(db: AsyncSession, user: User) -> list[OrgOut]:
    rows = await db.execute(
        select(Organization, Membership.role)
        .join(Membership, Membership.org_id == Organization.id)
        .where(Membership.user_id == user.id)
        .order_by(Organization.created_at)
    )
    return [org_out(org, role) for org, role in rows]


async def get_membership(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> Membership | None:
    return await db.get(Membership, (org_id, user_id))


async def lock_membership(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether they're still a member, holding their membership row until the transaction ends
    (Postgres), so removing them waits for what this transaction saves for them, and takes it too."""
    query = select(Membership.user_id).where(Membership.org_id == org_id, Membership.user_id == user_id)
    return await db.scalar(query.with_for_update()) is not None


async def org_and_role(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> tuple[Organization, str] | None:
    """The organization and the user's role in it, in one query. None if they aren't a member."""
    row = (
        await db.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Organization.id == org_id, Membership.user_id == user_id)
        )
    ).first()
    if row is None:
        return None
    org, role = row
    return org, role


async def update_org(
    db: AsyncSession,
    org: Organization,
    *,
    name: str | None,
    slug: str | None,
    default_security_level: SecurityLevel | None,
    max_security_level: SecurityLevel | None = None,
) -> Organization:
    """Checks everything before changing anything. A default for new bots must sit at or under
    the ceiling (the new one, when both change); lowering the ceiling below the default lowers the
    default with it. A lowered ceiling reaches every run at its next tool call. New bots never
    start at Full access: a person gives it to each bot (ADR 0030 §5)."""
    if default_security_level:
        if looser_than(default_security_level, HIGHEST_WITHOUT_A_PERSON):
            raise BadRequest(NO_FULL_ACCESS_DEFAULT)
        require_under_ceiling(org, default_security_level, ceiling=max_security_level)
    if slug and slug != org.slug:
        if await db.scalar(select(Organization.id).where(Organization.slug == slug)):
            raise Conflict(SLUG_TAKEN)
        org.slug = slug
    if name and name.strip():
        org.name = name.strip()
    if max_security_level:
        org.max_security_level = max_security_level
        current = cast("SecurityLevel", org.default_security_level)
        org.default_security_level = strictest_level(current, max_security_level)
    if default_security_level:
        org.default_security_level = default_security_level
    return org


def set_history(org: Organization, *, summaries: bool | None, retention_days: int | None, keep_retention: bool) -> None:
    """Chat history settings (ADR 0019). Turning summaries off stops new ones and runs stop reading
    them; nothing is deleted. A retention limit takes effect at the next nightly clean-up."""
    if summaries is not None:
        org.history_summaries = summaries
    if not keep_retention:
        org.history_retention_days = retention_days


async def set_default_model(db: AsyncSession, org: Organization, model_id: str | None, settings: Settings) -> None:
    """The model for bots without one of their own; None or "" lets BotDesk pick. It serves everyone, so
    a provider only the admin's own key connects isn't enough."""
    if model_id:
        await provider_service.require_usable_model(db, org.id, model_id, settings)
    org.default_model_id = model_id or None


def set_budget(org: Organization, monthly_budget_usd: int | None) -> None:
    """What all the organization's bots may spend a month. None or 0 removes the limit."""
    org.monthly_budget_usd = monthly_budget_usd or None


async def _owner_count(db: AsyncSession, org_id: uuid.UUID) -> int:
    owners = await db.scalars(select(Membership.user_id).where(Membership.org_id == org_id, Membership.role == "owner"))
    return len(list(owners))


async def _membership_or_404(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
    membership = await get_membership(db, org_id=org_id, user_id=user_id)
    if membership is None:
        raise NotFound("That person isn't in this organization.")
    return membership


async def change_role(
    db: AsyncSession, *, org_id: uuid.UUID, actor_role: str, user_id: uuid.UUID, role: str
) -> Membership:
    """Admins manage admins and members. Only owners can make or unmake owners.
    There is always at least one owner."""
    membership = await _membership_or_404(db, org_id, user_id)
    touches_owner = "owner" in (role, membership.role)
    if touches_owner and actor_role != "owner":
        raise Forbidden("Only owners can change who is an owner.")
    if membership.role == "owner" and role != "owner" and await _owner_count(db, org_id) == 1:
        raise Conflict("An organization needs at least one owner. Make someone else owner first.")
    membership.role = role
    return membership


async def remove_member(
    db: AsyncSession, *, org_id: uuid.UUID, actor_id: uuid.UUID, actor_role: str, user_id: uuid.UUID
) -> MemberRemoved:
    """Admins remove people; anyone can leave. Owners can only be removed by owners. Their own
    model keys here go with them, and they leave its groups; the caller forgets those keys'
    cached model lists and announces and finishes the group changes."""
    membership = await _membership_or_404(db, org_id, user_id)
    leaving = actor_id == user_id
    if not leaving and actor_role not in ("owner", "admin"):
        raise Forbidden("Only owners and admins can do that.")
    if membership.role == "owner":
        if not leaving and actor_role != "owner":
            raise Forbidden("Only owners can remove an owner.")
        if await _owner_count(db, org_id) == 1:
            raise Conflict("An organization needs at least one owner. Make someone else owner first.")
    await db.delete(membership)
    keys = await provider_service.delete_member_keys(db, org_id, user_id)
    await channel_service.forget_member(db, org_id, user_id)  # Slack doesn't let them in either (ADR 0063)
    # They leave its groups too (their open chats stop: `thread_service.can_follow`).
    groups = await thread_service.leave_groups(db, org_id=org_id, user_id=user_id)
    await lesson_service.member_left(db, org_id=org_id, user_id=user_id)
    await offer_service.member_left(db, org_id=org_id, user_id=user_id)
    return MemberRemoved(keys=keys, groups=groups)


async def list_members(db: AsyncSession, org_id: uuid.UUID) -> list[MemberOut]:
    rows = await db.execute(
        select(User, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.org_id == org_id)
        .order_by(Membership.created_at)
    )
    return [
        MemberOut.model_validate({"id": u.id, "name": u.name, "email": u.email, "handle": u.handle, "role": role})
        for u, role in rows
    ]
