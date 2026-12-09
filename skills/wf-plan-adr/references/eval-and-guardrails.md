# Evaluation, Judge Calibration & Runtime Guardrails

Distilled from `ccar-p-v1-1` (`3-1..3-8`, `4-1..4-7`, `5-1..5-6`, `7-2`), `ccdv-p` (`2-1..2-3`, `5-1..5-3`, `7-1..7-3`), and `ccdv-f-v1-1` (`4-1..4-2`, `7-1..7-2`).

## 1. Eval & CI Gate Rules
- **Gate on `outcome` + state + `pass^k`, not transcript prose (`ccar-p` `4-1`, `ccdv-p` `5-1`):** An agent saying "done" when the DB/file did not change is a transcript-only eval leak.
- **Regression vs Capability suites (`ccdv-p` `5-1`):** Gate CI/CD on deterministic regression suites in a clean environment; use capability suites for measurement, not blocking releases.
- **Pin model IDs & check deprecation (`ccar-p` `4-7`):** Never use drifting aliases in production. On model upgrade: drop deprecated `temperature != default` / `prefill` / `budget_tokens` (`ccdv-f` `2-1`, `5-1`), run `held-out` regression + paired diff, and pick the cheapest tier meeting the quality floor.

## 2. LLM-as-Judge Bias Mitigation (`ccar-p` `4-3`, `ccdv-p` `5-2`)
- **Cross-model & blind:** Judge MUST use a different model family/tier than candidates and score strictly by path label (`cand-1`, `cand-2`).
- **Calibrate & allow `unknown`:** Randomize candidate order (mitigate position bias), penalize/ignore prose length, include an `"unknown / insufficient evidence"` option, and calibrate against human labels (re-calibrate whenever judge model changes).

## 3. Trace Root-Cause Analysis & Error Handling (`ccdv-f` `4-2`, `ccdv-p` `2-1`, `4-1`)
- **4-step trace RCA before editing prompts:** `request -> stop_reason -> tool_call/result -> parser`. Never hot-patch prompts before checking whether the failure came from model, harness, tool, or data.
- **Exit agent loop strictly on `stop_reason == "end_turn"` (`ccar-f` `1-1`):** Handle `tool_use`, `max_tokens`, `pause_turn`, and `refusal` (`stop_details`) explicitly.
- **Single-layer retry & idempotency (`ccar-p` `3-8`, `ccdv-p` `2-1`):** Never stack app-level retries on top of SDK retries (causes 9x 429 storms). Use `idempotency_key` for state-mutating calls; only retry `429` (`retry-after`) / `529`, never `400`.

## 4. Runtime Guardrails & Security (`ccar-p` `5-1..5-2`, `ccdv-p` `7-1..7-3`, `ccdv-f` `7-1..7-2`)
- **Break the Lethal Trifecta:** Never combine (1) private/sensitive data + (2) untrusted external input + (3) external exfiltration channel without cutting at least one edge outside the model.
- **Code/Hooks > Prompt rules:** Enforce hard bans via `PreToolUse` (`on_failure="block"`, fail-closed), `disallowed_tools`, and sandboxing (never rely on `bypassPermissions` or prompt warnings).
- **Precedence:** `Hook -> Deny -> Ask -> Mode -> Allow -> canUseTool`; `deny > defer > ask > allow`.
- **Untrusted content stays data:** Isolate external/tool content in `tool_result` JSON with source attribution; screen suspicious inputs with a lightweight classifier.
