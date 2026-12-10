# Durable Execution & Context Hygiene

Grounded in `ccdv-p` (`1-2`, `1-4`, `8-1..8-3`) and `ccar-f` (`1-7`, `3-1`, `3-3`, `5-1`, `5-4`).

## 1. Four Durability Pillars -> Plugin Commands

| Pillar | What it solves | Command / Artifact |
|---|---|---|
| **Session persistence** | Keep transcript/progress outside ephemeral containers (`SessionStore`, Git, JSON) | `specs/<f>/state.json` + `journal.jsonl` |
| **Checkpointing** | Save atomic milestones per task/phase | `contracts.py checkpoint specs/<f> --phase P --step S --status done --note "..."` |
| **Resumability** | Recover after interruption, restart, `/compact`, or mid-run model switch | `contracts.py resume specs/<f> --model <current>` |
| **Memory architecture** | Separate short-term vs durable knowledge (`case facts` vs summary; `read_only` decision files) | Working = brief; Episodic = `journal.jsonl`; Semantic = `decisions.json` + `adr/*`; Procedural = `SKILL.md` + project `AGENTS.md` (imported by `CLAUDE.md`) |

## 2. Three Failure Scenarios (`ccdv-p` `1-2`, `ccar-f` `1-7`)
1. **Interruption:** Run `contracts.py resume specs/<f>`, inspect `last_step` and `next_action`, continue from next pending task. Never rely on increasing container timeout or compaction to preserve progress.
2. **Restart / `/compact` / Fork:** For narrow file changes -> `--resume <name>` + report changed files. For exploring 2 directions -> `fork_session`. If output/cache is corrupted -> start a fresh session with `resume` summary (`<=4KB`).
3. **Model version change:** Pass `--model <new>` to `resume`. When `MODEL CHANGED` is reported, save conventions first, then run `run_fitness.py` + `contract-auditor` before continuing.

## 3. Context Budget & Prompt Caching Rules (`ccar-p` `2-4..2-6`, `ccdv-p` `1-4`, `ccar-f` `3-1..3-3`)
- Subagent briefs (`contracts.py brief`) MUST stay `<= 4096` bytes and pass file paths, never pasted prose.
- Subagent returns MUST use the JSON envelope (`summary <= 600` chars); full outputs live in `arena/`, `reviews/`, `reports/`.
- Keep static prefix stable at the top (`tools -> system -> messages`); never inject timestamps or dynamic state before cache breakpoints (`cache_read=0` trap).
- Use `defer_loading` / tool search when tool count grows large (`>= 60` tools); use context editing / pruning rather than blindly increasing context window (`context rot` trap).
- Keep `CLAUDE.md` / `AGENTS.md` lean at repo root; put path-scoped constraints in `.claude/rules/` (with `paths`) or `.agents/rules/`.

## 4. Parallel & Unattended Coding Agents (`ccdv-p` `8-1..8-3`)
- **Worktree isolation:** Parallel writers MUST own disjoint `owns` globs and work in isolated worktrees; merge base into branch before resolving conflicts.
- **Unattended runs (`/goal`, CI `claude -p`):** Must specify `--permission-mode dontAsk --allowedTools ...` (never `default` mode in CI, which silently denies edits with exit 0; never `bypassPermissions` expecting `allowedTools` to block).
- **No false-green exits:** Verify actual test counts (catch `.skip` or empty suites) and run `run_fitness.py` + `contract-auditor` after each phase.
