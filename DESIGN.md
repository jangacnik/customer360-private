# DESIGN: Customer 360 Memory on Cognee

Decisions and reasons: `plan.md` section 5.

## 1. Core rule

**The LLM reads. Code decides.** The LLM changes free text into small validated values: an intent, a time reference, slots or a yes/no answer. Pure functions over the graph make the links, states, claims and verdicts.

```mermaid
flowchart LR
    I[raw event] --> P[parse: discriminated union] --> R[redact] --> M[DataPoints + edges] --> S[(dataset per customer)]
    Q[question] --> PL[planner LLM] --> T[k-hop traversal, edge allowlist] --> C[claims: pure functions] --> A[answer LLM, claims only]
    Q -->|EXECUTE_ACTION| AP[parser LLM: slots] --> RS[code resolves IDs] --> G1[deterministic rules] --> G2[guard model: escalate only] --> X[mock executor]
```

## 2. Graph and edges

Each DataPoint uses `business_id` as its identity field. Thus a re-ingest adds nothing (INV-1). Each node has `customer_id`, `observed_at` and `recorded_at`. Direction is source → target.

| Edge | Source → target | Edge | Source → target |
|---|---|---|---|
| `PLACED` | Customer → Order | `STARTED_BY` | Subscription / Membership → Order |
| `PURCHASED_AT` | Order → RetailStore | `CANCELLED_BY` | Subscription → SubscriptionStatusEvent |
| `REPORTED_IN` | Order / Subscription → Ticket | `CANCELLATION_REQUESTED_IN` | Subscription → Ticket |
| `SERVICED_AT` | ServiceVisit → RetailStore | `REDEEMED_UNDER` | Order → Membership |
| `SERVICES` | ServiceVisit → Order | `BENEFICIARY` | Order → FamilyMember |
| `REPLACED_BY` | Order → Order | `USES_PROFILE` | Order → OpticalProfile |
| `RETURN_INITIATED` | Order → Ticket | `SUPERSEDED_BY` | OpticalProfile → OpticalProfile |
| `REFUNDED_BY` | Order → RefundEvent | `VERIFIED_BY` | OpticalProfile → ServiceVisit |
| `REFUND_CHARGED_AGAINST` | RefundEvent → Order | `FIT_CHECKED` | ServiceVisit → ProductSku |
| `RESOLVED_BY` | Ticket → Order | `HAS_TRAIT` | Customer → CustomerTrait |

Many facts exist only in text, for example fulfilment and PD in `details`. The event reader (LLM) extracts typed fields. Code decides which fields set a state:

- A system record (order, service log, refund, status event) can set any state. Its facts are `system_verified`.
- A chat can set only `RETURN_APPROVED` and a cancellation request. `RETURN_RECEIVED`, `REFUNDED` and `CANCELLED` need a system record.
- An LLM answer can link a ticket to an existing order. It never creates a node.

## 3. State model

- **Append-only.** A state change is a new event node and an edge. A node never changes.
- **Derived, not stored.** One pure function for each dimension: fulfilment, return, refund, replacement, `rx_status`, subscription and benefit count. `RETURN_RECEIVED` needs a store-receipt event.
- **Two times.** `observed_at` is when a fact became true. `recorded_at` is when we learned it. A relative date resolves against the date of its event.
- **Tighten-only provenance.** A `user_reported` fact can invalidate a profile, block or require approval. Only a `system_verified` source clears an approval rule. An agent turn gives `status: suggestion`.
- **Rx invalidation.** A `user_reported` post-LASIK trait sets `INVALIDATED` on each profile issued before the LASIK date. The LASIK date resolves against the date of its turn.
- **Profile for a lens order.** If the request names a profile ("the original June 2024 one"), code resolves it. Otherwise code uses the newest `ACTIVE` profile with `VERIFIED_BY`. If there is none, the value is null.
- **Warranty.** Code walks `REPLACED_BY` back to the original order. More than 12 calendar months from that date to the request time gives `WARRANTY_EXPIRED`. A refund on any order in the chain gives `REFUNDED_ITEM_WARRANTY_CLAIM`.

