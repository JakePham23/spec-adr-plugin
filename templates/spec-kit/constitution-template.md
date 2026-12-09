# [PROJECT_NAME] Constitution

## Core Principles
1. **Spec-Driven & Contract-First:** Every non-trivial feature locks `spec.md`, `decisions.json`, and `fitness.json` before implementation.
2. **Minimal Justified Autonomy (AJR):** Prefer deterministic code or fixed workflows over agents unless an approved `ajr.json` justifies agentic autonomy.
3. **Hard Verification Gates:** No mocked-only completion; real runtime E2E verification and deterministic `fitness.json` checks are mandatory.

## ADR Hard-Constraint Governance
- Approved ADRs in `specs/<feature>/decisions.json` and `docs/adr/` are **hard architectural constraints**, not suggestions.
- Every implementation plan component and every task (`T###`) MUST trace to at least one approved `[ADR-###]` (or explicitly `[NO-ADR]` for pure chores).
- Any plan, task, or code change violating an approved ADR, touching `negative_scope`, or adding unapproved services/dependencies is a **CRITICAL** finding and MUST fail validation.
- Amending an approved ADR requires returning `needs_adr_amend` and re-opening Human Gate 1 before execution continues.
