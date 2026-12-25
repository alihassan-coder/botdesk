"""What a request to an organization's own API says it does (ADR 0060). Nobody here knows these APIs, so BotDesk goes
by their words:

- `read` never asks a person, so it opens no address that says it acts (`acting`), unless the app's own description
  lists it as something to read (`listed_to_read`): `/products/drop-shoulder-tee` is a product.
- `change` asks more than its method says when the request deletes something or moves money (`risk_of`): in its path,
  in a value whose name says what to do, in the addresses of a batch, or in the fields of a GraphQL mutation.

A word too many costs one question; one that isn't here is missed."""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any
from urllib.parse import parse_qsl, unquote

from botdesk_plugin_sdk import RiskClass

from src.own_apis import graphql
from src.own_apis.address import Pairs, as_read
from src.own_apis.description import Operation, same_path

# Words that say the address does something, first or last in a step of the path. Some APIs act on a plain GET
# (`/sendMessage`, `/users/3/delete`).
_ACTS = frozenset(
    {
        *("send", "create", "add", "insert", "update", "edit", "put", "patch", "save", "write", "submit"),
        *("delete", "remove", "destroy", "purge", "clear", "reset", "revoke", "cancel", "pay", "buy", "reserve"),
        *("approve", "accept", "confirm", "reject", "decline", "publish", "unpublish", "execute", "empty"),
        *("enable", "disable", "activate", "deactivate", "restart", "subscribe", "unsubscribe", "logout", "merge"),
        *("void", "capture", "forward", "resend", "ban", "unban", "kick", "unmark", "assign", "unassign"),
        *("shutdown", "reboot", "terminate", "kill", "suspend", "wipe", "erase", "drop", "truncate", "flush"),
        *("rename", "replace", "overwrite", "upsert", "restore", "revert", "rollback", "undo", "undelete", "expire"),
        *("invalidate", "regenerate", "rotate", "install", "uninstall", "deploy", "undeploy", "upgrade", "downgrade"),
        *("attach", "detach", "unlink", "unlock", "unblock", "mute", "unmute", "unpin", "unfollow", "unlike"),
        *("unarchive", "reopen", "redeem", "withdraw", "fulfill", "finalize", "promote", "demote", "notify"),
        *("broadcast", "apply", "toggle", "increment", "decrement", "signout", "logoff", "exec", "eval", "retry"),
    }
)
# These name things and people as often (`/order/12`, `/post/7`, `/users/mark`): they count first with more behind
# them (`postMessage`), where an address names what to do (`chat.archive`, `orders/7:close`), and alone at its end
# behind one thing's number (`/orders/7/refund`).
_ACTS_OR_THINGS = frozenset(
    {
        *("post", "set", "new", "close", "archive", "charge", "refund", "transfer", "payout", "purchase", "return"),
        *("checkout", "order", "book", "invite", "share", "start", "stop", "run", "trigger", "register", "grant"),
        *("login", "signup", "move", "upload", "import", "block", "follow", "like", "vote", "release", "copy"),
        *("clone", "duplicate", "pin", "reply", "lock", "link", "sync", "process", "pause", "resume", "join"),
        *("leave", "deposit", "claim", "complete", "finish", "ship", "call", "mark", "trash"),
    }
)
# Things whose names begin with one of those words, in the singular.
_THINGS = frozenset(
    {
        *("addon", "payrun", "payitem", "payslip", "payperiod", "paytemplate", "paymethod", "mergerequest"),
        *("deploykey", "deploytoken", "edithistory", "updatehistory", "patchnote", "releasenote", "sharelink"),
        *("orderitem", "orderline", "orderhistory", "orderstatus", "purchaseorder", "checkoutsession", "posttype"),
        *("calllog", "callrecording", "runstep", "runhistory", "importjob", "syncstatus", "linktype", "returnreason"),
    }
)

