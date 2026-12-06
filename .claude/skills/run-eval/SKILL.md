---
name: run-eval
description: Use to prove the whole system works live. Runs eval_runner 3 times from a clean state and once on the variant dataset, rejects runs without live LLM calls, compares the runs, and reports flaky checks, tokens and cost.
---

# Run the eval

Each run calls the live LLM. A run must cost less than US$1. Tell the user before you start.

1. Run the pre-checks. Stop if one fails.
   ```
   uv run python scripts/check_data_manifest.py
   uv run pytest -q tests/unit
   ```
2. Run the eval 3 times. The runner clears Cognee storage at the start of each run.
   ```
   uv run python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/run_1/ --trace results/run_1/run_trace.jsonl
   ```
   Do the same with `run_2/` and `run_3/`. Each run writes its own trace, so no run overwrites another.
3. Run the variant dataset.
   ```
   uv run python eval_runner.py --data tests/fixtures/variant/ --expected tests/fixtures/variant/expected_results.yaml --out results/variant/ --trace results/variant/run_trace.jsonl
   ```
4. Read each `results.json`. If `llm_calls.live` is 0, the run is not valid. Report it as a failure.
5. Read each run log completely. Do not read only the PASS lines.
6. Compare the checks across the runs. A check that passes in some runs and fails in others is flaky. Report flaky checks first.
7. Report a table with these columns: check, run 1, run 2, run 3, variant. Add the live calls, the tokens and the cost of each run. Show the Cognee internal LLM calls as a separate row.
8. Copy the `results.json` and `run_trace.jsonl` of one clean run to `results/results.json` and `traces/run_trace.jsonl`. Both files must come from the same run. These are the deliverables.
9. Use the `redaction-audit` skill on the kept files before a commit.
