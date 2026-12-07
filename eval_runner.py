# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: CLI entry: parse --data/--expected/--out/--trace, run the evaluation, exit 0 on pass and 1
#   on any failed check.
# WHY: load_dotenv must run before Cognee is imported, because Cognee reads its env at import time.
# ISSUE: Running it from another directory misses .env (relative path).
# ======================================================================

"""Run Steps 1-9 of the brief and assert expected_results.yaml. Exit 1 on a failed check."""

import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(".env")  # Cognee reads its environment when it is imported.

from customer360.evaluation.runner import evaluate  # noqa: E402  # needs the environment first


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trace", type=Path, default=Path("traces/run_trace.jsonl"))
    arguments = parser.parse_args()
    passed = asyncio.run(
        evaluate(arguments.data, arguments.expected, arguments.out, arguments.trace)
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
