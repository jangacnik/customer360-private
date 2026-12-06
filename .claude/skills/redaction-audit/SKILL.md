---
name: redaction-audit
description: Use after an eval run and before a commit that includes traces/ or results/. Scans the outputs for phone numbers, emails and secrets (INV-7) and checks the trace structure.
---

# Redaction audit

1. Get the patterns from `data/expected_results.yaml`, section `invariants`, check `INV-7`: `forbidden_literals` and `forbidden_patterns`. Do not copy them into `src/`.
2. Scan every file in `traces/` and `results/` for:
   - each forbidden literal;
   - each forbidden pattern;
   - the full-width forms of phones and emails (normalize the file text with NFKC before the scan);
   - stored PII that must never be logged: the customer and family-member names, cities and occupations from the profile records in `data/events.json`;
   - the value of each environment variable whose name ends in `_API_KEY`, `_SECRET`, `_TOKEN` or `_KEY`, with a length of 8 or more. Read the values in a subprocess. Never print them.
3. Check the structure of `traces/run_trace.jsonl`:
   - all required span kinds are present;
   - all spans of one `query360` call have the same `trace_id`;
   - each LLM span has `model`, `purpose`, `input_tokens` and `output_tokens`;
   - no span holds a prompt, a question, a raw turn or an answer text. Free text appears only as a hash.
4. Report only the file, the line number and the type of finding. Never print the value that you found.
5. If you find a leak, do not commit. Find the writer that skipped the redaction. Add a unit test that fails on the leak, then fix the writer.
