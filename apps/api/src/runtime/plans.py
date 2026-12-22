"""Visible plans: a bot with a job of several steps shows them as a checklist in its reply, and ticks
them off as it goes (`update_plan`). Answered inside the run's graph, like `find_tools`: it changes
nothing in the world, needs no approval, and only shows text the bot wrote to the people in the chat.
The checklist is the web's "work-log" card; the latest plan is saved with the reply. A local agent's plan
(ADR 0036) shows the same way: the desktop app sends it as the agent changes it."""

from collections.abc import Mapping
from typing import Any, Literal

UPDATE_PLAN = "update_plan"
MAX_STEPS = 12
STEP_CHARS = 120
STATUSES = ("pending", "in_progress", "done")
StepStatus = Literal["pending", "in_progress", "done"]

UPDATE_PLAN_SPEC: dict[str, object] = {
    "type": "function",
    "function": {
        "name": UPDATE_PLAN,
        "description": (
            "Show the people in the chat your plan for a job with several steps, as a checklist, and keep it up "
            "to date: mark the step you're on in_progress and finished steps done. Send the whole list each time."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "maxItems": MAX_STEPS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "step": {"type": "string", "description": "What this step does, in a few words."},
                            "status": {"type": "string", "enum": list(STATUSES)},
                        },
                        "required": ["step", "status"],
                    },
                }
            },
            "required": ["steps"],
        },
    },
}


def plan_steps(args: Mapping[str, Any]) -> list[dict[str, str]] | str:
    """The plan the bot sent, tidied, or why it can't be shown (told to the bot)."""
    steps = args.get("steps")
    if not isinstance(steps, list) or not steps:
        return "Send the steps: a list of {step, status}."
    if len(steps) > MAX_STEPS:
        return f"Keep the plan to {MAX_STEPS} steps or fewer: group small ones."
    tidy: list[dict[str, str]] = []
    for item in steps:
        text = " ".join(str(item.get("step", "")).split()) if isinstance(item, Mapping) else ""
        status = item.get("status") if isinstance(item, Mapping) else None
        if not text or status not in STATUSES:
            return 'Each step needs its words and a status: "pending", "in_progress" or "done".'
        tidy.append({"step": text[:STEP_CHARS], "status": str(status)})
    return tidy


def plan_part(steps: list[dict[str, str]]) -> dict[str, Any]:
    """The plan as the reply's checklist card."""
    return {
        "type": "work-log",
        "title": "Plan",
        "items": [
            {"label": s["step"], "done": s["status"] == "done", "active": s["status"] == "in_progress"} for s in steps
        ],
    }


def updated_text(steps: list[dict[str, str]]) -> str:
    done = sum(1 for s in steps if s["status"] == "done")
    return f"Plan shown in the chat: {done} of {len(steps)} done."
