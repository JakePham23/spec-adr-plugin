# Autonomous Implementation Loop Prompt

You are executing feature `<FEATURE>` spec-driven, end-to-end.

## 1. Source of Truth (Highest to Lowest)
`constitution.md` > `decisions.json` (+ `adr/*`) > `spec.md` > `plan.md` > `tasks.md`.
If there is a conflict, follow the higher source and record it via `contracts.py checkpoint`.

## 2. Startup / Resume
Run `python3 <PLUGIN_ROOT>/scripts/contracts.py resume <FEATURE_DIR> --model <CURRENT_MODEL>` first.
- `MODEL CHANGED`: you are not on the locked orchestrator model in `lock.json`. Switch back, or stop and ask for an amending ADR (`freeze --amend`).
- `REVERIFY pending`: run `run_fitness.py <FEATURE_DIR>`, `contracts.py audit-prep <FEATURE_DIR>` + `contract-auditor`, write its review to the printed `review_output`, then `checkpoint --phase verify --step reverify --status done --model <locked model>`.
- `lock drift`: a frozen contract or agent definition changed. Stop and report; do not continue on drifted contracts.

## 3. Per-Task Loop (for each pending task in `tasks.md`)
1. Read the task, its `[ADR-###]` references and its `@owner`. Missing ADR tag -> stop and report error. Delegate to the owner agent from `lock.json` on its locked model (`contracts.py brief --role <owner>`).
2. Write or update the task's tests first, then implement. `fitness.json` is locked: a new or changed fitness check needs an approved ADR and `freeze --amend`.
3. Run: task tests + ALL checks in `fitness.json` via `run_fitness.py <FEATURE_DIR>`.
4. If failed: fix up to 3 attempts. Still failing -> checkpoint `--status blocked`, move to the next independent task.
5. If passed: commit `"T<n> [ADR-xxx]"`, run `contracts.py checkpoint <FEATURE_DIR> --phase implement --step T<n> --status done --agent <owner or orchestrator> --model <its locked model> ...`.

## 4. Forbidden
- Touching anything in `negative_scope` (`decisions.json`).
- Adding dependencies, services, or patterns not approved in `decisions.json`.
- Editing or deleting tests or `fitness.json` checks to make them pass.
- Running a task on an agent, model or provider that is not in `lock.json`.
- Hand-editing generated contract Markdown (edit JSON, then `contracts.py render`).

## 5. Stop & Ask Human When
- Any `replan_if` condition is triggered.
- An approved ADR must be violated -> return `needs_adr_amend` and stop.
- An irreversible action is needed (DB migration, data deletion, production deploy).

## 6. Completion Gate
Done only when all tasks pass, `/analyze` has zero CRITICAL findings, `contracts.py validate <FEATURE_DIR>` passes, and real runtime E2E verification (real server/CLI + real request) succeeds.
If runtime verification is blocked by environment limits, report `"NOT VERIFIED AT RUNTIME"` instead of claiming Done.

Final report JSON:
`{ "tasks_done": [], "tasks_blocked": [], "fitness_results": {}, "adr_conformance": "pass|fail", "runtime_evidence": "..." }`
