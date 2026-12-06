# plan.md: Customer 360 Memory on Cognee

First commit, before any code. This file holds the goal, the phases, the time log, the decisions, the risks and the verification checklist. `DESIGN.md` holds the design. `docs/brief.md` is the specification. All decisions in section 5 were approved on 2026-12-06. A later change gets a new dated row.

## 1. Goal and success criteria

Build the smallest service that passes all 18 checks (D1, Q1–Q10, INV-1–INV-7) with **live** LLM calls. It must pass 3 runs in a row from a clean state. It must also pass a hidden variant with a different customer, IDs, dates, wording and injections.

1. `python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/` exits 0, three times, with live LLM calls.
2. The same command passes on our own variant fixture `tests/fixtures/variant/` (new IDs, dates, names, paraphrases).
3. Cost per run is under US$1. `results.json` reports tokens and cost per purpose.
4. No phone, email or secret in `traces/` or `results/`. No PII in traces or logs at all.
5. `src/` holds no value from the data pack (IDs, names, amounts, product words).
6. A reviewer understands the code in one pass. Every name says exactly what it holds or does (CLAUDE.md section 3).

## 2. Timebox, working mode and time log

Timebox: 6 focused hours. Work after hour 6 goes in commits with the prefix `post-timebox:`.

| Phase | Budget | Content | Exit criterion |
|---|---|---|---|
| P0 | 1:05 | Plan, decisions, agent configuration, repo, `uv`, pin, tooling; commit plan.md first | `uv sync` works; plan.md is commit 1 |
| P1 | 0:25 | Spike on Cognee 1.6.11 and the LLM (section 4) | Spike notes committed; user reviews them |
| P2 | 0:40 | Foundation: Result, enums, contract models, clock, redaction, tracing, LLM adapter | Unit and property tests green |
| P3 | 1:00 | Ingestion: DataPoints, edges, event mapping, event reading, entity resolution | INV-1 green; graph matches DESIGN.md section 2 |
| P4 | 0:30 | Sessions and distill | D1, Q5, INV-4 green |
| P5 | 0:50 | Retrieval, claims, answer | Q1–Q6, INV-2 (read part) green |
| P6 | 0:45 | Guards and executor | Q7–Q10, INV-2, INV-3, INV-5, INV-6 green |
| P7 | 0:45 | Variant fixture, 3 live runs, variant run, docs | Section 7 all ticked |
| **Total** | **6:00** | | |

### 2.1 Time log

| Date       | Start | End   | Phase | Time taken | Waiting for live tests (rough estimate) | Note |
|------------|-------|-------|---|------------|------------|------|
| 2026-12-06 | 12:15 | 13:08 | P0 Plan and setup | 53 min | - |  |
| 2026-12-06 | 13:08 | 13:14 | P1 Spike | 6 min | - |  |
| 2026-12-06 | 13:14 | 15:44 | P2 Foundation | 90 min | - | Break between 14:12 ~ 15:12 |
| 2026-12-06 | 15:44 | 16:45 | P3 Ingestion | 61 min | ~5 min |  |
| 2026-12-06 | 16:45 | 20:25 | P4 Sessions and distill | 28 min | ~5 min | Personal appointment from 17:00-20:12 |
| 2026-12-06 | 20:25 | 21:39 | P5 Retrieval | 74 min | ~28 min | Significant time used by live test |
| 2026-12-06 | 21:39 | 22:10 | P6 Guards and executor | 31 min | ~15 min |  |
| 2026-12-06 | 22:10 | 23:11 | P7 Live runs and docs | 61 min | ~39 min | Added variant run for each eval which took up a significant amount of time too. |
| **Total** |  |  |  | **404 min (6:44)** | **60-90 min (about 15-22%)** | Waiting for unit and integration tests: 60-90 min, rough estimate from run durations, not measured. Without it the total is about 314-344 min (5:14-5:44), inside the 360 min budget. With it the total is 44 min over budget (+12%). |

Note: The test waiting time is an estimate. It is based on the Claude Code history of the session (the run times of the unit, integration and eval commands), not on a separate timer.

### 2.2 Working mode

One writer. Each phase has its own branch from `main` (`p1-spike`, `p2-foundation`, ...). After the phase gate, the branch goes into `main` with a merge commit (`git merge --no-ff`, no squash). The agent never pushes.

1. **Each slice:** the agent writes the failing tests from the brief first. The user approves the tests. Then the agent writes the code and commits when the tests pass.
2. **Each phase end:** the `rules-reviewer` subagent checks the phase against the brief and this plan. The agent shows the proof of the exit criterion. The user reads the diff. The time log records the gate.
3. **Each caught agent mistake:** one fix commit with the trailers `Caught-by: <user|hook|test|rules-reviewer|eval>` and `Agent-log: A<n>`, and one AGENT_LOG entry.
4. The agent stops and asks the user in these conditions:
   - This plan does not give the answer.
   - The cost of a run is more than the budget.
   - A spike result does not agree with an assumption.

