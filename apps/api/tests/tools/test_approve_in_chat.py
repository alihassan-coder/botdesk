"""Which tools a person may approve in a messaging app (ADR 0063). Off by default, and a new one is a decision."""

from src.plugins.core import OWN_PLUGIN_IDS
from src.plugins.loader import installed_plugins
from src.plugins.registry import build_registry

SHIPPED = build_registry(sorted(installed_plugins()))
SMALL = {"write-internal", "write-external", "external-send"}


def test_only_these_tools_can_be_approved_there() -> None:
    """Small, and all there is to know stands on the card: who gets it, and every word. Not sending a draft: BotDesk
    didn't write it, so it can hold what no card shows."""
    assert {tool.name for tool in SHIPPED.tools() if tool.spec.approve_in_chat} == {
        "demo.create_note",
        "demo.draft_email",
        "demo.send_email",
        "gmail.create_draft",
        "gmail.send",
    }


def test_none_that_spends_deletes_or_handles_keys_says_so() -> None:
    """Every shipped tool there is, whatever the list above says one day."""
    assert len(SHIPPED.tools()) > 50
    for tool in SHIPPED.tools():
        if tool.spec.approve_in_chat:
            assert tool.spec.risk in SMALL, tool.name
            assert tool.spec.risk_of is None, tool.name  # what it is can't depend on what it's called with
            assert tool.plugin_id in OWN_PLUGIN_IDS, tool.name


def test_none_whose_card_does_not_show_what_happens_says_so() -> None:
    """A click names a button, not the page; a file's name says nothing about what's in it."""
    for tool in SHIPPED.tools():
        if tool.plugin_id in ("browser", "computer", "files", "platform", "team", "web", "workshop"):
            assert not tool.spec.approve_in_chat, tool.name


def test_every_plugin_that_ships_with_botdesk_is_one_of_its_own() -> None:
    assert {tool.plugin_id for tool in SHIPPED.tools()} - {"template"} <= OWN_PLUGIN_IDS
