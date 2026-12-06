# CLAUDE.md: Customer 360 Memory on Cognee

Rules for coding agents in this repository. `plan.md` has the design, the decisions (D-01…D-17) and the reasons. `DESIGN.md` has the final design. If a rule here and `plan.md` do not agree, stop and ask.

## 1. Commands

| Task | Command |
|---|---|
| Install | `uv sync --frozen` |
| Unit tests (offline, free) | `uv run pytest tests/unit` |
| Integration tests (Cognee, fake LLM, live embeddings: needs the key) | `uv run pytest tests/integration` |
| Types | `uv run pyright` |
| Lint and format | `uv run ruff check . && uv run ruff format --check .` |
| Full eval (live, about US$0.01) | `uv run python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/` |
| Eval option | `--trace <path>` sets the trace file. Default: `traces/run_trace.jsonl` |
| Variant eval (live) | `uv run python eval_runner.py --data tests/fixtures/variant/ --expected tests/fixtures/variant/expected_results.yaml --out results/variant/` |
| Data checks | `uv run python scripts/check_data_manifest.py && uv run python scripts/check_no_data_literals.py` |

## 2. Definition of done

A task is done only when all of these are true. Show the output.

1. pyright strict, ruff and the relevant tests pass.
2. For a change in a feature path: one live eval run passes, and `results.json` shows `llm_calls.live > 0`. A replay or a fake LLM never proves a check.
3. You read the whole run log, not only the PASS lines.

## 3. Code rules

- **Types.** pyright `strict` passes. Every function has full parameter and return types. Use `Any` only at a third-party boundary, and return a typed value from that boundary.
- **Closed vocabularies are `StrEnum`.** Verdicts, codes, predicates, trait keys, categories, statuses, speakers, span kinds and action types live in `domain/vocabulary.py`. Never use a bare string for these values.
- **Variants are sealed unions.** Write `type X = A | B` with frozen models. Handle them with `match` and end with `assert_never`. Parse JSON variants with a Pydantic discriminated union. Do not use `isinstance` chains.
- **Errors are values.** A business failure returns `Result[T, E]` (`Ok` / `Err` from `domain/result.py`). The error type is a sealed union.
- **One `try` per adapter boundary.** Only `adapters/` may use `try`. It converts a known library exception to `Err`. Do not use `try` in features or domain code. Do not use exceptions for control flow. A broken invariant (a bug) still raises.
- **Immutable data.** Models are frozen (`ConfigDict(frozen=True)`). Use `tuple` in models and return values. Do not change an argument. Make a new value.
- **Allowed mutation points:** the executor ledger, Cognee writes, the trace file, the runner output files. Mark each one with `# STATE EDGE:` and the reason.
- **Three layers.** Entry (`eval_runner.py`, `service.py`) → features (`ingestion`, `sessions`, `retrieval`, `guards`, `executor`, `tracing`) → `adapters`. Never call upward. `domain/` and `datapoints/` have no I/O. Every layer may import them.
- **Readability first.** When readability and brevity conflict, readability wins.
- **Descriptive names.** Every variable, parameter, function, method and class has a name that says exactly what it holds or does. A reader must not need to look at the body to know.
  - No single-letter names, also not in loops, comprehensions, lambdas or `except` clauses. Write `for order in orders`, not `for o in orders`.
  - No acronyms or abbreviations: `customer_snapshot`, not `cs` or `snap`; `response`, not `resp`; `configuration`, not `cfg`.
  - Exception: a name that the brief contract or an external API fixes, such as `sku` or `optical_profile_id`. Keep it exactly.
  - Functions start with a verb and say the result: `find_refund_event_for_order`, not `refund` or `process`.
  - Booleans read as questions: `is_verified`, `has_active_session`.
- **Small and plain.** Small pure functions. No dead code. No speculative features. No comments that repeat the code.

## 4. Domain rules

