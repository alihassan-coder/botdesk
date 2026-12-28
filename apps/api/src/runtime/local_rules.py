"""Always allow for a member's own AI tool (ADR 0056): which commands on their computer a rule may cover, and which
site or address in the bot's browser there (ADR 0058, 0064).

A local agent asks before every command below Full access: anything can be typed there, on a real computer. A
person may say yes in advance to **the command they saw**, for one bot on that computer. Pure, no database.

A rule is one of two things:

- a project's own script that tests, checks or builds it (`trust.SAFE_COMMANDS`), also on chosen files:
  `npm test` covers `npm test src/cart.test.ts`;
- any other command, to the letter.

It never covers a command that runs whatever it's given, deletes, sends or publishes something, holds a secret,
or can mean something else next time (`$NAME`, a file it writes). Those are found by their words, anywhere in
the command. The list errs on asking: `npm run clean` isn't offered either.

For the browser a rule is a site, exactly: opening its addresses, searching and typing there. Or it's one address a
page there sends something to, with its method and what it says it does: `POST shop.example.com/api/cart (op: read)`.
Opening what does something by being opened (`browser.final`) and keeping a file (`browser.save`) have no rule.
"""

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from src.runtime.approval_rules import HARMLESS_OPTIONS, PREFIX_MAX_CHARS, RUNS_ANYTHING
from src.runtime.trust import SAFE_COMMANDS

# The longest whole command, with the shell around it.
_MAX_CHARS = PREFIX_MAX_CHARS + 120
# The agents' tools that run a command, as `local_turn_service` names them. A tool that isn't here gets no rule.
COMMAND_TOOLS = frozenset(
    {
        "local.claude-code.Bash",
        "local.codex.commandExecution",
        "local.codex.execCommand",
        *(f"local.{agent}.execute" for agent in ("opencode", "antigravity", "copilot")),
    }
)
# What the app asks about the bot's browser: only `local_turn_service` gives a question these names, from its kind.
USES_A_SITE, FINAL_ON_A_SITE = "browser.use", "browser.final"
SENDS_TO_A_SITE, SAVES_FROM_A_SITE = "browser.send", "browser.save"
_IN_ITS_BROWSER = tuple(f".{name}" for name in (USES_A_SITE, FINAL_ON_A_SITE, SENDS_TO_A_SITE, SAVES_FROM_A_SITE))
_SITE = re.compile(r"(?:[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?|\[[0-9a-f:.]+\])(?::\d{1,5})?")  # a host, and its port
# Words that keep a command asking, wherever they stand in it.
_RUNS_ANYTHING = RUNS_ANYTHING | {
    *("powershell", "pwsh", "cmd", "wsl", "start", "cscript", "wscript", "mshta", "rundll32", "regsvr32", "iex"),
    *(
        "invoke-expression",
        "start-process",
        "osascript",
        "open",
        "docker",
        "docker-compose",
        "podman",
        "kubectl",
        "exec",
        "dlx",
        "x",
    ),
}
_DELETES = {
    *("rm", "rmdir", "rimraf", "unlink", "shred", "dd", "mkfs", "del", "erase", "rd", "ri", "remove-item", "format"),
    *("mv", "move", "truncate", "restore", "checkout", "discard-changes"),  # what was there is gone
    *("reset", "clean", "prune", "drop", "delete", "destroy", "uninstall", "kill", "pkill", "taskkill"),
    *("shutdown", "reboot", "reg", "crontab", "schtasks", "launchctl", "systemctl", "chmod", "chown", "icacls"),
}
_SENDS = {
    *("curl", "wget", "scp", "sftp", "ftp", "rsync", "nc", "ncat", "telnet", "invoke-webrequest", "iwr", "irm"),
    *("invoke-restmethod", "push", "publish", "deploy", "release", "upload", "send", "mail", "gh", "aws", "gcloud"),
    *("vercel", "netlify", "heroku", "terraform"),
}
_NEVER = _RUNS_ANYTHING | _DELETES | _SENDS
_WORDS = re.compile(r"[A-Za-z0-9_-]+")
_PYTHON_LAUNCHER = re.compile(r"(?<![\w.-])py(?:\.exe)?(?!\S)", re.IGNORECASE)  # and not the "py" of a file's name
_SECRET = re.compile(r"token|secret|passw|api[_-]?key|credential|bearer|\.env\b|\.ssh|id_rsa", re.IGNORECASE)
# What a shell fills in when the command runs, and files it writes or reads through a redirect.
_FILLED_IN = re.compile(r"[$`<>%^]|\bset\s|(?:^|[\s;&|(])[A-Za-z_][A-Za-z0-9_]*=")
_HARMLESS_REDIRECTS = re.compile(r"(?<!\S)(?:2>&1|[12]?>\s?/dev/null)(?=$|[\s;&|)])")
# The shell an agent wraps its command in: `/bin/zsh -lc 'npm test'`, `"C:\…\powershell.exe" -Command 'npm test'`.
# Only a system's own shells, written out: anything else before the command would run as well, unseen.
_WRAPPED = re.compile(
    r"""(?P<around>["']?)
        (?:(?:(?:/usr(?:/local)?)?/bin/|/opt/homebrew/bin/)?(?:bash|sh|zsh|pwsh)
          |(?i:(?:[A-Z]:\\Windows\\(?:System32|SysWOW64)\\WindowsPowerShell\\v1\.0\\)?powershell(?:\.exe)?
              |(?:[A-Z]:\\Program\ Files\\PowerShell\\\d+\\)?pwsh\.exe
              |(?:[A-Z]:\\Program\ Files\\Git\\(?:usr\\)?bin\\)?bash\.exe))
        (?P=around)[ ]+(?:-lc|-c|(?i:-Command))[ ]+(?P<quote>["'])(?P<inner>[^"']+)(?P=quote)""",
    re.VERBOSE,
)
# A file or folder inside the project, or the name of a script.
_PLAIN_WORD = re.compile(r"[A-Za-z0-9_./:][A-Za-z0-9_./:-]*")


