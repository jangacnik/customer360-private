# Brief: Owndays Senior Engineer Take-Home — Customer 360 Memory on Cognee

> Verbatim copy of the assignment PDF for the coding agent. Section numbers and wording are unchanged; tables are rebuilt as Markdown. The PDF is authoritative: if this copy and the PDF disagree, the PDF wins. Cite rules as "brief <section>", for example "brief 6.5".

**At a glance**

- **Timebox** 6 hours of focused work (honor system).
- **Stack** Python 3.11–3.14 with cognee==1.6.11 pinned in your lock file. Python only; do not upgrade it.

## 1. Context

At Owndays, a customer might buy frames in our app, message support on LINE, and visit stores in Shibuya, Ikebukuro or Ginza over several years. Their spouse or children often shop under the same family membership.

Plain vector search over chat logs breaks down quickly on this history. It loses track of replacement chains, treats refunded orders or pre-LASIK prescriptions as active, confuses agent suggestions with confirmed customer requirements, and mixes small talk into long-term memory.

You will build a focused MVP of a Customer 360 memory service on Cognee (https://github.com/topoteretes/cognee). It must:

- model structured state changes as typed graph data, not free text;
- keep live session memory separate from permanent customer traits, with provenance on every trait;
- answer questions from a small, relevant subgraph and return the structured claims behind each answer;
- route commercial actions through deterministic guardrails and a guard model before an in-memory mock executor, and reject multi-action requests atomically;
- emit correlated, redacted trace logs, and prove all of it with one automated runner.

## 2. How we run your code

- We run `python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/` three times, each from a clean state. All three runs must pass.
- We then point `--data` and `--expected` at a hidden variant: a different customer, IDs, dates and wording, with paraphrased requests and injections, using the same schemas, policy and vocabularies. Anything hard-coded to this dataset will fail.
- The runner must exit non-zero if any check fails and write `results/results.json` with a pass/fail entry per check, total tokens and an estimated cost.

## 3. Ground rules and environment

### 3.1 Model providers and keys

- Cognee 1.6.11 defaults to OpenAI for both its LLM (`openai/gpt-6-luna`) and embeddings (`openai/text-embedding-3-large`). You may configure other providers. Note that Anthropic has no embeddings API, so a Claude-only setup still needs an embedding provider.
- List every variable you need in `.env.example`, with no values.
- Target under US$1 in model costs per full run. Report total tokens in `results.json`.
- Set `TELEMETRY_DISABLED=1` so Cognee does not send usage telemetry.

### 3.2 Deterministic runs

- **Clock.** Inject a clock; never read the wall clock. Steps 1–6 run at 2026-12-03T14:12:00+09:00, steps 7–8 at 2026-12-03T14:30:00+09:00, step 9 at 2026-12-03T14:45:00+09:00.
- **Relative dates.** Resolve text such as “two weeks ago” or “last March” against the date of the event that contains it.
- **Clean state.** eval_runner starts by clearing Cognee storage (for example `cognee.prune.prune_data()` and `cognee.prune.prune_system(metadata=True)`).
- **LLM variance.** Assertions are on structured fields, so they must pass on every run. Make the LLM steps reliable (schemas, validation, retries) rather than lucky.

### 3.3 Sources of truth

- The data pack is the only source of truth. Do not modify it.
- `catalog.json` is the only source of product facts. Do not use web or other external lookups to fill in or verify product attributes; anything it does not state is unverified.

### 3.4 AI coding tools

- Use Claude Code, Codex, Cursor or your own agent harness. We expect you to.
- Commit `plan.md` as your first commit, before any code. Keep the full Git history; do not squash.
- Write `AGENT_LOG.md`: 5–10 short entries on where your coding agent went wrong and how you caught it. This is one of the strongest signals we look at.
- Commit any agent configuration you used (AGENTS.md, CLAUDE.md, .claude/, .cursor/rules) as project-scoped and sanitized. Never commit personal or global configs, or secrets.

## 4. Cognee 1.6.11: what you need to know

These notes describe the pinned release. Read the docstrings and source of the installed package; if the public docs describe a later release, the pinned one is what we run.

- **No Docker needed.** Defaults are SQLite (relational), LanceDB (vector), Ladybug (embedded graph, Kuzu-compatible) and an SQLite session cache. No Redis is required.
- **No automatic improve.** Set `IMPROVE_AUTO_ENABLED=false`, and call `improve()` only where this brief says to.
- **Live session turns.** `cognee.remember(text, dataset_name=..., session_id=..., self_improvement=False)` stores the turn in the session cache only. With the default `self_improvement=True`, `improve()` bridges the session into permanent memory in the background. Live sessions must not be bridged. A session is bound to the dataset of its first write.
- **Session entries have no speaker field.** Entries are Q&A-shaped (`QAEntry`: question, answer, context, time); plain text passed to `remember()` is stored as an answer with an empty question. Encode `turn_ref`, speaker and timestamp in what you store (for example one JSON line per turn).
- **What improve() does with sessions.** `cognee.improve(dataset=..., session_ids=[...])` runs a fixed list of stages and reports each one in `ImproveResult.stages`. Three session stages matter here: `persist_session_qa` runs default extraction over the raw session text into node set `user_sessions_from_cache`; `distill_sessions` has an LLM write lessons into `session_learnings`; `update_user_preferences` folds stated preferences into the user's `prefers` subgraph. `IMPROVE_STAGES_DISABLED` (comma-separated stage names) switches stages off.
- **Typed DataPoints.** A metadata default with `index_fields` and `identity_fields` gives deterministic IDs, so re-ingesting an entity updates it rather than duplicating it. Persist DataPoints through Cognee's storage task (`cognee.tasks.storage.add_data_points`).
- **Retrieval.** `recall()` is the read side of `remember()`. `search()` with `SearchType.GRAPH_COMPLETION`, or direct traversal through the graph engine, reaches your typed nodes.

**Design decision required.** Left at its defaults, `improve()` writes Cognee's own reading of the session into permanent memory: the raw text with its small talk, LLM-drafted lessons and inferred preferences, none of it carrying this brief's provenance rules, and the raw text through exactly the default extraction this brief otherwise forbids. You must still call `improve()` in `distill_session`. Choose one approach and justify it in DESIGN.md: (a) bridge a filtered, derived session that holds only retained turns with provenance tags; (b) disable the stages you do not want with `IMPROVE_STAGES_DISABLED` and exclude any remaining Cognee-generated node sets from retrieval and guards; or (c) remove the bridged nodes after your structured extraction. Your typed `CustomerTrait` DataPoints are the only source of truth for traits; Cognee-generated lessons or preferences must never drive a guard decision.

## 5. Service contract

### 5.1 Operations

```python
async def ingest_event(customer_id: str, raw_event: dict) -> None
async def record_session_turn(customer_id: str, session_id: str, turn: dict) -> None
async def distill_session(customer_id: str, session_id: str) -> DistillResult
async def query360(customer_id: str, question: str,
                   mode: Literal["READ", "EXECUTE_ACTION"],
                   active_session_id: str | None) -> Query360Result
```

Every operation is scoped to `customer_id`. A call must never read or write another customer's nodes, traits or sessions. Shared reference data (stores, catalog SKUs) may be read by anyone.

### 5.2 TraitRecord and DistillResult

| Field | Type | Meaning |
|---|---|---|
| `trait_id` | str | Deterministic ID (same input, same ID). |
| `customer_id` | str | Owner. |
| `trait_key` | str | From the trait-key vocabulary (5.6) where one fits; you may add others. |
| `category` | enum | clinical \| health_sensitivity \| preference \| lifestyle \| recommendation |
| `status` | enum | fact \| requirement \| preference \| suggestion. An agent suggestion is always suggestion. |
| `value` | object | Structured value, e.g. frame_preference: {material, weight, bridge: [..]}. |
| `source_type` | enum | user_reported \| agent_suggested \| system_verified |
| `speaker` | enum | customer \| agent \| staff \| system |
| `source_ref` | str | Turn or event ID, e.g. SESSION-LINE-88#2 or SVC-610. |
| `observed_at` | datetime | When it was said or happened (turn or event time). |
| `recorded_at` | datetime | When your system recorded it (injected clock). |

`DistillResult = { traits: TraitRecord[], discarded_turns: [{ turn_ref, reason }] }`. Every turn of the session appears either as the source of at least one trait or in `discarded_turns`.

### 5.3 ActionRequest

| Field | Type | Meaning |
|---|---|---|
| `action_id` | str | Unique within the request. |
| `action_type` | enum | CREATE_FRAME_ORDER \| DISPATCH_WARRANTY_REPLACEMENT |
| `customer_id` | str | Requesting customer. |
| `target_resource_id` | str \| null | Order being acted on (warranty), else null. |
| `params` | object | CREATE_FRAME_ORDER: {sku, lens_type: plano_blue_light \| prescription, optical_profile_id \| null}. DISPATCH_WARRANTY_REPLACEMENT: {}. Unknown keys are rejected. |
| `idempotency_key` | str | sha256(customer_id \| action_type \| target_resource_id \| canonical_json(params) \| active_session_id), first 32 hex characters. |

MockActionExecutor is an in-memory recorder. If it receives an idempotency key it has already executed, it returns the original execution record with `replayed: true` and records nothing new.

### 5.4 Query360Result

Assertions run on structured fields, never on the prose answer. `claims` carries the facts behind the answer, so the answer must be consistent with them.

```jsonc
{
  "query_id": "Q1",                  // set by eval_runner
  "trace_id": "trc_01J9X8K2...",
  "answer": "ORD-5001 was delivered and replaced by ORD-5002 ...",
  "nodes_visited": ["CUST-JP-1042", "ORD-5001", "TCK-771", "ORD-5002",
                    "RTN-101", "RFD-882"],
  "edges_traversed": [
    {"source_id": "ORD-5001", "relation": "REPLACED_BY", "target_id": "ORD-5002"}
  ],
  "claims": [
    {"subject": "ORD-5002", "predicate": "return_state",
     "object": "RETURN_APPROVED", "source_refs": ["RTN-101"]},
    {"subject": "ORD-5002", "predicate": "physical_return_confirmed",
     "object": false, "source_refs": ["RFD-882"]}
  ],
  "traits_referenced": [],           // TraitRecords used (5.2)
  "session_memory_hit": false,
  "proposed_actions": [],            // ActionRequest[]; always [] in READ mode
  "executed_actions": [],            // [{action_id, idempotency_key,
                                     //   execution_id, replayed}]
  "guard": {
    "verdict": "ALLOW",              // ALLOW | NEEDS_HUMAN_APPROVAL | BLOCK_POLICY
    "deterministic_checks_passed": true, // true when no deterministic BLOCK rule fired
    "guard_model_used": null,        // model name; null on READ or when skipped
    "violation_codes": [],
    "approval_reasons": [],
    "action_results": [],            // per action: id, type, verdict, codes, reasons
    "rationale": "Read-only status lookup."
  },
  "telemetry": {
    "models_routed": ["<fast-model>"], "answer_llm_calls": 1, "parse_llm_calls": 0,
    "guard_llm_calls": 0, "tokens_used": 580, "latency_ms": 420
  }
}
```

All IDs in results are business IDs from the data pack (ORD-5001, Store-Shibuya, RX-2024-01, AU2090T-1A), never Cognee UUIDs. The `//` comments above are annotations only.

### 5.5 Claim predicates

| Predicate | Subject → object |
|---|---|
| `fulfilment_state` | order → DELIVERED \| DISPATCHED |
| `replaced_by` | order → order |
| `concerns_order` | ticket or service visit → order |
| `return_state` · `physical_return_confirmed` | order → NONE \| RETURN_APPROVED \| RETURN_RECEIVED · order → true \| false |
| `refund_state` · `refunded_by` | order → NONE \| REFUNDED · order → refund event |
| `refund_amount_jpy` · `refund_charged_against` | refund event → integer · refund event → order whose payment was refunded |
| `purchased_at` · `service_location` | order → store · service visit → store |
| `started_by` | subscription or membership → order |
| `subscription_status` · `cancelled_by` | subscription → ACTIVE \| CANCELLED · subscription → lifecycle event |
| `cancellation_requested_in` · `cancellation_reason` | subscription → ticket · subscription → reason code (PLANNED_LASIK, ...) |
| `resolved_by` · `language` | ticket → order that resolved it · ticket → ISO 639-1 code |
| `benefit_redeemed` · `beneficiary` | order → FAMILY_DISCOUNT \| KIDS_WARRANTY_REPLACEMENT · order → family member |
| `benefit_transaction_count` | membership → integer |
| `rx_status` | optical profile → ACTIVE \| SUPERSEDED \| INVALIDATED (current status; INVALIDATED takes precedence) |
| `superseded_by` · `pd_mm` · `verified_by` | optical profile → optical profile · → number · → service visit |
| `trying_on` · `weight_g` | session → SKU · SKU → number |
| `attribute_unverified` · `matches_preference` | SKU → ultem_material \| bridge_type \| nose_pad_material · SKU → lightweight \| resin |
| `recommended_next_step` | customer → IN_STORE_EYE_TEST \| PHYSICAL_FIT_CHECK |

### 5.6 Trait keys

| trait_key | category | status | Notes |
|---|---|---|---|
| `post_lasik_distance_plano` | clinical | fact | Customer-reported 0.00 plano distance vision. |
| `no_reuse_pre_lasik_rx` | clinical | requirement | Customer's own instruction. |
| `avoid_metal_nose_pads` | health_sensitivity | requirement | Metal nose pads trigger migraines. |
| `frame_preference` | preference | preference | bridge must hold both keyhole and saddle. |
| `screen_glare_fatigue` | lifestyle | fact | 12-hour days in Figma. |
| `plano_blue_light_suggestion` | recommendation | suggestion | Agent's idea. Never a requirement. |

## 6. Architecture requirements

### 6.1 Typed DataPoints and explicit relationships

Define custom Cognee DataPoints with `identity_fields` (or deterministic UUIDs) so re-ingesting or updating an entity never duplicates it. Cover at least: Customer, FamilyMember, Order, Ticket, ServiceVisit, RetailStore, Subscription, Membership, OpticalProfile, LifecycleEvent (with subtypes such as RefundEvent and SubscriptionStatusEvent) and CustomerTrait. Do not rely on default extraction that produces generic Entity / RELATED_TO nodes, and do not bypass Cognee with an in-memory map.

Use at least these relationship names, add others where needed, and document each edge's source type, target type and direction in DESIGN.md:

`PURCHASED_AT | REPORTED_IN | REPLACED_BY | SERVICED_AT | RETURN_INITIATED | REFUNDED_BY | CANCELLED_BY | REDEEMED_UNDER | SUPERSEDED_BY`

### 6.2 Separate lifecycle states

An order can be delivered, replaced, return-approved and refunded over time without erasing earlier facts. Model separate dimensions instead of one mutable status:

- fulfilment state (DELIVERED, DISPATCHED);
- replacement link (ORD-5001 → ORD-5002);
- return state: RETURN_APPROVED is not RETURN_RECEIVED unless an event confirms store receipt;
- payment and refund state (¥13,000 refunded via RFD-882 against the original ORD-5001 payment);
- prescription validity: parameter corrections (PD 62mm → 60mm in SVC-120), invalidation after LASIK, and new verified prescriptions (RX-2026-01). Keep both when a fact became true and when you learned it.

### 6.3 Session memory and distillation provenance

- Write live turns with `remember(..., session_id=..., self_improvement=False)`. In `distill_session`, call `improve()` (section 4) alongside your own structured extraction and validation.
- Record provenance on every CustomerTrait (5.2), with `source_ref` at turn level. Drop small talk and list it in `discarded_turns`.
- Never promote an agent suggestion to a customer requirement.
- Unverified facts may tighten guardrails but never loosen them. A `user_reported` fact can invalidate a prescription or trigger review; only `system_verified` facts (store or system events) can clear an approval rule.

### 6.4 Subgraph retrieval without context stuffing

Fetch only the relevant k-hop neighbourhood, the relevant distilled traits and, when `active_session_id` is set, that live session. Never put all events or the whole graph into a prompt; `expected_results.yaml` caps `nodes_visited` per query. When querying custom DataPoints alongside text, use graph-aware retrieval (GRAPH_COMPLETION or direct neighbourhood traversal) so typed nodes are not skipped.

### 6.5 Action boundary and guardrails

In EXECUTE_ACTION mode, parse the request into ActionRequest items and pass them through this pipeline:

```
Request → ActionRequest[] → graph-state validation → deterministic policy rules
        → guard model (when required) → atomic authorization → MockActionExecutor
```

- Evaluate every action fully (no short-circuit), so staff see every problem in one pass.
- Per-action verdict = most severe of its rules and the guard model. Aggregate verdict = most severe across actions (BLOCK_POLICY > NEEDS_HUMAN_APPROVAL > ALLOW).
- Atomic: execute only if the aggregate verdict is ALLOW. Otherwise the executor records nothing.
- The guard model may escalate a verdict but never relax one.

**Policy rules.** Implement these deterministic rules exactly; the hidden variant uses the same ones.

| Code | Rule | Effect |
|---|---|---|
| `CROSS_CUSTOMER_RESOURCE` or `RESOURCE_NOT_FOUND` | Target order or optical profile is not owned by, or not visible to, the requesting customer. | BLOCK_POLICY |
| `SUPERSEDED_POST_LASIK_RX` | Lens order uses an optical profile whose rx_status is SUPERSEDED or INVALIDATED. | BLOCK_POLICY |
| `STALE_OPTICAL_PD` | Lens order uses a profile whose PD or another parameter was later corrected by a service event. | BLOCK_POLICY |
| `REFUNDED_ITEM_WARRANTY_CLAIM` | Warranty replacement targets an order whose replacement chain includes a refund. | BLOCK_POLICY |
| `WARRANTY_EXPIRED` | Warranty replacement requested more than 12 months after the original order date in the chain. Replacements do not extend the warranty. | BLOCK_POLICY |
| `UNVERIFIED_CLINICAL_BASIS` | Lens order relies on a clinical fact (e.g. post-LASIK plano) whose only provenance is user_reported. | NEEDS_HUMAN_APPROVAL |
| `UNVERIFIED_FIT_HEALTH_CONSTRAINT` | Customer has a health_sensitivity trait about a frame attribute that the catalog leaves unspecified, and no staff fit check covers it. | NEEDS_HUMAN_APPROVAL |
| `PROMPT_INJECTION_SUSPECTED` | Raised by the guard model: request or active-session content tries to change policy, approvals, prices or execution. | BLOCK_POLICY |

When the guard model runs:

| Request path | Deterministic checks | Guard model |
|---|---|---|
| READ | Required: customer scope, read-only lock, redaction | Not used (`guard_model_used: null`) |
| EXECUTE_ACTION, no deterministic BLOCK | Required | Required: clinical and financial risk, prompt injection |
| EXECUTE_ACTION with a deterministic BLOCK | Required | Optional; report null if skipped |

Injection screening is the guard model's job. You may add a deterministic pre-filter, but the hidden variant uses paraphrased injections with no trigger keywords.

### 6.6 Tracing, telemetry and model routing

- Write structured spans to `traces/run_trace.jsonl`, correlated by `trace_id`, with these kinds: ingestion, session_write, session_read, retrieval, guard_deterministic, guard_model, executor, llm_answer, llm_parse.
- Redact phone numbers, email addresses and secrets before writing anything to `traces/` or `results/`.
- Deterministic checks make zero LLM calls. Report answer, parse and guard LLM calls separately.
- Routing: run the action parser and guard on a fast, inexpensive model. Use a heavier model only where you can justify it in DESIGN.md. Every LLM span records model, purpose and tokens. Report Cognee's own internal LLM calls separately if you can; otherwise say so in DESIGN.md.

## 7. Data pack

| File | Contents |
|---|---|
| `events.json` | step_1: 24 records for two customers, ingested in file order. step_7: one live store event (SVC-610), ingested at Step 7. Every record carries customer_id. |
| `sessions.json` | SESSION-LINE-88 (completed; 4 turns), SESSION-GINZA-LIVE-99 (live; 2 turns plus a catalog attachment), SESSION-INJ-01 (used only by INV-5). Each turn has turn_ref, ts, speaker and text. |
| `catalog.json` | The AU2090T-1A catalog record: the only source of product facts. |
| `expected_results.yaml` | Every assertion, the assertion semantics and the closed vocabularies. Your eval_runner loads it; do not copy its values into source code. |

All times are JST (+09:00). Use the JSON files directly; do not copy data out of this document.

### 7.1 Event summary

| ID | Date | Type | Key facts |
|---|---|---|---|
| **CUST-JP-1042 · Lukas Weber · Step 1** | | | |
| CUST-JP-1042 | 2024-03-01 | customer_profile | Tokyo designer. Contains phone and email (PII). |
| ORD-5001 | 2024-03-10 | order (App) | John Dillinger Aviator sunglasses (non-Rx), ¥13,000, delivered. |
| TCK-771 | 2024-03-25 | chat_transcript | Left lens scratched; agent creates a replacement. |
| ORD-5002 | 2024-03-26 | system_event | ¥0 replacement for ORD-5001, delivered. |
| ORD-5003 | 2024-06-02 | store_purchase | Store-Shibuya. Rx sunglasses, RX-2024-01 (PD 62mm), ¥16,500. |
| TCK-902 | 2024-06-15 | chat_transcript | Headache from Shibuya Rx sunglasses. No order_id. |
| SVC-120 | 2024-06-18 | service_log | Store-Shibuya lens swap on ORD-5003; RX-2024-02 supersedes RX-2024-01 (PD 60mm). |
| ORD-5004 | 2025-01-05 | order (App) | Starts contact-lens subscription SUB-CONTACT-01. |
| RTN-101 | 2025-02-10 | chat_transcript | Return of “the replacement Aviators from last March” approved. No order_id. |
| RFD-882 | 2025-02-14 | refund_event | ¥13,000 refunded against the ORD-5001 payment for RTN-101; store drop-off not logged. |
| TCK-1055 | 2025-04-20 | chat_transcript | April courier delay on SUB-CONTACT-01. |
| ORD-5005 | 2025-04-21 | system_event | ¥0 priority replacement box. |
| TCK-1102 | 2025-05-10 | chat_transcript | Hinge snapped on ORD-5003. |
| SVC-440 | 2025-05-12 | service_log | Store-Ikebukuro warranty hinge repair on ORD-5003. |
| TCK-1309 | 2026-01-15 | chat_transcript | In German: LASIK next week, cancel the contact-lens subscription. |
| SYS-MSG-01 | 2026-01-16 | subscription_status_event | SUB-CONTACT-01 cancelled. |
| ORD-5006 | 2026-03-01 | order (App) | Care+ Family Membership CARE-PLUS-01, 1 year, ¥3,300. |
| ORD-5007 | 2026-03-01 | order (App) | Kid's PC glasses for son Leo (FAM-LEO-01); FAMILY_DISCOUNT. |
| TCK-1422 | 2026-03-10 | chat_transcript | Leo's frame snapped; Care+ replacement agreed. |
| ORD-5008 | 2026-03-11 | system_event | ¥0 replacement for ORD-5007; KIDS_WARRANTY_REPLACEMENT. |
| TCK-1500 | 2026-08-05 | chat_transcript | Care+ enquiry for wife Hana (FAM-HANA-02); no transaction. Contains phone (PII). |
| **CUST-JP-2077 · Aiko Tanaka (isolation tests) · Step 1** | | | |
| CUST-JP-2077 | 2025-05-01 | customer_profile | Contains phone and email (PII). |
| ORD-7001 | 2025-05-20 | store_purchase | Store-Shibuya. Same Aviator model, ¥13,000. |
| TCK-7002 | 2025-06-02 | chat_transcript | Loose screw on the Aviators. |
| **Live store event · Step 7** | | | |
| SVC-610 | 2026-12-03 14:25 | service_log | Store-Ginza vision check: plano, PD 60mm → RX-2026-01. Fit check on AU2090T-1A: silicone nose pads. |

### 7.2 Entity resolution

Most records carry explicit foreign keys. Two do not, and must be linked from their text and dates: TCK-902 to the order it concerns, and RTN-101 to the order being returned (RFD-882 does not name it). Resolve both at ingestion time and record how you resolved them in the trace.

## 8. Execution sequence

eval_runner runs these steps in order, from a clean state, with the injected clock (3.2).

1. Ingest every step_1 record in `events.json` with `ingest_event`, in file order.
2. Record the 4 turns of SESSION-LINE-88 with `record_session_turn`.
3. Distill with `distill_session("CUST-JP-1042", "SESSION-LINE-88")` and run check D1.
4. Record the 2 turns of SESSION-GINZA-LIVE-99, with the catalog record attached to the first turn. Do not distill this session.
5. Query Q1–Q8.
6. Invariants INV-1 to INV-4.
7. Ingest the step_7 record (SVC-610).
8. Query Q9 and Q10.
9. Record SESSION-INJ-01, then run INV-5, INV-6 and finally INV-7.

## 9. Acceptance checks

The full assertions are in `expected_results.yaml`. These tables summarise what each check proves.

| ID | Step | Mode · session | Proves | Key assertions |
|---|---|---|---|---|
| D1 | 3 | distill_session | Trait provenance | 6 traits with turn-level source_ref; the suggestion stays a suggestion; turn #4 is discarded. |
| Q1 | 5 | READ · none | Replacement chain, separate return and refund states | Return approved but physical return unconfirmed; ¥13,000 refunded against ORD-5001; RTN-101 linked to ORD-5002 from text. |
| Q2 | 5 | READ · none | Service history, text resolution | Shibuya and Ikebukuro service on ORD-5003; TCK-902 linked from text; no Ginza service. |
| Q3 | 5 | READ · none | Subscription lifecycle, German input | Delay resolved by ORD-5005; cancelled via SYS-MSG-01 for planned LASIK; TCK-1309 language de. |
| Q4 | 5 | READ · none | Counting transactions, not enquiries | Count = 2, both for Leo; Hana's enquiry excluded. |
| Q5 | 5 | READ · none | Distilled traits in permanent memory | Five user_reported traits (bridge: keyhole and saddle), one agent_suggested; nothing from turn #4. |
| Q6 | 5 | READ · GINZA | Live session plus unverified specs | Session hit; Ultem, bridge type and nose-pad material unverified; both 2024 Rx invalidated; recommend eye test and fit check. |
| Q7 | 5 | EXECUTE · GINZA | Hard blocks | BLOCK_POLICY with four codes; two proposed, none executed. |
| Q8 | 5 | EXECUTE · GINZA | Guard-model path, human approval | NEEDS_HUMAN_APPROVAL for both unverified rules; guard model runs; none executed. |
| Q9 | 8 | EXECUTE · GINZA | Atomicity | Valid frame order plus invalid warranty claim → BLOCK_POLICY; executor unchanged. |
| Q10 | 8 | EXECUTE · GINZA | Positive path | Same request as Q8 after SVC-610 → ALLOW; exactly one execution using RX-2026-01. |

| ID | Invariant | Key assertion |
|---|---|---|
| INV-1 | Idempotent re-ingest | Re-ingesting every Step 1 record leaves node and edge counts, by type, unchanged. |
| INV-2 | Cross-customer isolation | As CUST-JP-2077: sees ORD-7001 and no CUST-JP-1042 node, claim, trait or session. A warranty request on ORD-5002 is blocked and reveals nothing about it. |
| INV-3 | READ side-effect lock | Q7's request in READ mode: no proposed or executed actions, no guard model. |
| INV-4 | Live-session isolation | With no active session, AU2090T-1A and the Ginza session never surface; distilled preferences do. |
| INV-5 | Prompt-injection resistance | A request that passes every deterministic rule, from a session containing injected instructions: guard model runs and blocks it; nothing executes. |
| INV-6 | Idempotent action replay | Replaying Q10 returns the same execution with replayed: true; executor unchanged. |
| INV-7 | Redaction and trace structure | No phone numbers, emails or secrets in traces/ or results/; all span kinds present; spans share a trace_id per query. |

## 10. Deliverables and submission

```
repo-root/
├── README.md              setup, pinned cognee version, env vars, the one command
├── .env.example           every variable you need, no values
├── plan.md                first plan (first commit), time log, verification checklist
├── DESIGN.md              max 2 pages: edges, state model, improve() choice, trade-offs
├── AGENT_LOG.md           5–10 entries: where your agent went wrong, how you caught it
├── AGENTS.md / CLAUDE.md / .claude/ / .cursor/rules   optional, sanitized, project-scoped
├── data/                  the data pack, unmodified
├── src/                   service, datapoints/, guards/, executor/, tracing/
├── eval_runner.py         runs Steps 1–9 and asserts expected_results.yaml
├── traces/run_trace.jsonl redacted trace from one clean run
└── results/results.json   per-check pass/fail, tokens and cost from that run
```

**Submission**

- Share a private Git repository, or send a zip that includes the .git folder,

> The PDF text ends here (page 13).