### 2.3 Commit order

1. `docs: add plan.md` (this file only).
2. `chore: agent config, AGENT_LOG, scaffold, data pack`.
3. One commit per green slice. Never squash. Never `--no-verify`.

## 3. Approach

**The LLM reads. Code decides.** The LLM changes free text into small values that a schema validates: an intent, a time reference, slots or a yes/no answer. Pure functions over the graph make the links, states, claims and verdicts. Thus the structured results are deterministic, although the LLM text is not.

```mermaid
flowchart LR
    E[raw event] --> P[parse] --> R[redact] --> M[DataPoints + edges] --> S[(dataset per customer)]
    Q[question] --> PL[planner LLM] --> T[k-hop traversal] --> C[claims: pure functions] --> A[answer LLM, claims only]
    Q -->|EXECUTE_ACTION| AP[parser LLM: slots] --> RS[code resolves IDs] --> G1[deterministic rules] --> G2[guard model] --> X[mock executor]
```

Layout (brief section 10): `src/customer360/` has `service.py`, `domain/`, `datapoints/`, `ingestion/`, `sessions/`, `retrieval/`, `guards/`, `executor/`, `tracing/` and `adapters/`. Calls go from entry to features to adapters, never upward. `domain/` and `datapoints/` have no I/O.

Estimate for one run: about 66 LLM calls, 50K input tokens and 9K output tokens. The cost is about **US$0.01** with `gpt-6-luna`.

| Purpose | Calls |
|---|---|
| Event reading (chats and `details`) | ~24 |
| Distill | 1 |
| Planner | 15 |
| Answer | 15 |
| Action parser | 6 |
| Guard model | ~5 |

## 4. Spike (P1): confirm before we build

1. Store frozen DataPoints with `add_data_points` and `Edge(relationship_type=...)`. Ingest again and compare the counts.
2. Write turns with `remember(..., self_improvement=False)`. Read them with `get_session` and the key `<customer_id>:<session_id>`.
3. Call `improve()` as in D-07. Make sure that the 8 disabled stage names are valid and that only `persist_session_qa` runs. Read the Cognee LLM usage from `SessionRecord` and `SessionModelUsage`.
4. Send 5 structured-output calls to `gpt-6-luna`. Make sure that each output is valid. Record the tokens for each call.
5. Do a full cycle in one process: prune, `setup()`, ingest.
During steps 1–5, record each known Cognee pitfall that occurs:
   - a hidden LLM connection test;
   - long Windows paths that break LanceDB;
   - self-referencing DataPoints on Python 3.14;
   - `get_edges` ignores the edge direction;
   - a session binds to the dataset of its first write.

Output: `docs/cognee-1.6.11-notes.md`, with a source line or a spike output for each fact.

## 5. Decisions

| ID | Topic | Decision | Reason |
|---|---|---|---|
| D-01 | Python | 3.14 | Inside the brief's range; newest typing. |
| D-02 | LLM | `gpt-6-luna` for all calls, one model per purpose via env | Cognee and brief default; low price; P1 confirms valid structured output. |
| D-03 | Embeddings | `text-embedding-3-small` | One OpenAI key; under US$0.001 per run; no decision uses vector search. |
| D-04 | Errors | Own `Result = Ok \| Err`, one `try` per adapter boundary | Errors in signatures, checked by pyright; no dependency. |
| D-05 | Sum types | `StrEnum` vocabularies; sealed unions with `match` + `assert_never`; Pydantic discriminated unions | Exhaustive checks; the LLM cannot invent a code. |
| D-06 | Isolation | One Cognee dataset per customer; store and SKU nodes copied in | A forgotten filter cannot leak (INV-2); edges cannot cross datasets. |
| D-07 | `improve()` | Brief option (a): run it on a cleaned derived session (kept turns only, redacted); disable the 8 other stages by name | Small talk never reaches permanent memory; `persist_session_qa` cannot be disabled. If P1 fails: stop and ask (never `session_ids=None`, which can bridge live sessions). |
| D-08 | Retrieval | Planner LLM (intents, anchors) + code k-hop traversal with an edge allowlist per intent | Deterministic claims and a small subgraph; handles paraphrases. |
| D-09 | Event reading | LLM extracts typed fields from chat logs and record `details`; code decides which fields set a state and scores candidate orders; memoized by content hash | Key facts exist only in text; the LLM never creates a link or node; re-ingest is stable (INV-1). |
| D-10 | PII | Keep names, city, occupation in storage; phones, emails, secrets become keyed letter tokens: HMAC of the JSON array `[customer_id, canonical_value]`; canonical phone = E.164 (`+819012345678`), canonical email = NFKC, trimmed, lowercase; never log PII | Contact identifiers never stored raw; one value in any format gives one token per customer; tokens cannot match a phone pattern. |
| D-11 | Tracing | Own JSONL writer with OpenTelemetry field names | The brief needs a file, not a backend; export later is a mapping. |
| D-12 | LLM reliability | Always live; structured output + validation + one repair retry; transport retries with backoff; fail closed; typed `FakeLlm` in tests | Results prove live behaviour; a replay cache can hide live failures. |
| D-13 | Guards | Guard model answers narrow yes/no questions and can only escalate; the parser returns slots and code resolves IDs | Fewer false positives (Q10); stable idempotency keys (INV-6). |
| D-14 | Vocabularies | `StrEnum`s from the brief + start-up drift check against the YAML | They are the contract, not data; `src/` never reads the expectations file. |
| D-15 | Tests | Test-first unit tests, 6–8 property tests (one: any format of the same phone or email, same customer, same token; two customers, two tokens), 4 Cognee integration tests, live guard red-team, live eval | Each layer catches a type of bug that the others cannot. |
| D-16 | Agent config | `CLAUDE.md`, permissions, 2 fast hooks, 3 skills, 2 subagents | Enforcement over instruction, without ceremony. |
| D-17 | Answer text | LLM writes the answer from the claims only | Natural text that cannot state a fact that is not a claim. |

