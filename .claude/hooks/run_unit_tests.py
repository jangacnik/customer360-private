"""Stop hook: run the offline unit and property tests if Python code changed.

The tests in tests/unit are free and take seconds. Live LLM tests, Cognee
integration tests and the eval do not run here.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Final

BLOCK_EXIT_CODE: Final[int] = 2
NO_TESTS_COLLECTED_EXIT_CODE: Final[int] = 5
OUTPUT_TAIL_CHARACTERS: Final[int] = 4000
WATCHED_FOLDERS: Final[tuple[str, ...]] = ("src", "tests")
LAST_GREEN_MARKER: Final[Path] = Path(".claude/.last_green_unit_run")
UNIT_TEST_COMMAND: Final[tuple[str, ...]] = ("uv", "run", "--quiet", "pytest", "-q", "tests/unit")


def newest_python_change_time() -> float:
    change_times = (
        path.stat().st_mtime for folder in WATCHED_FOLDERS for path in Path(folder).rglob("*.py")
    )
    return max(change_times, default=0.0)


def has_code_changed_since_last_green_run() -> bool:
    last_green_time = LAST_GREEN_MARKER.stat().st_mtime if LAST_GREEN_MARKER.exists() else 0.0
    return newest_python_change_time() > last_green_time


def is_repeat_stop(hook_input: object) -> bool:
    return isinstance(hook_input, dict) and hook_input.get("stop_hook_active") is True


def main() -> int:
    if is_repeat_stop(json.load(sys.stdin)) or not has_code_changed_since_last_green_run():
        return 0
    completed = subprocess.run(UNIT_TEST_COMMAND, capture_output=True, text=True, check=False)
    if completed.returncode in (0, NO_TESTS_COLLECTED_EXIT_CODE):
        LAST_GREEN_MARKER.touch()  # STATE EDGE: the marker records the last green run.
        return 0
    print(
        "Unit tests failed. Fix them before you finish:\n"
        + completed.stdout[-OUTPUT_TAIL_CHARACTERS:],
        file=sys.stderr,
    )
    return BLOCK_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