# The same without anything between the words (`deleteorder`): how a word may go on without saying so.
_GOES_ON = r"(?:l?ed|d|s|es|rs?|ers?|l?ing|ting|l?ations?|able|d(?:at|by|on|after|before|since))"
_DELETES_GLUED = (
    rf"(?:delete|remove|destroy|purge|erase|truncate)(?!{_GOES_ON}$)[a-z]{{3,}}"
    r"|[a-z]{3,}(?:delete|remove|destroy|purge)"
)
_ACTS_GLUED = re.compile(
    rf"{_DELETES_GLUED}|(?:cancel|create|update|revoke|approve|unsubscribe)(?!{_GOES_ON}$)[a-z]{{3,}}|[a-z]{{3,}}cancel"
    r"|send(?:e?mail|message|msg|sms|text|push|noti|invoice|photo|file|doc|video|voice|money|pay|code|otp|now|all|to)"
    r"[a-z]*"
)

# What makes a change ask as a deletion does, and what `read` opens nowhere…
_DELETES = frozenset(
    {
        *("delete", "del", "remove", "rm", "destroy", "purge", "wipe", "erase", "drop", "truncate", "trash", "clear"),
        *("empty", "flush", "expunge", "discard", "terminate", "uninstall", "deprovision", "decommission"),
        *("deletion", "deletions", "removal", "removals", "erasure", "erasures"),
    }
)
_DELETES_AS_ONE = re.compile(_DELETES_GLUED)
# Of those: the ones that name a thing as well (`/trash`), and the ones products and people are called too, unless one
# of these follows (`drop-table-users`).
_DELETED_THINGS = frozenset({"trash", "deletion", "deletions", "removal", "removals", "erasure", "erasures"})
_IN_NAMES = frozenset({"drop", "clear", "empty", "trash", "flush", "wipe", "discard"})
_NOT_IN_NAMES = frozenset(
    {
        *("all", "table", "tables", "database", "databases", "schema", "index", "column", "collection", "cache"),
        *("cart", "queue", "user", "users", "order", "orders", "data", "everything", "history", "bin"),
    }
)
# … and what makes it ask as spending does: a verb anywhere, or what is posted to.
_PAYS = frozenset(
    {
        *("pay", "charge", "refund", "capture", "transfer", "purchase", "buy", "checkout", "payout", "withdraw"),
        *("deposit", "disburse", "reimburse", "remit", "donate", "debit", "credit", "topup", "recharge", "repay"),
        *("settle", "wire"),
    }
)
_MONEY = _PAYS | {
    *("payment", "payments", "payouts", "charges", "refunds", "captures", "transfers", "purchases", "checkouts"),
    *("withdrawal", "withdrawals", "deposits", "disbursement", "disbursements", "reimbursement", "reimbursements"),
    *("remittance", "remittances", "donation", "donations", "debits", "credits", "topups", "settlement"),
    *("settlements", "payroll", "payrolls", "payrun", "payruns", "repayment", "repayments"),
}
_PAYS_AS_ONE = re.compile(
    rf"(?:refund|charge|transfer|capture|payout|purchase)(?!{_GOES_ON}$)[a-z]{{3,}}"
    r"|[a-z]{3,}(?:payments?|refunds?|payouts?|transfers?|checkout)|(?!dis|sur)[a-z]{3,}charge"
    r"|pay(?:invoice|bill|order|now)[a-z]*"
)

# Names whose value says what to do: `?action=delete_order`, `{"op": "remove"}`, `?method=flickr.photos.delete`.
_SAYS_WHAT = frozenset(
    {
        *("action", "method", "cmd", "op", "command", "operation", "do", "act", "func", "function", "task", "verb"),
        *("mode", "http_method", "httpmethod", "request_method", "requestmethod", "operationname", "operation_name"),
    }
)
_MAY_SAY_ELSE = frozenset({"mode", "task"})  # `?mode=share`, `{"task": "Delete the old logo"}`: only what's plain
_METHODS = frozenset({"method", "http_method", "httpmethod", "request_method", "requestmethod", "verb"})
# Names of another request's address, in a batch: `{"requests": [{"method": "POST", "url": "/orders/7/refund"}]}`…
_ADDRESSES = frozenset({"url", "uri", "path", "endpoint", "route", "relative_url", "relativeurl"})
_ORIGIN = re.compile(r"(?:[a-z][a-z0-9+.-]*:)?//[^/]*", re.I)
_A_FILE = re.compile(r"\.(?:jpe?g|png|gif|webp|avif|svg|ico|pdf|mp[34]|mov|csv|txt|zip)$", re.I)  # … not a picture's
# In a JSON Patch, `path` is a place in what is changed: `{"op": "replace", "path": "/payment/note"}`.
_PATCHES = frozenset({"add", "remove", "replace", "move", "copy", "test"})
# Names that hold a GraphQL document.
_DOCUMENTS = frozenset({"query", "mutation", "document", "graphql", "gql"})