def rule_for(tool_name: str, args: Mapping[str, Any]) -> str | None:
    """What a rule on a member's computer could cover of this call: its command, its site, or the one address a page
    sends to. None: it always asks."""
    covered = all_covered(tool_name, args)
    return covered[0] if len(covered) == 1 else None


def all_covered(tool_name: str, args: Mapping[str, Any]) -> list[str]:
    """What rules have to cover, all of it, so that this goes without asking. []: it always asks."""
    if sent := sent_to(tool_name, args):
        return sent
    one = site_of(tool_name, args) or command_of(tool_name, args)
    return [one] if one else []


def sent_to(tool_name: str, args: Mapping[str, Any]) -> list[str]:
    """Each address a page wants to send to, once, as a rule names it. [] when one of them can't have a rule: the app
    says `through` only of what holds no amount, no recipient, nothing the bot wrote and nothing unreadable. Nor while
    someone's no on that site still counts: only a yes to exactly what they refused ends it."""
    if not _is_named(tool_name, SENDS_TO_A_SITE) or args.get("refused_before"):
        return []
    page = urlsplit(str(args.get("address", ""))).netloc
    covered: list[str] = []
    for each in args.get("sends", []):
        through, to = each.get("through"), urlsplit(each["address"])
        if not through or each.get("unread"):
            return []
        name = f"{through['method']} {to.netloc}{through['path']}"
        name += f" ({through['operation']})" if through["operation"] else ""
        name += f" from {page}" if page != to.netloc else ""
        if len(name) > PREFIX_MAX_CHARS or not (name.isascii() and name.isprintable()):
            return []
        if name not in covered:
            covered.append(name)
    return covered


def _is_named(tool_name: str, name: str) -> bool:
    return tool_name.startswith("local.") and tool_name.endswith(f".{name}")


def site_of(tool_name: str, args: Mapping[str, Any]) -> str | None:
    site = args.get("site")
    if not is_for_a_site(tool_name) or not isinstance(site, str) or len(site) > PREFIX_MAX_CHARS:
        return None
    return site if _SITE.fullmatch(site) else None


def is_for_a_site(tool_name: str) -> bool:
    """Whether it's the bot using a site in its browser, or a rule for that."""
    return _is_named(tool_name, USES_A_SITE)


def is_for_an_address(tool_name: str) -> bool:
    """Whether it's a page that wants to send something, or a rule for that."""
    return _is_named(tool_name, SENDS_TO_A_SITE)


def is_in_its_browser(tool_name: str) -> bool:
    """Whether a question, or a rule, is about the bot's browser on a member's computer."""
    return tool_name.startswith("local.") and tool_name.endswith(_IN_ITS_BROWSER)


def command_of(tool_name: str, args: Mapping[str, Any]) -> str | None:
    """The command of a call, as people mean it (without the shell it's wrapped in), when a rule may cover it.
    None: it always asks."""
    said = args.get("command")
    if tool_name not in COMMAND_TOOLS or not isinstance(said, str):
        return None
    command = said.strip()
    if len(command) > _MAX_CHARS or not (command.isascii() and command.isprintable()):
        return None
    if wrapped := _WRAPPED.fullmatch(command):
        command = wrapped["inner"].strip()
    if not command or len(command) > PREFIX_MAX_CHARS:
        return None
    if _FILLED_IN.search(_HARMLESS_REDIRECTS.sub(" ", command)) or _SECRET.search(command):
        return None
    if _PYTHON_LAUNCHER.search(command):
        return None
    # A project's script is known by its name ("format" there is no disk's): only what comes after it is looked at.
    script = _script(command)
    words = {_meant(word) for word in _WORDS.findall(command.removeprefix(script))}
    return None if words & _NEVER else command


def _meant(word: str) -> str:
    """`find -delete` deletes; `-x` is only an option."""
    word = word.lower()
    return word if len(word) == 2 else word.lstrip("-")


def offered(command: str) -> str:
    """What "Always allow" on this command's card saves: the project's script it runs, or the command itself (or
    the site or address: `rule_for`)."""
    return _script(command) or command


def _script(command: str) -> str:
    """The project's script a command runs, on any files; "" when it's something else."""
    words = tuple(command.split())
    return " ".join(next((script for script in SAFE_COMMANDS if _runs(script, words)), ()))


def is_script(saved: str) -> bool:
    """Whether a rule is for a project's script, on any files, and not for one command to the letter."""
    return tuple(saved.split()) in SAFE_COMMANDS


def covers(saved: str, command: str) -> bool:
    """Whether a saved rule lets this command (`command_of`) run."""
    return saved == command or (is_script(saved) and _runs(tuple(saved.split()), tuple(command.split())))


def _runs(script: tuple[str, ...], words: tuple[str, ...]) -> bool:
    """The script, with nothing after it but files in the project and options known to be harmless."""
    return words[: len(script)] == script and all(
        word in HARMLESS_OPTIONS or (_PLAIN_WORD.fullmatch(word) is not None and _inside(word))
        for word in words[len(script) :]
    )


def _inside(word: str) -> bool:
    return not word.startswith("/") and ".." not in word.split("/") and not re.match(r"[A-Za-z]:", word)
