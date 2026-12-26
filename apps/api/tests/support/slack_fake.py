"""A pretend Slack: its calls behind `httpx.MockTransport`, and lines that deliver what people do in it.

It follows Slack's documentation as read on 25 December 2026 (docs/research/talking-to-bots-from-slack.md). What only
the real one can show is listed in docs/testing/slack.md. `trouble` makes the next call go wrong:

    "down"            never connected, nothing happened
    "lost"            it happened, but the answer never arrived
    "lost before"     the connection broke, and nothing happened
    "broken inside"   it happened, and Slack says internal_error
    "slow down"       429, Retry-After: 3
    any other word    that error code, nothing happened

It refuses what the documentation says the real one refuses. Where each number is from (docs.slack.dev/reference):

    50 blocks in a message                        /block-kit/blocks
    header 150, section 1 to 3,000 characters     /block-kit/blocks/header-block, …/section-block
    context 10 elements, actions 25               /block-kit/blocks/context-block, …/actions-block
    any text object: 1 to 3,000 characters        /block-kit/composition-objects/text-object
    button: label 75, value 2,000, address 3,000  /block-kit/block-elements/button-element
    Markdown: 12,000 characters in all            /block-kit/blocks/markdown-block
    tables: 100 rows, 20 columns, and 10,000      /block-kit/blocks/table-block. Whether it counts for a table
    characters in all tables of a message         written in Markdown isn't said: here it does
    plain text: 4,000 characters                  /methods/chat.update. chat.postMessage may split longer ones
    calls: 50 or 100 a minute for each method     docs.slack.dev/apis/web-api/rate-limits, and each method's page
"""

import asyncio
import html
import json
import re
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

import httpx

from src.channels.slack.manifest import PERMISSIONS
from src.channels.slack.socket import LineBroke

BOT_KEY = "test-slack-bot-not-real-1234"
APP_KEY = "test-slack-app-not-real-1234"
SIGNING_SECRET = "test-slack-signing-not-real-1234"
API = "https://slack.com/api"
FILES = "https://files.slack.com"

Json = dict[str, Any]

# Tier 3 is 50 a minute, tier 4 is 100. chat.postMessage has one of its own: about one a second in a conversation,
# with "short bursts" allowed, which no number is given for.
CALLS_A_MINUTE = {
    "conversations.history": 50,
    "conversations.replies": 50,
    "chat.update": 50,
    "chat.delete": 50,
    "files.getUploadURLExternal": 100,
    "files.completeUploadExternal": 100,
}


def app_key(app_id: str) -> str:
    """Shaped like a real one, which says whose it is. Put together here, so that no secret scanner takes it for one."""
    return "-".join(("xapp", "1", app_id, "1234", "not-real"))


@dataclass
class Call:
    method: str
    args: Json
    key: str


@dataclass
class FakeFile:
    id: str
    name: str
    data: bytes = b""
    content_type: str = "application/octet-stream"
    finished: bool = False
    extra: Json = field(default_factory=dict)

    def as_json(self) -> Json:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.name,
            "mimetype": self.content_type,
            "size": len(self.data),
            "mode": "hosted",
            "is_external": False,
            "url_private": f"{FILES}/files-pri/{self.id}/{self.id.lower()}",
            "url_private_download": f"{FILES}/files-pri/{self.id}/download/{self.id.lower()}",
            **self.extra,
        }


class FakeLine:
    """The far end of a line. `confirmed` holds the ids BotDesk said "got it" to."""

    def __init__(self, slack: "FakeSlack") -> None:
        self._slack = slack
        self._waiting: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed = False

    def put(self, message: Json) -> None:
        self._waiting.put_nowait(json.dumps(message))

    def cut(self) -> None:
        """The connection breaks."""
        self.closed = True
        self._waiting.put_nowait(None)

    async def recv(self) -> str:
        if self.closed and self._waiting.empty():
            raise LineBroke("closed")
        message = await self._waiting.get()
        if message is None:
            raise LineBroke("closed")
        return message

    async def send(self, message: str) -> None:
        if self.closed:
            raise LineBroke("closed")
        self._slack.confirmed.add(json.loads(message)["envelope_id"])

    async def close(self) -> None:
        if not self.closed:
            self.cut()


