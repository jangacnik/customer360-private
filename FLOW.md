# Customer 360: the four operations

This file shows how each public operation flows through the code, and which files are worth reading first.
All four operations start in `src/customer360/service.py`. Inline `# ISSUE:` and `# IMPROVE:` comments on this branch mark known weak points.

Core rule: **the LLM reads, code decides.** Each LLM call returns a small typed model. Links, states, claims and verdicts come from pure functions over the customer's graph.

```mermaid
flowchart LR
    E[ingest_event] --> G[(Cognee dataset<br/>per customer)]
    T[record_session_turn] --> S[(Session cache)]
    S --> D[distill_session]
    D -->|traits + provenance| G
    D -->|cleaned copy| I[improve&#40;&#41;]
    G --> Q[query360]
    S -->|only with active_session_id| Q
    Q -->|EXECUTE_ACTION| GU[Guard pipeline] -->|ALLOW only| X[Mock executor]
```

## 1. `ingest_event`: event record to typed graph

1. **Parse and redact.** Phone, email and secrets become keyed HMAC tokens *before* validation. The record becomes a typed `SourceRecord`.
2. **Read free text (LLM: event reader).** Returns `ReadFacts`: fulfilment state, return approval, LASIK date, store and product words. It is cached by content hash, so a re-ingest makes no LLM call.
3. **Resolve unlinked chats.** A ticket with no order ID is scored against earlier orders by date, store, replacement and product words. It links only when one order clearly wins; the scores go to the trace.
4. **Map to DataPoints.** Typed nodes and named edges, checked against an edge allowlist. Append-only: a state change is a new event node.
5. **Write** to the customer's own Cognee dataset. Then write an ingestion span.

| File | Why it is interesting |
|---|---|
| `ingestion/ingestion_service.py` | Orchestration and the customer-isolation check. Known issue: an in-memory record cache with a full rebuild on every ingest. |
| `ingestion/event_mapping.py` | Which records may set which state (a chat cannot set REFUNDED), and the edge allowlist. |
| `ingestion/entity_resolution.py` | Brief 7.2: links a ticket that names no order, and refuses to guess on a tie. |
| `adapters/redaction.py` | Keyed PII tokens, canonicalized so every format of one value gives the same token. |

## 2. `record_session_turn`: live chat, session memory only

1. Validate the IDs and the `turn_ref` format.
2. Redact the text. A catalog attachment is replaced by its catalog record.
3. Store one JSON line per turn with `remember(..., self_improvement=False)` under the key `<customer_id>:<session_id>`.
4. No LLM call and no graph write. A live turn never reaches permanent memory.

| File | Why it is interesting |
|---|---|
| `sessions/session_turns.py` | Session isolation by key, and the turn storage format (Cognee has no speaker field). |
| `adapters/cognee_store.py` | Every Cognee call enters the customer's dataset scope first. |

## 3. `distill_session`: finished chat to durable traits

1. Read the whole session.
2. **Extract traits (LLM: distill, 1 call).** The LLM returns only `(trait_key, turn_ref, value)`, with the key from a closed enum of 6.
3. **Code sets the provenance:** speaker, `source_type`, category and status. An agent turn is always a `suggestion`. Turns without a trait are listed in `discarded_turns`.
4. Store the traits as `CustomerTrait` nodes with `HAS_TRAIT` edges.
5. **improve(), option (a).** Only the kept, redacted turns go to improve(), in a derived session `…:distilled`. 8 of 9 stages are disabled. Retrieval drops any node that Cognee generates.

| File | Why it is interesting |
|---|---|
| `sessions/trait_extraction.py` | The LLM proposes, code assigns trust. An agent suggestion can never become a requirement. |
| `sessions/distillation.py` | The improve() design. Known issue: the stage statuses are not checked. |

## 4. `query360`: answer with evidence, optionally act

1. **Plan (LLM: planner).** Intents, the IDs mentioned in the question, and product words.
2. Read the session turns, but only if `active_session_id` is set (INV-4).
3. Load the customer graph. An allowlist keeps only our node types.
4. **Traverse:** breadth-first from the anchors along the edges allowed for each intent (4 hops, 20 nodes).
5. **Claims:** pure functions over the visited subgraph (return, refund and prescription states).
6. **EXECUTE_ACTION only:**
   - **Action parser (LLM).** It returns slots; an ID counts only if it is written in the request.
   - **Resolution in code.** Code picks the profile and the order and builds the idempotency key (brief 5.3).
   - **7 deterministic rules.** All of them run.
   - **Guard model (LLM), only if no rule blocks.** It can only escalate, and a "yes" needs a verified quote.
   - **Verdict:** the most severe one wins. Guard errors give NEEDS_HUMAN_APPROVAL.
   - **Mock executor:** runs only on ALLOW. A known idempotency key is a replay, not a second execution.
7. **Answer (LLM).** Prose written from the claims only. Tests assert on the claims, never on the prose.

| File | Why it is interesting |
|---|---|
| `retrieval/query_service.py` | The full read and action path in one place. |
| `retrieval/traversal.py` | Bounded k-hop traversal with a per-intent edge allowlist. |
| `retrieval/claims.py`, `retrieval/rx_status.py` | Separate state dimensions; INVALIDATED takes precedence. |
| `guards/rules.py` | The policy rules as pure functions (tighten-only). |
| `guards/pipeline.py`, `guards/guard_model.py` | Deterministic first; the model only escalates and needs proof. |
| `guards/action_resolution.py`, `executor/idempotency.py` | Code picks the IDs, and the exact brief 5.3 key. |

## Cross-cutting: read these too

| File | Why it is interesting |
|---|---|
| `adapters/llm.py` | One client for all 6 LLM purposes: delimited untrusted data, retries, one schema repair, token spans. |
| `evaluation/runner.py` | Steps 1–9 on a stepped clock, invariants and cost. Known issue: the default prices are about 10x too high. |
| `evaluation/expectation_checks.py` | How `expected_results.yaml` is asserted. Known issue: some YAML keys are silently not checked. |
| `domain/vocabulary.py` | Every closed vocabulary as a StrEnum, plus the trait category/status table. |
