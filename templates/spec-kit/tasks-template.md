# Tasks: [FEATURE NAME]

## Format: `- [ ] T### [P?] [ADR-###|NO-ADR] [@agent] Description`
`@agent` is the roster owner; required once `subagents.json` has >=2 writers.

## Phase 1: Setup
- [ ] T001 [NO-ADR] Verify environment, `contracts.py validate`, and baseline tests

## Phase 2: Core Implementation (ADR-Bound)
- [ ] T002 [P] [ADR-001] Write failing fitness/unit test and implement primary boundary
- [ ] T003 [ADR-002] Implement workflow/routing step and schema validation

## Phase 3: Verification & Polish
- [ ] T004 [NO-ADR] Run `run_fitness.py`, `contract-auditor`, and real runtime E2E check