_TOKENS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_VERSION = re.compile(r"v\d.*|\d+\.\d.*|\d{4}-\d\d.*", re.I)  # `/v1/checkout` isn't the checkout of number v1
_FILLED_IN = re.compile(r"\{[^{}]*\}")  # `{id}` in a described path
_CODE = re.compile(r"[a-z]+(?:[A-Z][a-z]*)+")  # `sendEmail`: a name in a program, not a product's or a person's

# How a description words an address that only reads, and what stands behind a verb that means it ("Close a ticket").
_READS = frozenset(
    {
        *("get", "gets", "list", "lists", "retrieve", "retrieves", "fetch", "fetches", "show", "shows", "view"),
        *("read", "reads", "find", "finds", "search", "searches", "look", "check", "checks", "count", "counts"),
    }
)
_ARTICLES = frozenset({"a", "an", "the", "this", "all", "one", "your", "every", "multiple", "existing"})


# Reading


def acting(path: str) -> str | None:
    """The step of a path that says it does something, or None when it only names things."""
    steps = steps_of(path)
    return next((step for step in steps if _acts(step)), None) or (steps[-1] if _done_to_a_thing(steps) else None)


def acting_value(query: Pairs) -> str | None:
    """The same for what a query says to do."""
    for name, value in query:
        told_by = _told_by(_parts(name))
        if not told_by:
            continue
        words = _with_pairs(_words(value))
        looked_for = _ACTS | _DELETES if told_by in _MAY_SAY_ELSE else _VERBS
        if looked_for.intersection(words) or any(_ACTS_GLUED.fullmatch(word) for word in words):
            return f"{name}={value}"
    return None


def listed_to_read(operations: Sequence[Operation], path: str) -> bool:
    """Whether the app's own description lists this path as a GET, in words that don't say it acts."""
    steps = steps_of(path)
    whole = "/" + "/".join(steps)
    here = [operation for operation in operations if "?" not in whole and same_path(operation["path"], whole)]
    if not here:
        return False
    fewest = min(operation["path"].count("{") for operation in here)
    # `/orders/{id}` says nothing about `/orders/delete` when that is described too, with a POST.
    nearest = [operation for operation in here if operation["path"].count("{") == fewest]
    entry = next((operation for operation in nearest if operation["method"] == "GET"), None)
    if entry is None or _worded_as_acting(entry):
        return False
    described = entry["path"].strip("/").split("/")
    filled = [at for at, place in enumerate(described) if "{" in place]
    return all(steps[at] and not _a_command(steps, described, at) for at in filled)


def steps_of(path: str) -> list[str]:
    """The steps of a path as its server reads them."""
    for _ in range(4):
        path = unquote(path)
    return path.strip("/").split("/")


def _worded_as_acting(operation: Operation) -> bool:
    steps = operation["path"].strip("/").split("/")
    if any(_acts(_FILLED_IN.sub("", step)) and step.lower() not in _DELETED_THINGS for step in steps):
        return True
    first, second = [*_words(str(operation["what"])[:200]), "", ""][:2]
    if not _is_a_thing(first + second):
        verb = next((word for word in (first, first.removesuffix("s"), first.removesuffix("es")) if word in _VERBS), "")
        if verb in _ACTS or verb in _DELETES - _DELETED_THINGS or _ACTS_GLUED.fullmatch(first):
            return True
        if verb in _ACTS_OR_THINGS and verb != "return" and second in _ARTICLES:  # "Return all orders" reads
            return True
    return first not in _READS and _done_to_a_thing([_FILLED_IN.sub("1", step) for step in steps])


_VERBS = _ACTS | _ACTS_OR_THINGS | _DELETES


def _acts(step: str) -> bool:
    for position, part in enumerate(re.split(r"[.:;,]", step)):
        words = _words(part)
        if not words:
            continue
        if _is_a_thing("".join(words[:2])):
            words = words[2:] or [""]
        ends = {words[0], words[-1], "".join(words[:2]), "".join(words[-2:])}
        if (_ACTS | _DELETES) & ends or any(_ACTS_GLUED.fullmatch(word) for word in (words[0], words[-1])):
            return True
        if words[0] in _ACTS_OR_THINGS and (position > 0 or len(words) > 1):
            return True
    return False


