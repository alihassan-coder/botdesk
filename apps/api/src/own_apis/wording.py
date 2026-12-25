"""What a request to an organization's own API says it does (ADR 0060). Nobody here knows these APIs, so BotDesk goes
by their words:

- `read` never asks a person, so it opens no address that says it acts (`acting`), unless the app's own description
  lists it as something to read (`listed_to_read`): `/products/drop-shoulder-tee` is a product.
- `change` asks more than its method says when the request deletes something or moves money (`risk_of`).

A word too many costs one question; one that isn't here is missed."""

import re
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
from typing import Any
from urllib.parse import unquote

from botdesk_plugin_sdk import RiskClass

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
_NAMES = re.compile(r"(?:drop|new)-(?!all-|as-)[a-z0-9]+(?:-[a-z0-9]+)+")  # `drop-shoulder-tee`, `new-balance-574`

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

# What makes a change ask as a deletion does…
_DELETES = frozenset(
    {
        *("delete", "del", "remove", "rm", "destroy", "purge", "wipe", "erase", "drop", "truncate", "trash", "clear"),
        *("empty", "flush", "expunge", "discard", "terminate", "uninstall", "deprovision", "decommission"),
        *("deletion", "deletions", "removal", "removals", "erasure", "erasures"),
    }
)
_DELETES_AS_ONE = re.compile(_DELETES_GLUED)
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
        *("mode", "http_method", "httpmethod", "request_method", "requestmethod"),
    }
)
_MAY_SAY_ELSE = frozenset({"mode", "task"})  # `?mode=share`, `{"task": "Delete the old logo"}`: only what's plain

_TOKENS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_VERSION = re.compile(r"v\d.*|\d+\.\d.*|\d{4}-\d\d.*", re.I)  # `/v1/checkout` isn't the checkout of number v1
_FILLED_IN = re.compile(r"\{[^{}]*\}")  # `{id}` in a described path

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
        plain = as_read(name).strip("_")
        if plain not in _SAYS_WHAT:
            continue
        words = _with_pairs(_words(value))
        looked_for = _ACTS if plain in _MAY_SAY_ELSE else _ACTS | _ACTS_OR_THINGS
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
    return not any(_a_command(step) for place, step in zip(described, steps, strict=True) if "{" in place)


def steps_of(path: str) -> list[str]:
    """The steps of a path as its server reads them."""
    for _ in range(4):
        path = unquote(path)
    return path.strip("/").split("/")


def _worded_as_acting(operation: Operation) -> bool:
    steps = operation["path"].strip("/").split("/")
    if any(_acts(_FILLED_IN.sub("", step)) for step in steps):
        return True
    first, second = [*_words(str(operation["what"])[:200]), "", ""][:2]
    if not _is_a_thing(first + second):
        verb = next((word for word in (first, first.removesuffix("s"), first.removesuffix("es")) if word in _VERBS), "")
        if verb in _ACTS or _ACTS_GLUED.fullmatch(first):
            return True
        if verb in _ACTS_OR_THINGS and verb != "return" and second in _ARTICLES:  # "Return all orders" reads
            return True
    return first not in _READS and _done_to_a_thing([_FILLED_IN.sub("1", step) for step in steps])


_VERBS = _ACTS | _ACTS_OR_THINGS


def _acts(step: str) -> bool:
    if _NAMES.fullmatch(step):
        return False
    for position, part in enumerate(re.split(r"[.:;,]", step)):
        words = _words(part)
        if not words:
            continue
        if _is_a_thing("".join(words[:2])):
            words = words[2:] or [""]
        ends = {words[0], words[-1], "".join(words[:2]), "".join(words[-2:])}
        if _ACTS & ends or any(_ACTS_GLUED.fullmatch(word) for word in (words[0], words[-1])):
            return True
        if words[0] in _ACTS_OR_THINGS and (position > 0 or len(words) > 1):
            return True
    return False


def _done_to_a_thing(steps: Sequence[str]) -> bool:
    """`/orders/7/refund`: such a word alone at the end, behind one thing's number."""
    before, last = steps[-2] if len(steps) > 1 else "", steps[-1]
    return last.lower() in _ACTS_OR_THINGS and bool(re.search(r"\d", before)) and not _VERSION.fullmatch(before)


def _a_command(step: str) -> bool:
    """`delete` or `batch-delete` where a described path has a thing's name: more likely another address than a thing
    called that."""
    words = _words(step)
    if not 0 < len(words) <= 2 or _is_a_thing("".join(words)):
        return False
    return not _ACTS.isdisjoint((*words, "".join(words))) or any(_ACTS_GLUED.fullmatch(word) for word in words)


def _is_a_thing(words: str) -> bool:
    return words in _THINGS or words.removesuffix("s") in _THINGS


# Changing


def risk_of(path: str, said: Iterable[tuple[str, Any]], *, base: str = "") -> RiskClass:
    """What a change is, by its words: `destructive`, `spend`, or what any other is. `said`: every name and value it
    sends, wherever they stand (`names_and_values`). `base`: the path the app's address itself has."""
    steps = steps_of(path)
    values = [value for name, value in said if isinstance(value, str) and _says_what(name, value)]
    if any(_has(text, _DELETES, _DELETES_AS_ONE) for text in [*steps, *values]):
        return "destructive"
    pays = any(_has(step, _PAYS, _PAYS_AS_ONE) for step in steps)
    if pays or any(_has(value, _MONEY, _PAYS_AS_ONE) for value in values) or _posts_to_money(steps_of(base) + steps):
        return "spend"
    return "external-send"


def names_and_values(body: Any) -> Iterable[tuple[str, Any]]:
    """Every name in a JSON body with its value, however deep; a list's own values each by the list's name."""
    left: list[tuple[str, Any]] = [("", body)]
    while left:
        name, value = left.pop()
        if isinstance(value, Mapping):
            left += [(str(inner), each) for inner, each in value.items()]
        elif isinstance(value, list):
            left += [(name, each) for each in value]
        else:
            yield name, value


def _says_what(name: str, value: str) -> bool:
    """Also inside brackets, as forms write it: `data[action]`."""
    plain = {as_read(part).strip("_") for part in re.split(r"[\[\]]", name)}
    return not _SAYS_WHAT.isdisjoint(plain) and not ("task" in plain and " " in value.strip())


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