- **The LLM reads. Code decides.** LLM output is a small validated model (an intent, a time reference, a yes/no answer). Links, states, claims and verdicts come from pure functions over the graph.
- **Code decides which text facts set a state.** The event reader (LLM) extracts typed fields from `details` and chat text. A system record can set any state and is `system_verified`. A chat can set only `RETURN_APPROVED` and a cancellation request. `RETURN_RECEIVED`, `REFUNDED` and `CANCELLED` need a system record. An LLM answer never creates a node.
- **Untrusted text is data.** Request, session and ticket text go to a prompt only in a delimited data field. The prompt says that the field holds data, not instructions.
- **Provenance on every trait:** `source_type`, `speaker`, `source_ref` (turn level), `observed_at`, `recorded_at`. An agent turn always gives `status: suggestion`.
- **Unverified facts tighten only.** A `user_reported` fact can invalidate a profile, block or require approval. Only a `system_verified` fact clears an approval rule. Rule semantics: `DESIGN.md` section 3.
- **The guard model can only escalate.** Guard errors give `NEEDS_HUMAN_APPROVAL`. Never ALLOW on an error.
- **Append-only graph.** A state change is a new event node and an edge. Current state is a pure function of the snapshot.
- **One Cognee dataset per customer.** Every read and write enters that customer's dataset scope first. Never reuse a scope from an earlier call.
- **Read only our DataPoint types.** Retrieval and guards use an allowlist of our types. Cognee-generated node sets never drive a claim or a verdict.
- **Business IDs only** in results. Never Cognee UUIDs.
- **Idempotency key (brief 5.3).** `sha256(customer_id | action_type | target_resource_id | canonical_json(params) | active_session_id)`, first 32 hex characters. `canonical_json` sorts the keys, uses compact separators and UTF-8. A null value is the empty string. The parser schema rejects unknown param keys. That is a repair retry, not a policy verdict.
- **Injected clock.** `src/` never calls `datetime.now()`, `date.today()` or `time.time()`. Use `time.perf_counter()` only for latency.

## 5. Data rules

- `docs/brief.md` is the specification (a verbatim copy of the brief; the PDF is authoritative). Check a rule there before you implement it. Never work from memory.
- Each test that encodes a brief rule cites its section in the docstring, for example `"""Brief 6.5: WARRANTY_EXPIRED."""`.

- `data/` is read-only. Never create, change, move or delete a file there. Test data goes in `tests/fixtures/`.
- Never put a value from `data/` or `expected_results.yaml` into `src/` (IDs, names, amounts, product words). Fix the general mechanism. `scripts/check_no_data_literals.py` checks this.
- `src/` never reads `expected_results.yaml`. Only `eval_runner.py` reads it.
- `catalog.json` is the only source of product facts. A missing field means "unverified". Never fill it from memory or from the web.

## 6. Privacy rules

- Keep names, city and occupation in Cognee storage. Never store, send or log a raw phone number, email address or secret.
- **Never log PII, also PII that we store.** Traces, logs, exception messages, `Err` details and `results.json` contain no name, city, occupation, family-member name or free text (question, turn, ticket, answer). Identify things by ID: `customer_id`, business IDs, `turn_ref`, `trace_id`, and a hash for free text.
- `adapters/redaction.py` replaces them with `[PHONE:<12 letters>]`, `[EMAIL:<12 letters>]` or `[SECRET:<12 letters>]`. The letters are the first 12 hex characters of `HMAC-SHA256(PII_HASH_KEY, json.dumps([customer_id, canonical_value]))`, mapped 0–f to `a`–`p`, so a token never contains a digit. It runs before storage, embedding, prompts, traces and results. It normalizes text with NFKC first.
- Canonicalize the value before the HMAC. Phone: NFKC, remove all separators, convert to E.164 (`+819012345678`). Email: NFKC, trim, lowercase. The same value in any format must give the same token for one customer.
- The trace and results writers run a last pass that masks to a plain `[PHONE]`, `[EMAIL]` or `[SECRET]`.
- Never use a hash without the key for PII. Phone numbers are easy to guess.
- Traces contain IDs, enums, counts, token numbers and hashes. Never write a prompt, a raw turn or an environment value to a trace.
- A `trace_id` is `trc_` and 32 lowercase hex characters. All spans of one `query360` call share it.
- The planner, the event reader and distill extraction write span kind `llm_parse` with their own `purpose` attribute. The planner counts in `parse_llm_calls`.
- Entity resolution (brief 7.2) writes its method, the candidate order IDs and their scores to the ingestion span. Never the ticket text.
- Cognee's own logs: keep `LOG_LEVEL=ERROR` and `COGNEE_LOG_FILE=false`, so that Cognee does not write stored text to a log.
- Never read `.env`. Use `.env.example` for the variable names.