def _done_to_a_thing(steps: Sequence[str]) -> bool:
    """`/orders/7/refund`: such a word alone at the end, behind one thing's number."""
    before, last = steps[-2] if len(steps) > 1 else "", steps[-1]
    return last.lower() in _ACTS_OR_THINGS and bool(re.search(r"\d", before)) and not _VERSION.fullmatch(before)


def _a_command(steps: Sequence[str], described: Sequence[str], at: int) -> bool:
    """Whether what stands where a described path has a `{name}` says what to do (`batch-delete`): more likely another
    address than a thing called that. `drop-shoulder-tee` and `write-good` are things."""
    step, place, before = steps[at], _in_braces(described[at]), described[at - 1] if at else ""
    words = _words(step)
    if not words or _is_a_thing("".join(words)):
        return False
    acts = _acts(step)
    if at == 0:  # no `/products/` before it says what it is
        return acts
    behind_one = "{" in before and (_is_an_id(_in_braces(before)) or re.search(r"\d", steps[at - 1]) is not None)
    if behind_one or as_read(place) in _SAYS_WHAT:  # `/items/{id}/{action}`
        return acts or step.lower() in _ACTS_OR_THINGS
    if not acts:
        return False
    first, last = words[0], words[-1]
    if _CODE.fullmatch(step) or last in _DELETES or first in _DELETES - _IN_NAMES:
        return True
    if _ACTS_GLUED.fullmatch(first) or _ACTS_GLUED.fullmatch(last):
        return True
    if first in _DELETES:
        return len(words) < 3 or words[1] in _NOT_IN_NAMES
    if len(words) > 2:  # `save-the-date-card`
        return False
    return last in _ACTS or "".join(words) in _ACTS or (first in _ACTS and _is_an_id(place))


def _in_braces(place: str) -> str:
    return place[1:-1] if _FILLED_IN.fullmatch(place) else ""


def _is_an_id(name: str) -> bool:
    return name.lower().endswith(("id", "number", "key"))


def _is_a_thing(words: str) -> bool:
    return words in _THINGS or words.removesuffix("s") in _THINGS


# Changing


def risk_of(path: str, said: Pairs, body: Any = None, *, base: str = "") -> RiskClass:
    """What a change is, by its words: `destructive`, `spend`, or what any other is. `said`: the names and values of
    its query and its form. `base`: the path the app's address itself has."""
    told = _told(said, body)
    places = [(steps_of(base), steps_of(path), True)]
    for address, reads in told.addresses:
        where, _, query = address.partition("#")[0].partition("?")
        told.take(parse_qsl(query))
        places.append(([], steps_of(_ORIGIN.sub("", where, count=1)), not reads))
    steps = [step for _, these, _ in places for step in these]
    fields = _fields_changed(told.documents)
    if fields is None or any(_has(text, _DELETES, _DELETES_AS_ONE) for text in [*steps, *told.values, *fields]):
        return "destructive"
    if (
        any(_has(step, _PAYS, _PAYS_AS_ONE) for step in steps)
        or any(_has(text, _MONEY, _PAYS_AS_ONE) for text in [*told.values, *fields])
        or any(_posts_to_money(before + these) for before, these, changes in places if changes)
    ):
        return "spend"
    return "external-send"


@dataclass
class _Told:
    """What a request holds where it can say what to do."""

    values: list[str] = field(default_factory=list)  # of names like `action`
    addresses: list[tuple[str, bool]] = field(default_factory=list)  # of a batch, and whether each is only read
    documents: list[str] = field(default_factory=list)  # GraphQL

    def take(self, said: Iterable[tuple[str, Any]], *, listed: bool = False) -> None:
        """Names and values that stand beside each other. `listed`: in a list, so perhaps one of a batch."""
        texts = [(_parts(name), value) for name, value in said if isinstance(value, str)]
        methods = [value.strip().upper() for parts, value in texts if parts[-1] in _METHODS]
        documents = [value for parts, value in texts if parts[-1] in _DOCUMENTS and "{" in value]
        self.documents += documents
        for parts, value in texts:
            last, spaced = parts[-1], " " in value.strip()
            if last in _DOCUMENTS or (documents and last in ("operationname", "operation_name")):
                continue  # the document says what it does, whatever it's called
            told_by = _told_by(parts)
            if told_by and not (spaced and (told_by == "task" or told_by != _one(last))):
                self.values.append(value)
            if _one(last) in _ADDRESSES and (listed or methods) and not _is_a_file(value):
                self.addresses.append((value, bool(methods) and set(methods) <= {"GET", "HEAD"}))


