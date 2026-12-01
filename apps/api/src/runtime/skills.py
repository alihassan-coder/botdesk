"""Skills in a run (ADR 0025): the system prompt lists the bot's skills by name and description, and
`read_skill` reads one when a task needs it (its instructions, then any file they point to). Answered
inside the graph, like `find_tools`: it changes nothing, needs no approval, and only reads the bot's
own skills."""

from collections.abc import Sequence
from dataclasses import dataclass

READ_SKILL = "read_skill"
# One read's text is cut here (about 10k tokens): a SKILL.md is meant to stay well under it, and a long
# reference file is read in part rather than filling the context.
MAX_READ_CHARS = 40_000
# A skill's description in the system prompt is cut here: enough to choose by.
_DESCRIPTION_CHARS = 300

READ_SKILL_SPEC: dict[str, object] = {
    "type": "function",
    "function": {
        "name": READ_SKILL,
        "description": (
            "Read one of your skills: its instructions, or a file of it that the instructions point to. "
            "Read a skill before doing a task it's for, and follow it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The skill's name, as your skills list it."},
                "file": {
                    "type": "string",
                    "description": "A file of the skill, like references/voice.md. Leave it out for its instructions.",
                },
            },
            "required": ["name"],
        },
    },
}


@dataclass(frozen=True)
class SkillCard:
    """A skill as the system prompt lists it."""

    name: str
    description: str


SKILLS_INTRO = (
    "You have skills: know-how your team wrote down. Before you answer any message, check this list: when a "
    "skill's description fits the message (some say they're for every reply), call read_skill for it first, "
    "then answer following it exactly. Never guess what a skill says. Your skills:"
)


def skill_lines(skills: Sequence[SkillCard]) -> list[str]:
    return [SKILLS_INTRO, *(f"- {skill.name}: {_short(skill.description)}" for skill in skills)]


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _DESCRIPTION_CHARS else text[: _DESCRIPTION_CHARS - 1].rstrip() + "…"


def read_text(name: str, file: str | None, contents: str, other_files: Sequence[str]) -> str:
    """What `read_skill` answers: the text (cut at MAX_READ_CHARS) and, with the instructions, the skill's
    other files, so the bot knows what it can read next."""
    cut = len(contents) - MAX_READ_CHARS
    text = contents[:MAX_READ_CHARS] + (f"\n\n[{cut} more characters not shown]" if cut > 0 else "")
    if file or not other_files:
        return text
    listing = "\n".join(f"- {path}" for path in other_files)
    return f'{text}\n\nFiles of the skill "{name}" (read one with read_skill and its file):\n{listing}'


def not_found_text(name: str, file: str | None, skills: Sequence[str]) -> str:
    if file and name in skills:
        return f'The skill "{name}" has no file "{file}".'
    have = ", ".join(skills) if skills else "none"
    return f'You have no skill called "{name}". Your skills: {have}.'
