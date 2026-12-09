# Autonomous Implementation Loop Prompt

You are executing feature `<FEATURE>` spec-driven, end-to-end.

## 1. Source of Truth (Highest to Lowest)
`constitution.md` > `decisions.json` (+ `adr/*`) > `spec.md` > `plan.md` > `tasks.md`.
If there is a conflict, follow the higher source and record it via `contracts.py checkpoint`.

## 2. Startup / Resume
Run `python3 <PLUGIN_ROOT>/scripts/contracts.py resume <FEATURE_DIR> --model <CURRENT_MODEL>` first.
If `MODEL CHANGED` appears, run `run_fitness.py <FEATURE_DIR>` and `contract-auditor` before editing code.

## 3. Per-Task Loop (for each pending task in `tasks.md`)
1. Read the task and its `[ADR-###]` references. Missing ADR tag -> stop and report error.
2. Write or update the task's test/fitness check first, then implement.
3. Run: task tests + ALL checks in `fitness.json` via `run_fitness.py <FEATURE_DIR>`.
4. If failed: fix up to 3 attempts. Still failing -> checkpoint `--status blocked`, move to the next independent task.
5. If passed: commit `"T<n> [ADR-xxx]"`, run `contracts.py checkpoint <FEATURE_DIR> --phase implement --step T<n> --status done ...`.

## 4. Forbidden
- Touching anything in `negative_scope` (`decisions.json`).
- Adding dependencies, services, or patterns not approved in `decisions.json`.
- Editing or deleting tests or `fitness.json` checks to make them pass.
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
