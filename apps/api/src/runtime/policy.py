"""The policy: security level and risk class → auto, ask or deny (ADR 0004 §4 and §5, and ADR 0030
for Full access, which never asks).

A pure function, no database: inputs in, decision out, so a table of cases can test it.
Every decision comes with a trace that says why, e.g.
`level=Ask before acting · risk=external-send · tainted=no → ask`.
"""

from dataclasses import dataclass
from typing import Literal

from botdesk_plugin_sdk import RISK_CLASSES, Egress, RiskClass

from src.models.bot import SecurityLevel
from src.runtime.addresses import Source

Decision = Literal["auto", "ask", "deny"]

LEVELS: tuple[SecurityLevel, ...] = ("read-only", "ask-before-acting", "autonomous", "full-access")  # strictest first
LEVEL_NAMES: dict[SecurityLevel, str] = {
    "read-only": "Read only",
    "ask-before-acting": "Ask before acting",
    "autonomous": "Autonomous within limits",
    "full-access": "Full access",
}
# The loosest level a bot reaches without a person choosing it: the default for new bots, templates
# and the Manager's platform tools stop here, and only an owner raises the ceiling above it (ADR 0030).
HIGHEST_WITHOUT_A_PERSON: SecurityLevel = "autonomous"


def _row(*decisions: Decision) -> dict[RiskClass, Decision]:
    return dict(zip(RISK_CLASSES, decisions, strict=True))


# The table from ADR 0004. Columns: read, write-internal, write-external, external-send,
# spend, destructive, credential.
POLICY: dict[SecurityLevel, dict[RiskClass, Decision]] = {
    "read-only": _row("auto", "auto", "deny", "deny", "deny", "deny", "deny"),
    "ask-before-acting": _row("auto", "auto", "ask", "ask", "ask", "ask", "ask"),
    "autonomous": _row("auto", "auto", "auto", "auto", "ask", "ask", "ask"),
    "full-access": _row("auto", "auto", "auto", "auto", "auto", "auto", "auto"),  # ADR 0030
}

# Risk classes whose calls change nothing outside BotDesk. Above them, a tainted run always asks
# (§5), and a call that may have half run stops for a person (tool_pipeline, §2).
STAYS_INSIDE: frozenset[RiskClass] = frozenset({"read", "write-internal"})
_TAINT_FREE = STAYS_INSIDE
# Ends the trace of a call that asks only because a local agent has read its member's computer (ADR 0042):
# the web explains it (`lib/approval-text.ts`).
READ_TRACE = "it has read this computer"


@dataclass(frozen=True)
class PolicyDecision:
    decision: Decision
    risk: RiskClass  # after taint rules (an open read in a tainted run counts as external-send)
    trace: str


def strictest_level(*levels: SecurityLevel) -> SecurityLevel:
    """The effective level: the strictest of the organization's ceiling, the bot's and the routine's."""
    return min(levels, key=LEVELS.index)


def looser_than(level: SecurityLevel, ceiling: SecurityLevel) -> bool:
    """Whether `level` lets a bot do more on its own than `ceiling` allows."""
    return LEVELS.index(level) > LEVELS.index(ceiling)


def effective_risk(risk: RiskClass, *, egress: Egress, tainted: bool, address: Source | None = None) -> RiskClass:
    """A tool that can reach any address could leak data in the URL, so once the run has read
    outside text an `open` read is treated as sending something out. Unless all it sends is an `address`
    the bot was given, word for word (ADR 0037): then it's a read. Only a read: anything that does more
    with an address still asks."""
    if risk == "read" and address is not None:
        return risk
    if tainted and egress == "open" and RISK_CLASSES.index(risk) < RISK_CLASSES.index("external-send"):
        return "external-send"
    return risk


def carries_out(risk: RiskClass, egress: Egress) -> bool:
    """Whether a call can take what an agent has read out of BotDesk: it sends something, or reaches any
    address. A draft or a note stays where the bot already works (ADR 0042)."""
    return egress == "open" or risk == "external-send"


def decide(
    level: SecurityLevel,
    risk: RiskClass,
    *,
    tainted: bool,
    egress: Egress = "fixed",
    address: Source | None = None,
) -> PolicyDecision:
    """Look up the table, then apply the stricter-only taint rule (every level but Full access, which
    the organization's owner chose knowing it acts after outside text too: ADR 0030 §2). `address`: who
    gave the addresses the call opens, when it sends nothing else (`addresses.opening`)."""
    risk = effective_risk(risk, egress=egress, tainted=tainted, address=address)
    decision = POLICY[level][risk]
    if tainted and decision == "auto" and risk not in _TAINT_FREE and level != "full-access":
        decision = "ask"
    said = f"level={LEVEL_NAMES[level]} · risk={risk} · tainted={'yes' if tainted else 'no'}"
    trace = f"{said}{f' · address={address}' if address else ''} → {decision}"
    return PolicyDecision(decision=decision, risk=risk, trace=trace)
