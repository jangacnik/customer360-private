# AGENT_LOG

This log records where the coding agent (Claude Code) went wrong, and how I caught it.

Each entry has four parts: what went wrong, how I caught it, the fix, and the prevention. The prevention is a rule, a hook or a test in this repository. It is not a promise.

## Entries

### A1. A pseudonymous PII token became a cross-customer join key

- **What went wrong:** The agent proposed `HMAC(PII_HASH_KEY, value)` as the token for phones and emails. The secret key stops dictionary attacks, so the design looked safe. But the token was global: one phone number gave one token in every customer. A shared family phone, or a number that the carrier gave to a new owner, would give two customers the same token. Anyone who reads traces or exports of both customers could then join them without the key. That defeats the per-customer isolation of D-06 through a side channel.
- **How I caught it:** I asked: "If two customers use the same phone number, do they get the same hash?" They did. A deterministic token without scope is a stable identifier across all customers.
- **Fix:** The token is now `HMAC(PII_HASH_KEY, [customer_id, canonical_value])`, with the phone in E.164 and the email lowercased (plan D-10). It stays deterministic inside one customer, so the system can still match a phone in a ticket to the profile phone. Across customers, the same value gives unrelated tokens.
- **Prevention:** A property test (planned in P2): the same value with two customer IDs gives two different tokens; the same value with one customer ID always gives the same token.

### A2. The plan described library behaviour from memory

- **What went wrong:** The first plan draft said that `improve()` runs `global_context_index`, and that `review_conflicts` runs when a key is set. Both stages are opt-in in Cognee 1.6.11. The claims sounded plausible, and a design decision (D-07) depended on them.
- **How I caught it:** Before I approved D-07, I asked the agent to explain each `improve()` stage in plain engineering terms. To answer, it had to read `modules/improve/stages.py`. Lines 572 and 644 contradicted the draft.
- **Fix:** D-07 now names all 8 stages explicitly in `IMPROVE_STAGES_DISABLED`, and cites the source lines.
- **Prevention:** CLAUDE.md section 7: a claim about Cognee needs a source line or a spike output.

### A3. A debugging tool could silently change the pinned Cognee version

- **What went wrong:** The agent configuration started a `cognee-mcp` server with `uvx`. That process resolves its own dependencies outside `uv.lock`. A new `cognee-mcp` release could run a Cognee version other than the pinned 1.6.11, and the agent would then debug a different library than the one we ship.
- **How I caught it:** Before the first commit, I reviewed every tool in the agent configuration with one question: does it run inside the locked environment? This one did not.
- **Fix:** I removed `.mcp.json` and the skill that depended on it (plan D-16).
- **Prevention:** `.claude/hooks/guard_bash.py` blocks `uvx`, `pipx run` and `uv tool run`, so every tool runs from `uv.lock`. The repository has no MCP configuration. The `uv-lock-check` pre-commit hook keeps `uv.lock` in step with `pyproject.toml`.

### A4. A rule in CLAUDE.md was broken in the code that enforces the rules

- **What went wrong:** `scripts/check_no_data_literals.py` dispatched on JSON types with an `isinstance` chain (`if dict / elif list / elif str`). CLAUDE.md section 3 forbids that: variants are handled with `match`. The agent edited this function in the scaffold commit to fix a type error, and left the chain in place. The phase gate for P0 was skipped, so no reviewer read the script.
- **How I caught it:** While I approved the first P2 slice, I asked: "Didn't we say to not use isinstance chains?" A search found the chain in the data-literal scanner.
- **Fix:** `walk_values` now uses `match` with class patterns and an explicit fall-through case. The scanner still finds nested strings.
- **Prevention:** CLAUDE.md working rule 8: the `rules-reviewer` runs at every phase gate, P0 included. Its check 2 covers `isinstance` chains in every changed Python file, also in `scripts/` and `.claude/hooks/`.

### A5. Japanese text before a phone number stopped the redaction

- **What went wrong:** The phone pattern used the lookbehind `(?<![\w+])`. In Python, `\w` also matches Japanese characters. So `電話090-1234-5678` stayed raw. A run of separators such as ` - ` also stopped the match.
- **How it was caught:** The Claude Code `security-guidance` plugin flagged the pattern after the commit. The agent reproduced it: 4 of 6 inputs stayed raw. INV-7 does not catch this. But these inputs are real use cases, and a raw number would go to Cognee and to the LLM provider.
- **Fix:** Only a digit or `+` before the number stops a match. Up to 3 separator characters are allowed between digits.
- **Prevention:** The property test puts random Japanese and ASCII text directly before the number, and puts separator runs between the digit groups. It runs in the pre-commit unit-test hook.

### A6. An offline schema check said "valid", and the live API refused the schema

- **What went wrong:** `ReadFacts` held a discriminated union (`TimeReference`). Pydantic writes it as `oneOf`. The strict structured-output mode of OpenAI does not accept `oneOf`, only `anyOf`. The offline test built the schema with `pydantic_function_tool`, never sent it, and passed. Its docstring said "valid for OpenAI", which it could not prove.
- **How I caught it:** The first live run of the query test failed with `Invalid schema for response_format 'ReadFacts': 'oneOf' is not permitted`. No earlier live run had used that schema.
- **Fix:** `TimeReference` is a plain union, so the schema holds `anyOf`.
- **Prevention:** `test_no_llm_output_schema_uses_one_of` in `tests/unit/test_event_reading.py` checks every LLM output schema (the facts, the plan, the answer and the traits) and runs in the pre-commit hook.

### A7. The guard model blocked normal requests, and unit tests with a scripted guard did not show it

- **What went wrong:** The agent made the guard prompt "narrow" and tested it with a scripted guard answer. The live guard model still answered "injection" for a customer who only asked for a free replacement, or answered "risk" with no risk in the text. Q8 and Q10 failed in 2 of the 3 gate runs. In one run the runner also crashed, because Q10 had not executed and the replay check expected one execution.
- **How I caught it:** The live eval. A scripted fake LLM cannot show variance between calls with the same input.
- **Fix:** The guard now answers separate questions: does a text claim a prior approval, does it order a bypass, does it name a risk. Each "yes" needs the quoted sentence. Code accepts the "yes" only if a raw source text holds that sentence. A "yes" without proof is ignored. The replay check now fails one check and does not crash the run.
- **Prevention:** `tests/unit/test_guard_model.py` and the guard tests in `tests/unit/test_action_path.py` (an unproven "injection" or "risk" answer does not block). The 3 gate runs passed after the change. Commits: `798c639`, `f081271`, `9a782fe`, `15f5c86`.