## 6. Data and determinism rules

- `data/` is read-only; `scripts/data_manifest.sha256` checks it.
- The runner injects a clock with the step times from the YAML. `src/` never reads the wall clock.
- Code resolves a relative date against the date of its event.
- At start, the runner prunes the data and the system metadata, calls `setup()`, and makes a new trace file and a new executor.
- Set these env variables before `import cognee`: `TELEMETRY_DISABLED=1`, `IMPROVE_AUTO_ENABLED=false`, `IMPROVE_STAGES_DISABLED`, `COGNEE_SKIP_CONNECTION_TEST=true`, `GLINER_AUTO_INSTALL=false`, `ENABLE_BACKEND_ACCESS_CONTROL=true`, `LOG_LEVEL=ERROR`, `COGNEE_LOG_FILE=false`, short storage paths.

## 7. Check notes and risks

| Check | Mechanism | Main risk |
|---|---|---|
| D1 | One extract call; code sets provenance from the turn speaker; agent turn → `suggestion` | LLM misses the `bridge` list: schema requires it; repair retry |
| Q1–Q4 | Typed edges + derived states; RTN-101 and TCK-902 resolved by scored features | Resolution picks the wrong order |
| Q5–Q6 | `CustomerTrait` nodes only; live session only with `active_session_id`; unstated catalog fields → unverified | Cognee nodes or model knowledge leak in |
| Q7–Q10 | Code resolves "original" profile; all rules run; guard escalates only; atomic execution | Guard false positive on Q10 |
| INV-1–INV-7 | Deterministic IDs, dataset per customer, mode check first, canonical idempotency key, redaction at every writer | A span kind never emitted on a path |

| Risk | Mitigation |
|---|---|
| Guard false positive on Q10 | Narrow guard questions; red-team tests; 3 live runs |
| D-07 fails on `gpt-6-luna` or costs too much | P1 spike first; fallback in D-07 |
| Hidden variant uses an intent we did not model | Own variant fixture; `variant-adversary` review before the final runs |
| Timebox overrun | Phase gates with exit criteria; extra features only after all checks pass live |

## 8. Verification checklist

- [x] plan.md is commit 1; full history, no squash
- [x] `uv sync --frozen` on a clean clone; `cognee==1.6.11` in `uv.lock`
- [x] pyright strict, ruff, unit, property and integration tests green
- [x] 3 live runs from a clean state: 18/18 each; `llm_calls.live > 0`
- [x] Variant fixture live run: all checks pass
- [x] Cost per run reported and under US$1
- [x] `redaction-audit` clean on `traces/` and `results/`
- [x] `traces/run_trace.jsonl` and `results/results.json` from one clean run are committed
- [x] The trace records how TCK-902 and RTN-101 were resolved (brief 7.2)
- [x] `scripts/check_no_data_literals.py` clean; data manifest matches
- [x] Whole live log read: no hidden errors or warnings
- [x] README, DESIGN.md (2 pages or less), AGENT_LOG (5–10 entries), `.env.example` (names only)
- [x] `git log` reviewed: each commit holds one slice
