"""Core plugins: always loaded (never named in `PLUGINS`), their ids reserved, and not apps people
connect (left out of `GET /plugins`). Team hands tasks to teammates (ADR 0014); Files keeps a
bot's files and Browser opens web pages for it (ADR 0017); Computer works on its cloud computer
(ADR 0020); Platform looks after the team for the Manager (ADR 0029); Web searches the web and reads
pages (ADR 0038); Follow-ups brings a bot back to a chat by itself (ADR 0054); Make files makes Word
documents, workbooks, slides and PDFs (ADR 0053)."""

from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.computer import COMPUTER_PLUGIN_ID
from src.plugins.files import FILES_PLUGIN_ID
from src.plugins.follow_ups import FOLLOW_UPS_PLUGIN_ID
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.team import TEAM_PLUGIN_ID
from src.plugins.web import WEB_PLUGIN_ID
from src.plugins.workshop import WORKSHOP_PLUGIN_ID

CORE_PLUGIN_IDS = frozenset(
    {
        TEAM_PLUGIN_ID,
        FILES_PLUGIN_ID,
        BROWSER_PLUGIN_ID,
        COMPUTER_PLUGIN_ID,
        PLATFORM_PLUGIN_ID,
        WEB_PLUGIN_ID,
        FOLLOW_UPS_PLUGIN_ID,
        WORKSHOP_PLUGIN_ID,
    }
)
# What BotDesk itself ships and looks after. Only these may say that one of their tools can be approved in a
# messaging app (`ToolSpec.approve_in_chat`, ADR 0063): whatever else an operator installs is approved in BotDesk.
OWN_PLUGIN_IDS = CORE_PLUGIN_IDS | {"brave-search", "demo", "gmail"}
# Core plugins a new bot never gets by itself: someone switches them on (or a template has them).
OPT_IN_PLUGIN_IDS = frozenset({PLATFORM_PLUGIN_ID})
