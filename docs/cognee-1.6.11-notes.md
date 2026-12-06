# Cognee 1.6.11 notes (P1 spike)

Each fact has a source line in the installed package (`.venv/Lib/site-packages/cognee/`) or a spike output. Spike run: 2026-12-06, Python 3.14.0, cognee 1.6.11, synthetic data, `ENABLE_BACKEND_ACCESS_CONTROL=true`.

## 1. Typed DataPoints and re-ingest (INV-1)

- `metadata = {"identity_fields": ["business_id"]}` gives a deterministic node ID. Source: `infrastructure/engine/models/DataPoint.py:52`. Spike: the same `business_id` gives the same ID twice.
- An edge is a field of type `tuple[Edge, Target]` or `list[tuple[Edge, Target]]`. `Edge(relationship_type="PLACED")` sets the relationship name. Source: `infrastructure/engine/models/Edge.py:13`.
- Spike: 1 customer, 2 orders, 1 store: 4 nodes and 5 edges. A second `add_data_points` with the same objects gives 4 nodes and 5 edges again. **Re-ingest does not duplicate.**
- A self-referencing DataPoint (`replaced_by: SpikeOrder`) works with `from __future__ import annotations` on Python 3.14.
- `DataPoint.created_at` and `updated_at` default to the wall clock (`DataPoint.py`, `default_factory`). Node counts do not change, but the values do. Do not read these fields. Use our `observed_at` and `recorded_at`.

## 2. Dataset scope and isolation (INV-2)

- `create_authorized_dataset(name, user)` creates a dataset. `async with set_database_global_context_variables(dataset.id, user.id):` scopes graph and vector reads and writes to it. Source: `context_global_variables.py:474`.
- Spike: after writes to dataset A, dataset B shows 0 nodes and 0 edges. **Graph isolation by dataset works.**
- `add_data_points` outside a dataset scope writes to a process-wide graph that `prune_system` does not clear. Source: comment in `tests/integration/tasks/test_add_data_points.py`. Always write inside a dataset scope.

## 3. Graph reads

- `get_graph_data()` returns `(nodes, edges)`. An edge is `(source_id, target_id, relationship_name, properties)`. Direction is correct there.
- Spike: `get_neighbors(A-ORD-1)` returns the store, the replacement order **and the customer**. **`get_neighbors` ignores direction.** Take direction from `get_graph_data()`.

## 4. Sessions (INV-4)

- `remember(text, dataset_name=..., session_id=..., self_improvement=False)` writes only to the session cache. Spike: the graph stays at 4 nodes and 5 edges.
- `get_session(session_id=...)` returns entries with `question=""` and `answer=<our text>`. Spike: both JSON-line turns come back complete and in order. Source: `api/v1/session/session.py:65`.
- Spike: the same session key, read inside the scope of dataset B, **returns both entries**. **Session reads do not check the dataset.** Our adapter must use the key `<customer_id>:<session_id>` and read only the caller's own key.

## 5. improve() with 8 disabled stages (plan D-07)

- `improve(dataset=..., session_ids=[derived_key])` with `IMPROVE_STAGES_DISABLED` = the 8 names: status `completed`. `persist_session_qa` is `completed` (1 session). The other 8 stages are `skipped: disabled_by_config`. **All 8 names are valid.**
- `persist_session_qa` runs default extraction on the derived session. Spike: the graph grows from 4/5 to 12 nodes and 17 edges, with generic edge types `belongs_to_set`, `contains`, `is_a`, `is_part_of`, `made_from`, `prefers`. **Retrieval and guards must use an allowlist of our types and edge names.**
- Cognee internal usage is in table `session_model_usage`, one row per session and model. Spike: `gpt-6-luna` 1,769 tokens in, 245 out, US$0.0003; `text-embedding-3-small` 332 tokens, US$0.000007. We can report Cognee internal calls as a separate row.

## 6. LLM structured output (plan D-02)

- OpenAI `responses.parse(model="gpt-6-luna", text_format=<Pydantic model>)`.
- Spike: 5 of 5 outputs valid. 118 input tokens, 53–130 output tokens, 1.4–2.7 s per call. The values were the same in 4 of 5 calls. One call gave `"light titanium"`, not `"titanium"`. **Free-text values vary. Use enums wherever the brief has a vocabulary.**

## 7. Reset (runner start)

- `prune_data()`, `prune_system(metadata=True)`, `setup()`, then ingest, in one process: 4 nodes and 5 edges again. **The reset cycle works.** Create datasets again after a reset, because the IDs change.
- The first reset took 37 s. Later resets took about 10 s. Plan the runner time for this.

## 8. Environment

- Cognee loads `.env` from the working directory with `override=True` at `import cognee`. Source: `__init__.py:24-30`, `shared/env_file.py`. Run from the repository root.
- The run log showed no warnings, no errors, no connection test and no GLiNER or torch install (`COGNEE_SKIP_CONNECTION_TEST=true`, `GLINER_AUTO_INSTALL=false`, `LOG_LEVEL=ERROR`).
- A short storage root (`C:/c360/...`) worked with LanceDB on Windows.

## 9. Effect on the plan

No assumption failed. Two rules get stronger:

1. Session reads: the adapter is the only reader, and it builds the key from the caller's `customer_id` (section 4).
2. Graph reads: an allowlist of our node types and edge names, because `persist_session_qa` adds generic nodes (section 5).
