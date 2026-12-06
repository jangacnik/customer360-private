# Customer 360 Memory on Cognee

A memory service for one retail customer at a time. It reads events and chat sessions, builds a typed graph in Cognee, answers questions with claims that code derives from the graph, and checks every action request with rules and a guard model before the mock executor runs it.

The design rule: the LLM reads, and code decides. See `DESIGN.md`.

## Requirements

- [uv](https://docs.astral.sh/uv/). It installs Python 3.14.
- An OpenAI API key. One key serves the LLM and the embeddings.
- Pinned: `cognee==1.6.11` (see `uv.lock`).

## Setup

```bash
uv sync --frozen
cp .env.example .env   # fill in the values
```

`.env.example` lists every variable, with no values. Set at least `LLM_API_KEY`, `PII_HASH_KEY`, the five `MODEL_*` names and the Cognee storage paths. Use short absolute paths on Windows.

### Cognee improve() stages

`distill_session` calls `improve()` on a cleaned derived session (see `DESIGN.md`, section 4). Only `persist_session_qa` may run. Cognee cannot disable it, because skipping it would lose session data. Disable the other 8 stages in `.env`, as one comma-separated line with no spaces:

```
IMPROVE_AUTO_ENABLED=false
IMPROVE_STAGES_DISABLED=feedback_weights,persist_agent_traces,extract_agent_context,distill_sessions,update_user_preferences,build_truth_subspace,review_conflicts,global_context_index
```

If you leave `IMPROVE_STAGES_DISABLED` empty, `distill_sessions` and `update_user_preferences` run. They write Cognee's own lessons and inferred preferences into permanent memory, without provenance. Guards and retrieval ignore those nodes, but the brief's design rule is broken.

## Run

```bash
uv run python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/
```

The runner clears the Cognee storage, runs Steps 1 to 9 of the brief with an injected clock, and checks `expected_results.yaml`. It exits with 1 if a check fails. It writes:

- `results/results.json`: one pass or fail entry per check, tokens, live LLM calls and an estimated cost.
- `traces/run_trace.jsonl`: the redacted spans of the run.

The cost uses `PRICE_INPUT_USD_PER_MILLION` and `PRICE_OUTPUT_USD_PER_MILLION`. The defaults are assumptions. Set the real prices to get a real estimate.

Run the same checks on the variant fixture:

```bash
uv run python eval_runner.py --data tests/fixtures/variant/ --expected tests/fixtures/variant/expected_results.yaml --out results/variant/ --trace traces/variant_trace.jsonl
```

## Tests and checks

```bash
uv run pytest tests/unit                       # offline, free
uv run pytest tests/integration -m cognee      # real Cognee and the live model, about 4 minutes
uv run pyright && uv run ruff check . && uv run ruff format --check .
```

## Layout

| Folder | Content |
|---|---|
| `src/customer360/domain` | Vocabularies, contract models and pure values. No I/O. |
| `src/customer360/datapoints` | The typed Cognee DataPoints and their edges. |
| `src/customer360/ingestion`, `sessions`, `retrieval`, `guards`, `executor` | The features. |
| `src/customer360/adapters` | The only code that calls Cognee, OpenAI, the clock or the trace file. |
| `src/customer360/evaluation` | The checks that `eval_runner.py` runs. |
| `tests/fixtures/variant` | A second customer with other IDs, dates and wording. |

## Known limits

- The guard model can answer differently for the same request. A false "injection" answer blocks a valid order. This fails closed on purpose.
- Cognee's own internal LLM calls are not counted in `results.json`.
- The product rules for a "lightweight" frame and for unverified attributes are assumptions. They are in `retrieval/product_matching.py`.
