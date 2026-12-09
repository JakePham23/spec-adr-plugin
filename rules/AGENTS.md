# WF Plan ADR Contracts

Applies only when the repo contains `specs/*/decisions.json`.

- **Source of truth (highest to lowest):** `.specify/memory/constitution.md` > `specs/<f>/decisions.json` (+ `adr/*`) > `spec.md` > `plan.md` > `tasks.md`.
- **Session start / after `/compact` / model switch:** Run `python3 ~/.gemini/config/plugins/wf-plan-adr/scripts/contracts.py resume specs/<f>` before coding.
- **Checkpointing:** Run `contracts.py checkpoint` after every completed or blocked task/phase so `state.json` and `journal.jsonl` stay current.
- **Hard gates:** Never edit or delete tests or `fitness.json` checks to force a pass.
- **ADR amendments:** If a task requires violating an approved ADR or `negative_scope`, return `needs_adr_amend` and stop for human approval.
- **Dual-output rule:** JSON is the source of truth; contract Markdown is generated via `contracts.py render`. Edit JSON, then run `render`—never hand-edit generated `.md` files.
