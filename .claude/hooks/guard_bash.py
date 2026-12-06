"""PreToolUse hook: block shell commands that bypass the repository guardrails.

Standard library only, so it starts fast without the project environment.
The permission deny list catches the plain forms. This hook catches the forms
that a prefix match misses: flags in other positions, chained commands and
shell writes.
"""

import json
import re
import sys
from typing import Final

BLOCK_EXIT_CODE: Final[int] = 2

BLOCK_RULES: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (
        re.compile(r"--no-verify\b|\bgit\b[^|;&]*\bcommit\b[^|;&]*\s-[a-zA-Z]*n[a-zA-Z]*(\s|$)"),
        "Blocked: skipping git hooks is not allowed. Fix the failing hook.",
    ),
    (
        re.compile(r"\bgit\b[^|;&]*\bpush\b"),
        "Blocked: the agent does not push. The user pushes.",
    ),
    (
        re.compile(r"\bgit\b[^|;&]*\brebase\b[^|;&]*(-i\b|--autosquash)|--squash\b"),
        "Blocked: no squash. Keep the commit history.",
    ),
    (
        re.compile(
            r"(\brm\b|\bmv\b|\bcp\b|\bsed\s+-i\b|\btee\b|>{1,2})[^|;&]*(^|[\s\"'./\\])data[/\\]"
        ),
        "Blocked: data/ is read-only. Put test data in tests/fixtures/.",
    ),
    (
        re.compile(r"(^|[\s;&|])(uvx|pipx\s+run|uv\s+tool\s+run)\b"),
        "Blocked: tools run outside uv.lock. Add the tool to pyproject.toml and use uv run.",
    ),
    (
        re.compile(r"(^|[\s\"'/\\])\.env(\s|$|[\"'])"),
        "Blocked: do not read .env. Use .env.example for the variable names.",
    ),
)


def block_reason(command: str) -> str | None:
    return next((reason for pattern, reason in BLOCK_RULES if pattern.search(command)), None)


def command_from(hook_input: object) -> str:
    if not isinstance(hook_input, dict):
        return ""
    tool_input = hook_input.get("tool_input")
    return str(tool_input.get("command", "")) if isinstance(tool_input, dict) else ""


def main() -> int:
    reason = block_reason(command_from(json.load(sys.stdin)))
    if reason is None:
        return 0
    print(reason, file=sys.stderr)
    return BLOCK_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
