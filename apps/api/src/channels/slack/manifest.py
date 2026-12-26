"""The app an organization makes for itself, and the link that opens Slack with everything filled in. It asks for five
permissions, each used: a new one later means that people have to install the app again."""

import json
from typing import Any
from urllib.parse import urlencode

NEW_APP = "https://api.slack.com/apps"
# What each is for, in the words of an error sentence ("The app is missing a permission: files.").
PERMISSIONS = {
    "im:history": "reading its own conversations",
    "chat:write": "answering",
    "chat:write.customize": "showing each bot's name",
    "files:read": "reading files",
    "files:write": "sending files",
}


def manifest(*, name: str = "BotDesk", mailbox: str | None = None) -> dict[str, Any]:
    """`mailbox`: the address Slack calls on a server that sleeps. None: BotDesk holds a line open instead."""
    events: dict[str, Any] = {"bot_events": ["message.im", "app_uninstalled", "tokens_revoked"]}
    pressed: dict[str, Any] = {"is_enabled": True}
    if mailbox:
        events["request_url"] = mailbox
        pressed["request_url"] = mailbox
    return {
        "display_information": {"name": name, "description": "Your BotDesk bots, in Slack."},
        "features": {
            "app_home": {
                "home_tab_enabled": False,
                "messages_tab_enabled": True,
                "messages_tab_read_only_enabled": False,
            },
            "bot_user": {"display_name": name, "always_online": False},
        },
        "oauth_config": {"scopes": {"bot": list(PERMISSIONS)}},
        "settings": {
            "event_subscriptions": events,
            "interactivity": pressed,
            "socket_mode_enabled": mailbox is None,
            "org_deploy_enabled": False,
            "token_rotation_enabled": False,
        },
    }


def link(*, name: str = "BotDesk", mailbox: str | None = None) -> str:
    asked = json.dumps(manifest(name=name, mailbox=mailbox), separators=(",", ":"))
    return f"{NEW_APP}?{urlencode({'new_app': '1', 'manifest_json': asked})}"