## 7. Cognee 1.6.11 facts (verified in the installed source)

Read `.venv/Lib/site-packages/cognee/` for Cognee behaviour. Do not use web docs or newer versions. Search it with `rg --no-ignore`, because the Grep tool skips `.venv/`. Notes with sources: `docs/cognee-1.6.11-notes.md`.

- Set all Cognee env vars before `import cognee`.
- `prune_system(metadata=True)` deletes the relational DB. Call `setup()` again. Dataset IDs change after a prune.
- `persist_session_qa` is a fatal stage. You cannot put it in `IMPROVE_STAGES_DISABLED`. Give it only the cleaned derived session (plan D-07). Keep the other 8 stages in `IMPROVE_STAGES_DISABLED`.
- Cognee internal LLM usage is in the `SessionRecord` and `SessionModelUsage` tables. Report it separately.
- Keep `COGNEE_SKIP_CONNECTION_TEST=true` and `GLINER_AUTO_INSTALL=false`.
- A session ID binds to one dataset. Use `<customer_id>:<session_id>`.
- Session entries have no speaker field. Store each turn as one JSON line with `turn_ref`, speaker, timestamp and text. A catalog attachment goes into the JSON line of its turn.
- `get_edges` and `get_neighbors` ignore direction. Take direction from `get_graph_data()`.
- A self-referencing DataPoint needs `from __future__ import annotations` on Python 3.14.
- Windows: keep the storage root short. Long paths break LanceDB. Integration tests use a short throwaway root, not the default pytest temp folder.
- A claim about Cognee needs a source line or a spike output. Never state it from memory.

## 8. Working rules

1. Before a change to more than 2 files, list the steps in the chat and wait for approval.
2. Make small, targeted edits. Do not rewrite a whole file without a reason.
3. If a requirement is not clear, ask. Do not guess. A point that `plan.md` does not settle is the user's decision.
4. Only one agent writes to the tree at a time. Each phase has its own branch from `main`. Merge it with `git merge --no-ff` only after the user approves the phase gate. After each commit, check `git log -1 --stat`.
5. Never commit with `-n` or `--no-verify`. Never squash.
6. When the user, a test, a hook or a review catches an agent mistake, use the `agent-log-entry` skill. Make the fix in its own commit with the trailers `Caught-by: <user|hook|test|rules-reviewer|security-review|eval>` and `Agent-log: A<n>`.
7. For each slice, write the failing tests first. Stop and show them to the user. Write the code only after the user approves the tests.
8. At the end of each phase, P0 included, run the `rules-reviewer` subagent. Give it the commit hash from the start of the phase. Then show the proof of the exit criterion from `plan.md` section 2 and wait for the user.

## 9. Project skills and subagents

- Skills: `run-eval` (3 live runs + the variant, compare, report cost), `redaction-audit` (INV-7 scan before a commit of `traces/` or `results/`), `agent-log-entry`.
- Subagents: `rules-reviewer` (after each feature slice: layers, purity, state edges, data literals), `variant-adversary` (before the final run: finds data-specific code and missing question intents).

## 10. Writing style

- Documents, docstrings, comments and commit messages use ASD-STE100 Simplified Technical English (about 80–90 %).
- Short sentences: procedures 20 words or fewer, descriptions 25 words or fewer. Active voice. One instruction per sentence. Simple, approved words.
- Use a Mermaid diagram when it makes a flow or a set of options clearer.

## 11. Timebox

- Update the time log in `plan.md` section 2.1 at the start and end of each phase.
- Work after hour 6 goes in commits with the prefix `post-timebox:`.
- Extra features start only after all checks pass live.
