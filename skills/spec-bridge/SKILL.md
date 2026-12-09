---
name: spec-bridge
description: "Standalone Spec-Driven Development workflow (constitution, specify, plan, tasks, analyze, implement) bundled inside wf-plan-adr. Works with zero external spec-kit install, or auto-bridges .specify/ when present."
---

# Spec Bridge (Standalone Spec-Driven Handoff)

Run the full Spec-Driven Development lifecycle inside `wf-plan-adr` with **zero external `spec-kit` / `specify-cli` dependency**, while auto-bridging `.specify/` if the repo already has one.

## Mode Detection
Let `P = ~/.gemini/config/plugins/wf-plan-adr`.
- **Standalone mode (default when `.specify/` is absent):**
  Run `python3 "$P/scripts/contracts.py" init specs/<NNN-feature> --with-project-files` to scaffold `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.agents/rules/00-contracts.md`, `.specify/memory/constitution.md`, and `specs/<NNN-feature>/` (`spec.md`, `plan.md`, `tasks.md`, `checklist.md`, `prompts/implement.md`, starter JSON contracts).
- **Existing `.specify/` mode:**
  Keep existing `.specify/memory/constitution.md` (append `templates/constitution-addendum.md` if ADR governance is missing) and run `contracts.py init specs/<NNN-feature>` (without `--with-project-files`) so existing repo files are untouched.

## Lifecycle Steps (Post-Freeze / Human Gate 1)
These phases need `specs/<f>/lock.json` (`contracts.py freeze`); `checkpoint` refuses `plan`, `tasks`, `analyze`, `implement`, `verify` and `done` without it.

1. **Plan (`plan.md`):** Fill `templates/spec-kit/plan-template.md` from `decisions.json` (Runtime, Surface, Orchestration, Topology) and `spec.md`. Every component MUST cite an approved `ADR-###`.
2. **Tasks (`tasks.md`):** Break work into `- [ ] T### [P?] [ADR-###] @<agent> ...` (or `[NO-ADR]` for pure chores). `@<agent>` names the roster owner and is required once the roster has >=2 writers; paths in backticks must not be another writer's `owns` or the owner's `forbidden`.
3. **Analyze (Zero-CRITICAL Gate):**
   ```bash
   python3 "$P/scripts/contracts.py" validate specs/<f>
   python3 "$P/scripts/contracts.py" trace specs/<f>
   ```
   Fix any missing `[ADR-###]` tag, missing `@owner`, missing `FIT-##`, overlapping writer `owns`, AJR/ADP/roster mismatch, `lock drift`, or stale Markdown before coding.
4. **Implement:** Hand off to `specs/<f>/prompts/implement.md`, running `contracts.py checkpoint` and `run_fitness.py` after every task.