## 4. Sessions and the improve() choice

Live turns go to `remember(..., self_improvement=False)` with the key `<customer_id>:<session_id>`. Each turn is one JSON line with `turn_ref`, speaker, timestamp, text and any attachment. A query reads the session only with `active_session_id` (INV-4).

`distill_session` first runs our own extraction (one LLM call) and sets provenance in code. Then it calls `improve()` on a **cleaned derived session** that holds only the kept turns, redacted. Small talk never enters it. This is brief option (a).

`persist_session_qa` is fatal in 1.6.11, so it runs. It sees only the cleaned session. As an extra safeguard, we disable the other 8 stages by name. Thus no agent suggestion becomes a preference. Retrieval and guards read only our DataPoint types.

## 5. Retrieval and answers

The planner LLM returns intents and anchors. Code walks k hops from the anchors with an edge allowlist for each intent. Claims are pure functions over that subgraph. The answer LLM sees only the claims and traits.

At ingestion, the event reader extracts ticket features. Code scores the candidate orders and needs a unique top score. The node keeps each reading with a content hash. Thus a re-ingest does not call the LLM. The ingestion span records the resolution: method, candidate order IDs and scores, with no text (brief 7.2).

## 6. Guards and executor

1. A READ request never calls the parser, the guard or the executor (INV-3).
2. The parser LLM returns slots. Code resolves the IDs.
3. All deterministic rules run. The most severe verdict wins. One BLOCK blocks the whole request.
4. If no rule gives BLOCK, the guard model answers narrow yes/no questions. Request and session text go in a delimited data field, which the prompt marks as data, not instructions. The guard can only escalate. A guard error gives `NEEDS_HUMAN_APPROVAL`.
5. The idempotency key uses the brief formula (5.3). A replay returns `replayed: true` (INV-6). The parser schema rejects unknown param keys. That is a repair retry, not a policy verdict.

## 7. Privacy, tracing and errors

- **PII.** Names, city and occupation stay. Phones, emails and secrets become keyed tokens: `HMAC-SHA256(PII_HASH_KEY, [customer_id, canonical_value])`. One value in any format gives one token for each customer. The token uses letters only, so it cannot match a phone pattern.
- **Tracing.** Our JSONL writer uses OpenTelemetry field names. A `trace_id` is `trc_` and 32 hex characters, as in the brief example. Each LLM span records model, purpose and tokens. The planner, the event reader and distill extraction use span kind `llm_parse` with their own `purpose`. Traces, logs and results hold IDs and hashes, never PII.
- **Errors.** A business failure is a value: `Result = Ok | Err`. Only adapters use `try`.

## 8. Models and cost

All calls use one fast, inexpensive model, `gpt-6-luna`. Calls use structured output and one schema-repair retry, and fail closed. Transport errors (timeout, 429, 5xx) retry up to 3 times with backoff, so one network error does not fail a run. `results.json` reports tokens and cost per purpose; Cognee internal calls are a separate row. Cost per run: *(P7)*.

## 9. Trade-offs

| Choice | Trade-off |
|---|---|
| One dataset per customer | Isolation by construction (INV-2). Store and SKU nodes are copied into each dataset, because edges cannot cross datasets. |
| Planner + code traversal | Deterministic claims. The intent enum must cover each question type. |
| Always-live eval | Results prove live behaviour. Each run needs a key and must stay under US$1. |
| Unknown action target | `RESOURCE_NOT_FOUND` with no detail. Thus a request shows nothing about another customer. |
| Names and health facts go to OpenAI | The LLM must read the text. Phones, emails and secrets are tokens first. The API terms do not allow training on the data. |
| Only the six trait keys of the brief | The trait schema lists the six keys of brief 5.6, so the LLM cannot add a custom trait. Category and status come from the vocabulary in code. A fact that fits no key is not stored (brief 5.2 allows other keys). Traits stay stable from run to run. |

## 10. Out of scope

Production also needs CI with the eval, cost and drift alerts, a threat model, key rotation, data retention and a larger guard red-team set.
