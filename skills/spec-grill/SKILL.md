---
name: spec-grill
description: "Interactive requirements and architecture interview (standalone grill-me + clarify) for Domain 1 ADRs and AJR/ADP. Probes ambiguities branch-by-branch using AskUserQuestion and writes clarifications.json + spec.md before locking ADRs."
---

# Spec Grill (Standalone Domain 1 Interview)

Resolve requirements and architectural ambiguities **before** drafting `decisions.json` or spawning subagents.

## Core Rules
1. **Inspect codebase first:** Read existing config, routes, schemas, and `specs/<f>/` before asking. NEVER ask questions already answered by code or repo files.
2. **Branch-by-branch, max 3 questions/turn:** Use the `AskUserQuestion` tool with 2-4 concrete choices and `(Recommended)` first. Never dump a 10-question wall.
3. **Skip resolved branches:** Only ask about genuine ambiguity or trade-offs.

## Interview Tree (5 Branches)
1. **Scope, I/O Contract & Negative Scope:**
   - Exact inputs/outputs, measurable `AC1..ACn`, and what must NOT be touched (`negative_scope`).
2. **Automation Boundary (1.1) & AJR:**
   - Reversibility (`reversible` vs `irreversible`), verifiability (automated test/oracle exists?), and `why_not_deterministic` (why pure code or fixed workflow is insufficient).
3. **Topology / Orchestration (1.3–1.4) & ADP:**
   - Single agent vs subagents vs agent team; `authority_tier` (`readonly` | `propose` | `execute_with_approval` | `autonomous`) and `handback_triggers`.
4. **Surface & Runtime (1.6):**
   - Regional data residency vs ZDR, cloud surface (`Anthropic API` | `Bedrock` | `Vertex` | `Foundry`), runtime (`Messages API` | `Agent SDK` | `Managed Agents`), latency/cost SLA.
5. **Verification & `replan_if`:**
   - Required `FIT-##` checks, real runtime smoke test, and conditions that must halt execution.

## Output & Gate
1. Write `specs/<f>/clarifications.json` matching `schemas/clarifications.schema.json` (`kind: "clarifications"`, `Q-01..Q-nn`, `ready_for_adr: true`).
2. Update `specs/<f>/spec.md` (`AC1..ACn`, I/O Contract, `Negative Scope`, `Assumptions`).
3. Run:
   ```bash
   P=${CLAUDE_PLUGIN_ROOT}
   python3 "$P/scripts/contracts.py" render specs/<f>
   python3 "$P/scripts/contracts.py" validate specs/<f>
   python3 "$P/scripts/contracts.py" checkpoint specs/<f> --phase frame --step spec-grill --status done --note "Clarifications locked" --next "Phase 2 Decide"
   ```