def _told(said: Pairs, body: Any) -> _Told:
    told = _Told()
    told.take(said, listed=any(re.search(r"\[\d*\]", name) for name, _ in said))
    left: list[tuple[str, bool, Any]] = [("", False, body)]
    while left:
        name, listed, value = left.pop()
        if isinstance(value, Mapping):
            patch = listed and str(value.get("op")).lower() in _PATCHES and ("value" in value or "from" in value)
            left += [(str(inner), listed, each) for inner, each in value.items() if isinstance(each, Mapping | list)]
            told.take(((f"{name}[{inner}]", each) for inner, each in value.items()), listed=listed and not patch)
        elif isinstance(value, list):
            left += [(name, True, each) for each in value if isinstance(each, Mapping | list)]
            told.take(((name, each) for each in value), listed=True)
    return told


def _fields_changed(documents: Sequence[str]) -> list[str] | None:
    """What the mutations among these change. None: nobody can tell. A document without that word holds none."""
    documents = [each for each in documents if "mutation" in each]
    if sum(map(len, documents)) > graphql.MAX_TEXT:
        return None
    try:
        names = [name for each in documents for name in graphql.mutated(each)]
    except graphql.Unreadable:
        return None
    return [re.sub(r"\d+", "_", name) for name in names]  # nobody makes an id of these: `payV2` pays


def _is_a_file(address: str) -> bool:
    return _A_FILE.search(address.partition("#")[0].partition("?")[0]) is not None


# Names


def _parts(name: str) -> list[str]:
    """`requests[0][action]` is `action` of `requests`."""
    parts = [as_read(part).strip("_") for part in re.split(r"[\[\]]", name)]
    return [part for part in parts if part and not part.isdigit()] or [""]


def _told_by(parts: Sequence[str]) -> str:
    """The name that makes a value say what to do: its own, or what it's a part of (`{"action": {"type": "delete"}}`).
    Empty when neither does."""
    last, before = _one(parts[-1]), _one(parts[-2]) if len(parts) > 1 else ""
    if last in _SAYS_WHAT:
        return last
    return before if before in _SAYS_WHAT - _MAY_SAY_ELSE else ""


def _one(name: str) -> str:
    """`actions` is `action`."""
    return name.removesuffix("s")


def _has(text: str, words: frozenset[str], as_one: re.Pattern[str]) -> bool:
    found = _words(text)
    return not words.isdisjoint(_with_pairs(found)) or any(as_one.fullmatch(word) for word in found)


def _posts_to_money(steps: Sequence[str]) -> bool:
    """`/payments`, `/payments/7` and `/payments/7/confirm`, but not `/payments/7/notes`."""
    for step in reversed(steps):
        if _has(step, _MONEY, _PAYS_AS_ONE):
            return True
        one_of_them = not _words(step) or re.search(r"\d", step)  # `7`, `pi_3Nf2`
        if not one_of_them and not _acts(step) and step.lower() not in _ACTS_OR_THINGS:
            return False
    return False


# Words


def _words(text: str) -> list[str]:
    """The words of `batch-delete`, `deleteUser` or `send_sms_v2`. A number is none, and in `cus_Nf3add9`, which
    nobody wrote, neither is anything short."""
    found: list[str] = []
    for piece in re.split(r"[^A-Za-z0-9]+", text):
        tokens = _TOKENS.findall(piece)
        made_up = re.search(r"[A-Za-z]\d|\d[A-Za-z]", piece) or (len(tokens) > 3 and len(piece) <= 2.5 * len(tokens))
        found += [each.lower() for each in tokens if not each.isdigit() and (len(each) > 3 or not made_up)]
    return found


def _with_pairs(words: Sequence[str]) -> list[str]:
    """And each two neighbours as one: `log_out` is `logout`."""
    return [*words, *(one + other for one, other in pairwise(words))]
