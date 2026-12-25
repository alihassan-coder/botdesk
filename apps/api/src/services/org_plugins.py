"""The plugins an organization has of its own: its MCP servers (ADR 0012) and its own APIs (ADR 0060). Runs, the
Tools tab, approvals and rules all get them here, so a third kind needs to be known only in this module.

    registry = await org_registry(db, registry, org_id, runtime)   # the loaded plugins + this organization's
    if belongs_to_an_org(plugin_id): ...                           # whether a plugin id is one of those
    await hold(db, org_id, plugin_ids)                             # before deciding who may switch them on
"""

import uuid
from collections.abc import Collection

from sqlalchemy.ext.asyncio import AsyncSession

from src.plugins.registry import ToolRegistry
from src.services import mcp_server_service, own_api_service
from src.services.mcp_server_service import McpRuntime, ToolsTabEntry, is_mcp_plugin
from src.services.own_api_tools import is_own_api


def belongs_to_an_org(plugin_id: str) -> bool:
    return is_mcp_plugin(plugin_id) or is_own_api(plugin_id)


async def org_registry(
    db: AsyncSession, registry: ToolRegistry, org_id: uuid.UUID, runtime: McpRuntime | None
) -> ToolRegistry:
    """`registry` with this organization's own plugins added. Without a runtime (or any of them) it is `registry`."""
    if runtime is None:
        return registry
    added = await mcp_server_service.plugins(db, org_id, runtime) + await own_api_service.plugins(db, org_id, runtime)
    return registry.extended(added) if added else registry


async def hold(db: AsyncSession, org_id: uuid.UUID, plugin_ids: Collection[str]) -> None:
    """Until this transaction ends, an own API among these keeps the key it has. Before anything else is read of
    them or locked."""
    await own_api_service.hold(db, org_id, plugin_ids)


async def tools_tab(db: AsyncSession, org_id: uuid.UUID) -> dict[str, ToolsTabEntry]:
    """{plugin id: what a bot's Tools tab says about it besides its tools}."""
    return await mcp_server_service.tools_tab(db, org_id) | await own_api_service.tools_tab(db, org_id)
