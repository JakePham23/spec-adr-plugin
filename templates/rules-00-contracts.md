---
trigger: always_on
---
# Feature Contract Enforcement

Applies when `specs/*/decisions.json` exists in this workspace:

1. **Source of truth:** `constitution.md > decisions.json (+ adr/*) > spec.md > plan.md > tasks.md`.
2. **Resume first:** At session start, after `/compact`, or after a model switch, run `contracts.py resume specs/<feature>`.
3. **Checkpoint often:** Run `contracts.py checkpoint` after every completed or blocked task.
4. **No silent architecture drift:** Never bypass `negative_scope` or approved ADRs. If a change is required, return `needs_adr_amend` and stop for human approval.
5. **No cheating gates:** Never edit or delete tests or `fitness.json` checks to make a run pass.
6. **JSON is source of truth:** Edit contract JSON and run `contracts.py render`; never hand-edit generated Markdown.
7. **Locked run:** After `contracts.py freeze`, stay on the agents and models in `lock.json` and checkpoint with `--agent <name> --model <locked model>`. Changes need an approved ADR and `contracts.py freeze --amend ADR-###`.
