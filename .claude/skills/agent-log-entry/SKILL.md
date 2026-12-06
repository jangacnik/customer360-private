---
name: agent-log-entry
description: Use when a test, a hook, a review or the user catches a mistake that the coding agent made. Adds a short structured entry to AGENT_LOG.md.
---

# AGENT_LOG entry

The brief asks for 5–10 short entries. Reviewers read them closely. Be honest and specific.

1. Add the entry at the end of `AGENT_LOG.md`. Use the next number: A1, A2, and so on.
   ```markdown
   ### A<N>. <short title: what the agent did wrong>

   - **What went wrong:** <1–2 sentences. Name the file, the check or the decision.>
   - **How it was caught:** <test, hook, subagent review, eval run or user. Quote the shortest decisive line.>
   - **Fix:** <1–2 sentences.>
   - **Prevention:** <the rule, hook, test or skill that now stops it, with its file path. Not a promise.>
   ```
   Before you save, open the file that the prevention names. If the rule, hook or test is not there yet, add it first, or write "planned in <phase>".
2. Commit the fix on its own, with the trailers `Caught-by: <user|hook|test|rules-reviewer|eval>` and `Agent-log: A<N>`. A red test during test-first work is not an agent mistake. Do not log it.
3. Keep each entry under 80 words. Use STE: short sentences, active voice, one statement per sentence.
4. Never include a secret, PII or a long log.
5. Good candidates:
   - a value from the data pack in `src/`;
   - a Cognee API from newer docs or from memory;
   - an LLM answer that created a state edge;
   - an agent suggestion stored as a customer preference;
   - a text path that skipped the redaction;
   - a "done" claim without a live run;
   - a flaky LLM step.
