"""Version 1 of the API. Every route lives under /api/v1."""

from fastapi import APIRouter

from src.api.v1.routes import (
    actions,
    approval_rules,
    approvals,
    auth,
    away,
    bots,
    browser,
    computer,
    connections,
    connectors,
    desktops,
    files,
    health,
    invitations,
    mcp_servers,
    memories,
    oauth,
    organizations,
    plugins,
    providers,
    push,
    routines,
    runs,
    skills,
    slash_commands,
    templates,
    threads,
    tracing,
    trust,
    usage,
    voice,
    webhooks,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(invitations.router)
api_router.include_router(bots.router)
api_router.include_router(browser.router)
api_router.include_router(browser.provider_router)
api_router.include_router(computer.router)
api_router.include_router(computer.provider_router)
api_router.include_router(threads.router)
api_router.include_router(runs.router)
api_router.include_router(approvals.router)
api_router.include_router(actions.router)
api_router.include_router(approval_rules.router)
api_router.include_router(trust.router)
api_router.include_router(providers.router)
api_router.include_router(plugins.router)
api_router.include_router(connections.router)
api_router.include_router(connectors.router)
api_router.include_router(files.router)
api_router.include_router(oauth.router)
api_router.include_router(routines.router)
api_router.include_router(memories.router)
api_router.include_router(skills.router)
api_router.include_router(usage.router)
api_router.include_router(mcp_servers.router)
api_router.include_router(templates.router)
api_router.include_router(slash_commands.router)
api_router.include_router(voice.router)
api_router.include_router(tracing.router)
api_router.include_router(webhooks.router)
api_router.include_router(webhooks.hooks_router)
api_router.include_router(desktops.router)
api_router.include_router(desktops.desktop_router)
api_router.include_router(push.router)
api_router.include_router(away.router)
api_router.include_router(away.links_router)
