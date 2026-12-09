## Architecture Decision Record (ADR) Governance

- Approved ADRs in `specs/<feature>/decisions.json` and `docs/adr/` are **hard architectural constraints**, not suggestions.
- Every implementation plan component and every task (`T###`) MUST trace to at least one approved `[ADR-###]` (or explicitly `[NO-ADR]` for pure chore tasks).
- Any plan, task, or code change that violates an approved ADR, touches `negative_scope`, or introduces unapproved services/dependencies is a **CRITICAL** finding in `/analyze` and MUST fail verification.
- Changing an approved ADR requires writing a formal amendment proposal (`needs_adr_amend`) and re-opening Human Gate 1 before execution continues.
