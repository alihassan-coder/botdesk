# ADR 0059: Tools come on demand from 51, not 41

**Status:** accepted · 2026-12-25 · changes the number in [ADR 0024](0024-on-demand-tools.md) and [ADR 0049](0049-on-demand-tools-by-size.md)

A bot with more than 40 tools looks the rest up when it needs them. That costs a step, and sometimes it doesn't find what it has. When the number was chosen, a new bot had 17 of BotDesk's own. Now it has 27: files, documents, a browser, the web, follow-ups. That left 13 for apps instead of 23, so a bot with Gmail and one more small app already had to look its tools up.

**The limit is 50.** It leaves the apps the room they had. The limit that says more, the size of the apps' tools (ADR 0049), stays as it is, and so does the most any call gets (60).
