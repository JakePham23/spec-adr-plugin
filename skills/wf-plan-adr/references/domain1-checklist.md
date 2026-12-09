# Domain 1 Decision Checklist (CCAR-P v1.1 Verified Mapping)

Verified against `ccar-p-v1-1` (`1-1` through `1-6`):

## 1.1 Automation Boundary (`1-1-giao-viec-claude-va-nguoi`, `topic: "boundary"`)
Score each task on 6 axes (1–5):
1. **Reversibility** (1 = irreversible: DB delete, money transfer, external email)
2. **Blast radius** (impact if wrong, especially under untrusted users or high load)
3. **Ambiguity** (clear spec -> `code` or `workflow`; ambiguous -> `agent`)
4. **Verifiability** (automated test/oracle exists -> `agent` allowed; none -> `human` review)
5. **Compliance / Legal** (health, legal, finance, livelihood require domain-expert review + AI disclosure)
6. **Frequency × Cost**

**Verified rules & traps (`1-1`, `5-4`):**
- If `reversibility == 1` **AND** `verifiability <= 2`, assign `human` or `agent_with_approval`. Never assign autonomous `agent`.
- Do NOT split HITL merely by monetary threshold, do NOT approve every trivial step (causes bottleneck/rubber-stamping), and do NOT trust model self-reported confidence. Use `risk-stratified sampling` for low-risk flows and hard gates before irreversible actions.

## 1.2 Architecture Failure Mode & Stress Check (`1-2-danh-gia-kien-truc`)
Before locking topology, ask: *Which component breaks first under 10x load or untrusted input?*
- Enforce RBAC **before** retrieval (`3-2`), keep untrusted inputs in data role (`tool_result`), never rely on UPPERCASE prompt instructions instead of schema/hooks/RBAC (`1-2`, `5-1`).

## 1.3 Orchestration Pattern (`1-3-chon-mau-kien-truc`, `topic: "orchestration"`)
Pick the simplest pattern that satisfies ACs:

| Pattern | Use when |
|---|---|
| Single call + tools (Augmented LLM) | Short, clear task |
| Prompt chaining | Fixed sequential steps with gates |
| Routing | Inputs split into clear categories |
| Parallel (sectioning / voting) | Independent subtasks or consensus needed |
| Orchestrator–workers | Subtasks unknown upfront (e.g. multi-file edit) |
| Evaluator–optimizer | Clear grading rubric, iterative refinement |
| Autonomous agent | Open-ended multi-step; requires guardrails + HITL + `max_turns`/`max_budget_usd` |

## 1.4 Orchestrator & Subagent Split (`1-4-orchestrator-va-subagent`, `topic: "topology"`)
- **Split by context isolation, parallelism, or tool/permission boundary—NOT by artificial persona/role** (`1-4`).
- Subagents do not inherit coordinator chat history; pass explicit paths/criteria in `brief`.
- Design explicit error propagation (`is_error`, `errorCategory`, `isRetryable`) and synthesis checks so one failing branch does not silently corrupt the merged result.

## 1.5 Value-Within-SLA Decisions (`1-5-quyet-dinh-theo-gia-tri`, `topic: "hitl"`)
- Pick the option delivering maximum measurable value within cost ceiling and latency SLA (`2-1`: tune `effort` and prompt caching `tools -> system -> messages` before upgrading model tier).
- Define `hitl` checkpoint, `negative_scope`, and `replan_if` triggers explicitly.

## 1.6 Surface & Runtime (`1-6-chon-surface-va-runtime`, `topic: "runtime"`)
1. **Surface** (filter binding constraints first):
   - **Anthropic API**: newest features/betas first. **Trap:** ZDR is NOT equivalent to regional data residency (`1-6`, `5-5`).
   - **Amazon Bedrock / Google Vertex AI / Microsoft Foundry**: required for strict cloud data residency, VPC, or existing enterprise cloud compliance.
2. **Runtime** (verify surface support):
   - **Messages API Loop**: full custom control over tool loop, retries, and state.
   - **Agent SDK / Headless Claude Code**: built-in subagents, permissions, sandboxing, hooks; self-hosted uses `SessionStore`.
   - **Claude Managed Agents**: long-running background jobs without self-hosting loop/sandbox (check surface/ZDR compatibility first).