class FakeSlack:
    """One workspace with one app of ours in it."""

    def __init__(self, *, team_id: str = "T0ACME", team: str = "Acme", app_id: str = "A0BOTDESK") -> None:
        self.team_id = team_id
        self.team = team
        self.app_id = app_id
        self.bot_key = BOT_KEY
        self.app_key = APP_KEY
        self.bot_user = "U0BOTDESK"
        self.bot_id = "B0BOTDESK"
        self.permissions = set(PERMISSIONS)
        self.calls: list[Call] = []
        self.trouble: defaultdict[str, deque[str]] = defaultdict(deque)
        self.conversations: defaultdict[str, list[Json]] = defaultdict(list)
        self.files: dict[str, FakeFile] = {}
        self.elsewhere: dict[str, httpx.Response] = {}  # other addresses, and what they answer
        self.asked_elsewhere: list[httpx.Request] = []
        self.lines: list[FakeLine] = []
        self.confirmed: set[str] = set()
        self.sent: list[Json] = []  # every envelope delivered
        self.greets = True  # False: lines open, but Slack never says hello
        self.refuses: Callable[[Json], str | None] = lambda _: None  # a message, besides what the documentation says
        self.other_lines = 0  # held by somebody else with the same key
        self.transport = httpx.MockTransport(self._answer)
        self.clock: Callable[[], float] = time.monotonic  # what the calls a minute are counted by
        self._called_at: defaultdict[str, deque[float]] = defaultdict(deque)
        self._last_ts = 0
        self._given: set[int] = set()
        self._tickets: set[str] = set()

    # What people do

    def dm(self, user: str) -> str:
        return f"D{user[1:]}"

    def says(
        self, user: str, text: str, *, thread: str | None = None, deliver: bool = True, ago: float = 0, **extra: Any
    ) -> Json:
        """A person writes to the app. Returns the message as Slack keeps it."""
        message: Json = {"type": "message", "user": user, "text": text, "ts": self.now(ago), "team": self.team_id}
        if thread:
            message["thread_ts"] = thread
        message |= extra
        self.conversations[self.dm(user)].append(message)
        if deliver:
            self.deliver_message(message, self.dm(user))
        return message

    def sends_file(self, user: str, text: str, *files: FakeFile, thread: str | None = None, **extra: Any) -> Json:
        for file in files:
            self.files[file.id] = file
        listed = [file.as_json() for file in files]
        return self.says(user, text, thread=thread, subtype="file_share", files=listed, **extra)

    def presses(self, user: str, message: Json, button: str, *, value: str | None = None, team: str = "") -> Json:
        """Presses the button with this label on a message of ours."""
        found = next(each for each in buttons(message) if each["text"]["text"] == button)
        chat = next(chat for chat, said in self.conversations.items() if message in said)
        payload = {
            "type": "block_actions",
            "user": {"id": user, "username": f"name-of-{user.lower()}", "team_id": team or self.team_id},
            "team": {"id": self.team_id, "domain": "acme"},
            "api_app_id": self.app_id,
            "container": {"type": "message", "message_ts": message["ts"], "channel_id": chat},
            "channel": {"id": chat, "name": "directmessage"},
            "message": message,
            "response_url": "https://hooks.slack.com/actions/fake",
            "actions": [
                {
                    "type": "button",
                    "action_id": found["action_id"],
                    "block_id": "b1",
                    "value": value if value is not None else found.get("value", ""),
                    "action_ts": self.now(),
                }
            ],
        }
        return self.deliver("interactive", payload)

    def event(self, event: Json, **extra: Any) -> Json:
        return {
            "type": "event_callback",
            "team_id": self.team_id,
            "api_app_id": self.app_id,
            "event": event,
            "event_id": f"Ev{uuid.uuid4().hex[:8]}",
            "authorizations": [{"team_id": self.team_id, "user_id": self.bot_user, "is_bot": True}],
            **extra,
        }

    def deliver_message(self, message: Json, chat: str, **extra: Any) -> Json:
        event = {**message, "channel": chat, "channel_type": "im", "event_ts": message["ts"]}
        return self.deliver("events_api", self.event(event, **extra))

    def deliver(self, kind: str, payload: Json, line: FakeLine | None = None) -> Json:
        """Down one of the open lines, as Slack does. Nobody is there: it only stays in the conversation."""
        envelope: Json = {"envelope_id": str(uuid.uuid4()), "type": kind, "payload": payload}
        self.sent.append(envelope)
        open_lines = [each for each in self.lines if not each.closed]
        if line or open_lines:
            (line or open_lines[-1]).put(envelope)
        return envelope

    def again(self, envelope: Json) -> None:
        next(each for each in reversed(self.lines) if not each.closed).put(envelope)

    def now(self, ago: float = 0) -> str:
        """Slack's message ids: a time, never the same twice in one conversation."""
        micro = int((time.time() - ago) * 1_000_000)
        if ago == 0:
            micro = max(micro, self._last_ts + 1)
            self._last_ts = micro
        while micro in self._given:  # two in one microsecond: a message is known by it
            micro += 1
        self._given.add(micro)
        return f"{micro // 1_000_000}.{micro % 1_000_000:06d}"

    # What is in it

    def ours(self, user: str) -> list[Json]:
        """What the app wrote to this person, oldest first."""
        return [each for each in self.conversations[self.dm(user)] if each.get("bot_id") == self.bot_id]

    def texts(self, user: str) -> list[str]:
        return [shown(each) for each in self.ours(user)]

    def called(self, method: str) -> list[Call]:
        return [call for call in self.calls if call.method == method]

    # The lines

    async def connect(self, address: str) -> FakeLine:
        ticket = address.rpartition("=")[2]
        if ticket not in self._tickets:
            raise LineBroke("no such ticket")
        self._tickets.discard(ticket)
        line = FakeLine(self)
        self.lines.append(line)
        if self.greets:
            open_now = len([each for each in self.lines if not each.closed]) + self.other_lines
            line.put({"type": "hello", "num_connections": open_now, "connection_info": {"app_id": self.app_id}})
        return line

    # The calls

    def _answer(self, request: httpx.Request) -> httpx.Response:
        address = str(request.url)
        if address.startswith(f"{API}/"):
            return self._method(address.removeprefix(f"{API}/"), request)
        if address.startswith(f"{FILES}/upload/"):
            return self._takes_upload(address.removeprefix(f"{FILES}/upload/"), request)
        if address.startswith(f"{FILES}/files-pri/"):
            return self._gives_file(address.removeprefix(f"{FILES}/files-pri/").partition("/")[0], request)
        self.asked_elsewhere.append(request)
        return self.elsewhere.get(address, httpx.Response(404))

    def _method(self, method: str, request: httpx.Request) -> httpx.Response:
        form = dict(parse_qsl(request.content.decode(), keep_blank_values=True))
        args = {name: _value(value) for name, value in form.items()}
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        self.calls.append(Call(method, args, key))
        trouble = self.trouble[method].popleft() if self.trouble[method] else None
        if trouble == "down":
            raise httpx.ConnectError("down", request=request)
        if trouble == "lost before":
            raise httpx.ReadError("lost", request=request)
        if trouble == "slow down":
            return httpx.Response(429, headers={"Retry-After": "3"})
        if wait := self._too_many(method):
            return httpx.Response(429, headers={"Retry-After": str(wait)})
        if trouble and trouble not in ("lost", "broken inside"):
            return httpx.Response(200, json={"ok": False, "error": trouble})
        known: dict[str, Callable[[Json], Json]] = {
            "auth.test": self._auth_test,
            "apps.connections.open": self._open_line,
            "chat.postMessage": self._post,
            "chat.update": self._update,
            "chat.delete": self._delete,
            "conversations.history": self._history,
            "conversations.replies": self._replies,
            "files.getUploadURLExternal": self._upload_address,
            "files.completeUploadExternal": self._finish_upload,
            "auth.revoke": self._revoke,
        }
        if key != (self.app_key if method == "apps.connections.open" else self.bot_key):
            return httpx.Response(200, json={"ok": False, "error": "invalid_auth"})
        done = known[method](args)
        if trouble == "lost":
            raise httpx.ReadError("lost", request=request)
        if trouble == "broken inside":
            done = {"ok": False, "error": "internal_error"}
        headers = {"x-oauth-scopes": ",".join(sorted(self.permissions))}
        return httpx.Response(200, json=done, headers=headers)

    def _too_many(self, method: str) -> int:
        """Seconds until this method may be called again; 0: now."""
        most, now, calls = CALLS_A_MINUTE.get(method), self.clock(), self._called_at[method]
        while calls and now - calls[0] >= 60:
            calls.popleft()
        if most and len(calls) >= most:
            return max(1, int(60 - (now - calls[0])) + 1)
        calls.append(now)
        return 0

    def _auth_test(self, _: Json) -> Json:
        return {
            "ok": True,
            "url": "https://acme.slack.com/",
            "team": self.team,
            "team_id": self.team_id,
            "user": "botdesk",
            "user_id": self.bot_user,
            "bot_id": self.bot_id,
        }

    def _open_line(self, _: Json) -> Json:
        ticket = uuid.uuid4().hex
        self._tickets.add(ticket)
        return {"ok": True, "url": f"wss://wss.slack.com/link/?ticket={ticket}"}

    def _post(self, args: Json) -> Json:
        if why := refusal(args) or self.refuses(args):
            return {"ok": False, "error": why}
        message: Json = {
            "type": "message",
            "user": self.bot_user,
            "bot_id": self.bot_id,
            "app_id": self.app_id,
            "text": args.get("text", ""),
            "ts": self.now(),
            "blocks": args.get("blocks", []),
        }
        for name in ("thread_ts", "metadata", "username"):
            if name in args:
                message[name] = args[name]
        if args.get("reply_broadcast"):
            message["subtype"] = "thread_broadcast"
        self.conversations[args["channel"]].append(message)
        return {"ok": True, "channel": args["channel"], "ts": message["ts"], "message": message}

    def _update(self, args: Json) -> Json:
        if (message := self._find(args)) is None:
            return {"ok": False, "error": "message_not_found"}
        if why := refusal(args) or self.refuses(args):
            return {"ok": False, "error": why}
        message["blocks"], message["text"] = args.get("blocks", []), args.get("text", "")
        message["edited"] = {"ts": self.now()}
        return {"ok": True, "channel": args["channel"], "ts": args["ts"]}

    def _delete(self, args: Json) -> Json:
        if (message := self._find(args)) is None:
            return {"ok": False, "error": "message_not_found"}
        self.conversations[args["channel"]].remove(message)
        return {"ok": True, "channel": args["channel"], "ts": args["ts"]}

    def _find(self, args: Json) -> Json | None:
        return next((each for each in self.conversations[args["channel"]] if each["ts"] == str(args["ts"])), None)

    def _history(self, args: Json) -> Json:
        return self._page(args, at_the_top)

    def _replies(self, args: Json) -> Json:
        thread = str(args["ts"])
        if not any(each["ts"] == thread for each in self.conversations[args["channel"]]):
            return {"ok": False, "error": "thread_not_found"}
        return self._page(args, lambda each: thread in (each["ts"], each.get("thread_ts")), always=thread)

    def _page(self, args: Json, wanted: Callable[[Json], bool], always: str | None = None) -> Json:
        oldest, latest = float(args.get("oldest", 0)), float(args.get("latest") or "inf")
        found = [
            {name: value for name, value in each.items() if name != "metadata" or args.get("include_all_metadata")}
            for each in self.conversations[args["channel"]]
            if wanted(each) and (oldest <= float(each["ts"]) <= latest or each["ts"] == always)
        ]
        if always is None:
            found.reverse()  # newest first, as Slack does for a conversation (not for a thread)
            threads = [each.get("thread_ts") for each in self.conversations[args["channel"]] if not at_the_top(each)]
            found = [{**each, "reply_count": n} if (n := threads.count(each["ts"])) else each for each in found]
        start = int(args.get("cursor") or 0)
        end = start + int(args.get("limit") or 1_000)
        more = {"next_cursor": str(end)} if end < len(found) else {}
        return {"ok": True, "messages": found[start:end], "has_more": bool(more), "response_metadata": more}

    def _upload_address(self, args: Json) -> Json:
        file = FakeFile(f"F{uuid.uuid4().hex[:8].upper()}", args["filename"])
        self.files[file.id] = file
        return {"ok": True, "upload_url": f"{FILES}/upload/{file.id}", "file_id": file.id}

    def _takes_upload(self, file_id: str, request: httpx.Request) -> httpx.Response:
        self.files[file_id].data = request.content
        return httpx.Response(200, text="OK")

    def _finish_upload(self, args: Json) -> Json:
        file = self.files[args["files"][0]["id"]]
        if file.finished:
            return {"ok": False, "error": "file_not_found"}
        file.finished = True
        message: Json = {
            "type": "message",
            "subtype": "file_share",
            "user": self.bot_user,
            "bot_id": self.bot_id,
            "text": "",
            "ts": self.now(),
            "files": [file.as_json()],
        }
        if "thread_ts" in args:
            message["thread_ts"] = args["thread_ts"]
        self.conversations[args["channel_id"]].append(message)
        return {"ok": True, "files": [{"id": file.id, "title": file.name}]}

    def _gives_file(self, file_id: str, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {self.bot_key}":
            return httpx.Response(200, html="<title>Sign in</title>")
        file = self.files[file_id]
        return httpx.Response(200, content=file.data, headers={"content-type": file.content_type})

    def _revoke(self, _: Json) -> Json:
        self.bot_key = "revoked"
        return {"ok": True, "revoked": True}


def at_the_top(message: Json) -> bool:
    return message.get("thread_ts", message["ts"]) == message["ts"] or message.get("subtype") == "thread_broadcast"


async def until(true: Callable[[], Any]) -> None:
    for _ in range(2_500):
        if true():
            return
        await asyncio.sleep(0.002)
    raise AssertionError("It didn't happen within five seconds.")


def _value(value: str) -> Any:
    """Slack takes nested values as JSON; ids that look like numbers stay text."""
    if value[:1] in "[{" or value in ("true", "false"):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def refusal(args: Mapping[str, Any]) -> str | None:
    """The error code for a message that breaks one of the documented limits."""
    blocks, text = args.get("blocks") or [], args.get("text") or ""
    if not blocks:
        return "no_text" if not text else "msg_too_long" if len(text) > 4_000 else None
    markdown = [block.get("text", "") for block in blocks if block["type"] == "markdown"]
    if sum(map(len, markdown)) > 12_000:
        return "msg_blocks_too_long"
    fine = (
        len(blocks) <= 50
        and all(_block_is_fine(block) for block in blocks)
        and all(rows <= 100 and columns <= 20 for text in markdown for rows, columns, _ in tables(text))
        and sum(size for text in markdown for _, _, size in tables(text)) <= 10_000
    )
    return None if fine else "invalid_blocks"


def _block_is_fine(block: Json) -> bool:
    match block["type"]:
        case "markdown":
            return bool(block["text"])
        case "header":
            return block["text"]["type"] == "plain_text" and _text_is_fine(block["text"], 150)
        case "section":
            return _text_is_fine(block["text"])
        case "context":
            return 1 <= len(block["elements"]) <= 10 and all(_text_is_fine(each) for each in block["elements"])
        case "actions":
            ids = [each["action_id"] for each in block["elements"]]
            return 1 <= len(ids) <= 25 and len(set(ids)) == len(ids) and all(map(_button_is_fine, block["elements"]))
        case _:
            return False


def _text_is_fine(text: Json, most: int = 3_000) -> bool:
    return text["type"] in ("plain_text", "mrkdwn") and 1 <= len(text["text"]) <= most


def _button_is_fine(button: Json) -> bool:
    return (
        _text_is_fine(button["text"], 75)
        and 1 <= len(button["action_id"]) <= 255
        and len(button.get("value", "")) <= 2_000
        and len(button.get("url", "")) <= 3_000
        and button.get("style") in (None, "primary", "danger")
    )


def tables(markdown: str) -> list[tuple[int, int, int]]:
    """Rows (the first one too), columns and characters of every table that isn't in a code block."""
    found = []
    outside = re.sub(r"```.*?(```|\Z)", "", markdown, flags=re.DOTALL)
    for table in re.finditer(r"(?:^[ ]*\|.*\|[ ]*(?:\n|\Z)){2,}", outside, re.MULTILINE):
        first, line, *rest = [[cell.strip() for cell in row.strip()[1:-1].split("|")] for row in table[0].splitlines()]
        if all(re.fullmatch(r":?-+:?", cell) for cell in line):
            rows = [first, *rest]
            found.append((len(rows), len(first), sum(len(cell) for row in rows for cell in row)))
    return found


def buttons(message: Mapping[str, Any]) -> list[Json]:
    return [
        element
        for block in message.get("blocks", [])
        if block["type"] == "actions"
        for element in block["elements"]
        if element["type"] == "button"
    ]


def labels(message: Mapping[str, Any]) -> list[str]:
    return [button["text"]["text"] for button in buttons(message)]


def fields(message: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What a card asks about, as people tell it apart: the small name, and the value in a block of its own."""
    found: list[tuple[str, str]] = []
    name = None
    for block in message.get("blocks", []):
        if block["type"] == "section" and name:
            found.append((name, block["text"]["text"]))
        name = block["elements"][0]["text"] if block["type"] == "context" else None
    return found


def shown(message: Mapping[str, Any]) -> str:
    """Everything a person reads in it, buttons left out."""
    lines: list[str] = []
    if not message.get("blocks") and message.get("text"):
        lines.append(html.unescape(message["text"]))
    for block in message.get("blocks", []):
        match block["type"]:
            case "markdown":
                lines.append(block["text"])
            case "section" | "header":
                lines.append(block["text"]["text"])
            case "context":
                lines += [element["text"] for element in block["elements"]]
            case _:
                pass
    lines += [f"[{file['name']}]" for file in message.get("files", [])]
    return "\n".join(lines)
