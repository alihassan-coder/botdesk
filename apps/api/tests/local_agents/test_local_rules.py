"""Which commands on a person's own computer "Always allow" may cover (ADR 0056): a table of cases."""

import pytest

from src.runtime.local_rules import command_of, covers, is_script, offered

BASH = "local.claude-code.Bash"


def command(text: str, tool: str = BASH) -> str | None:
    return command_of(tool, {"command": text})


@pytest.mark.parametrize(
    "text",
    [
        "npm test",
        "pnpm run build",
        "pytest tests/test_cart.py -x",
        "git status",
        "git diff --stat",
        "cargo test",
        "cd apps/web && pnpm lint 2>&1 | tail -20",
        "make check > /dev/null",
        "npm run format",
        "git switch main",
    ],
)
def test_an_ordinary_command_can_be_always_allowed(text: str) -> None:
    assert command(text) == text


@pytest.mark.parametrize(
    ("why", "text"),
    [
        ("runs anything", "python scripts/x.py"),
        ("runs anything", "bash deploy.sh"),
        ("runs anything", "npx some-package"),
        ("runs anything", "pnpm dlx some-package"),
        ("runs anything", "npm test && node evil.js"),
        ("runs anything", "C:/tools/PowerShell.EXE x.ps1"),
        ("deletes", "rm -rf dist"),
        ("deletes", "npm test; rm -rf dist"),
        ("deletes", "git reset --hard"),
        ("deletes", "npm run clean"),
        ("deletes", "find . -delete"),
        ("deletes", "rimraf ."),
        ("deletes", "git restore ."),
        ("deletes", "git checkout -- ."),
        ("deletes", "git switch --discard-changes main"),
        ("deletes", "truncate -s 0 notes.txt"),
        ("deletes", "docker-compose down -v"),
        ("deletes", "format C:"),
        ("runs anything", "py build.py"),
        ("sends", "curl https://x.example"),
        ("sends", "git push origin main"),
        ("sends", "npm publish"),
        ("a secret", "grep x .env"),
        ("a secret", "login --token abc"),
        ("another meaning next time", "echo $HOME"),
        ("another meaning next time", "echo `date`"),
        ("another meaning next time", "type %TEMP%"),
        ("another meaning next time", "NODE_ENV=x npm test"),
        ("writes a file", "echo hi > notes.txt"),
        ("reads a file into it", "psql < all.sql"),
        ("hidden characters", "npm test\u202e"),
        ("two lines", "npm test\nls"),
        ("too long to read", "echo " + "a" * 300),
        ("nothing", "  "),
    ],
)
def test_these_always_ask(why: str, text: str) -> None:
    assert command(text) is None, why


@pytest.mark.parametrize("tool", ["local.claude-code.Edit", "local.claude-code.mcp__x__run", "computer.run"])
def test_only_a_tool_that_runs_commands_gets_a_rule(tool: str) -> None:
    assert command("npm test", tool) is None


@pytest.mark.parametrize(
    "wrapped",
    [
        "/bin/zsh -lc 'npm test'",
        'bash -lc "npm test"',
        "/opt/homebrew/bin/bash -c 'npm test'",
        '"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "npm test"',
        "\"C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe\" -Command 'npm test'",
    ],
)
def test_the_shell_an_agent_wraps_its_command_in_isnt_part_of_it(wrapped: str) -> None:
    assert command(wrapped, "local.codex.commandExecution") == "npm test"


@pytest.mark.parametrize(
    "disguised",
    [
        '"$(touch PWNED)/bash" -c "npm test"',
        'touch${IFS}PWNED;/bin/bash -c "npm test"',
        './evil/sh -c "npm test"',
        'evil/bin/bash -lc "npm test"',
        '"C:\\Users\\x\\powershell.exe" -Command "npm test"',
        '/bin/bash\' -c "npm test"',
        '/bin/bash -c\n"npm test"',
        '/bin/bash -c "npm test"\u202e',
        "/home/x/usr/bin/zsh -lc 'npm test'",
        "BASH -c 'npm test'",
    ],
)
def test_only_a_systems_own_shell_is_left_out_of_the_command(disguised: str) -> None:
    """What stands before the command runs too: nothing there may pass for the shell."""
    assert command(disguised) is None


def test_a_shell_inside_the_wrapped_command_still_asks() -> None:
    assert command("bash -lc 'bash x.sh'", "local.codex.commandExecution") is None
    assert command("bash -lc 'npm test' && node x.js", "local.codex.commandExecution") is None


@pytest.mark.parametrize(
    ("text", "saved"),
    [
        ("npm test src/cart.test.ts", "npm test"),
        ("pnpm run lint", "pnpm run lint"),
        ("npm test -- --watch=false", "npm test"),
        ("npm test --script-shell=x", "npm test --script-shell=x"),  # that option, to the letter
        ("pytest tests", "pytest tests"),
    ],
)
def test_a_projects_script_is_offered_for_any_files_and_anything_else_to_the_letter(text: str, saved: str) -> None:
    assert offered(text) == saved
    assert covers(saved, text)


@pytest.mark.parametrize(
    ("saved", "text", "covered"),
    [
        ("npm test", "npm test src/a.test.ts src/b.test.ts", True),
        ("npm test", "npm run test", False),
        ("npm test", "npm testx", False),
        ("npm test", "npm test --script-shell=x", False),
        ("npm test", "npm test ../other/x.js", False),
        ("npm test", "npm test /tmp/x.js", False),
        ("npm test", "npm test C:/x.js", False),
        ("npm test", "npm test && ls", False),
        ("npm test", 'npm test "a --script-shell=x"', False),
        ("npm test", "npm test a,--script-shell=x", False),
        ("pytest tests", "pytest tests", True),
        ("pytest tests", "pytest tests/x.py", False),
        ("git status", "git status -s", False),
    ],
)
def test_what_a_saved_rule_covers(saved: str, text: str, covered: bool) -> None:
    assert covers(saved, text) is covered


def test_a_rule_says_which_of_the_two_it_is() -> None:
    assert is_script("npm test") and is_script("pnpm run build")
    assert not is_script("pytest tests") and not is_script("npm test src/a.test.ts")
