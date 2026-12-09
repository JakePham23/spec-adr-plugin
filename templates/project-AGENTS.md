# Project Agent Instructions

## Repo Map
- `src/` — application source code
- `tests/` — unit, integration, and `tests/fitness/` architecture checks
- `specs/<NNN-feature>/` — feature contracts (`decisions.json`, `fitness.json`, `subagents.json`, `state.json`, `spec.md`, `plan.md`, `tasks.md`)

## Commands
- Test: `<test_cmd>`
- Fitness: `python3 ~/.gemini/config/plugins/wf-plan-adr/scripts/run_fitness.py specs/<feature>`
- Validate contracts: `python3 ~/.gemini/config/plugins/wf-plan-adr/scripts/contracts.py validate specs/<feature>`

## Source of Truth (Highest to Lowest)
`.specify/memory/constitution.md` > `specs/<feature>/decisions.json` (+ `adr/*`) > `spec.md` > `plan.md` > `tasks.md`

## Before Coding
Run `python3 ~/.gemini/config/plugins/wf-plan-adr/scripts/contracts.py resume specs/<feature>` first.
If `specs/<feature>/decisions.json` does not exist, run `/wf-plan-adr` before implementing.
