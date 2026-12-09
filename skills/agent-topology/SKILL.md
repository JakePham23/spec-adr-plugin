---
name: agent-topology
description: "Choose between inline, subagent, run_workflow, adr-arena, /swarm and Claude Code agent team, and enforce subagent contracts (brief, envelope, owns, readonly, judge). Use before delegating any multi-agent work."
---

# Agent Topology & Enforcement Guide

Pick the simplest execution mode that satisfies the task, and enforce hard boundaries on every delegated agent.

## 1. Decision Table

| Mode | Communication shape | Use when | Do not use when | Enforcement hook |
|---|---|---|---|---|
| **Inline main agent** | Single thread | 1–3 files; needs full chat history | Heavy exploration or parallel slices | Main context hygiene + `/compact` |
| **`invoke_subagent`** | Hub-and-spoke (no peer talk) | One scoped job needing isolated context, narrower tools, or another tier | Agents must debate or coordinate live | `contracts.py brief --role` + envelope schema |
| **`run_workflow`** | Code-orchestrated fan-out / pipeline | N independent items or fixed pipeline; strict JSON output | Open-ended peer negotiation | `finish` tool schema + `parallel`/`pipeline` |
| **`adr-arena`** | Independent -> blind judge -> optional rebuttal | Same task, competing designs; avoiding single-attempt lock-in | Trivial or single-path tasks | `workflows/adr_arena.py` + `adr-judge` |
| **`/swarm`** (Antigravity) | Shared message board | Long parallel editing slices that must coordinate; `workspace: share/branch` | Turn 1 before contract freeze | Disjoint `owns` + `contracts.py validate` |
| **Claude Code Agent Team** | Peers sharing messages + task list (experimental, interactive only) | Agents must exchange or critique each other directly | Headless / automated CI runs | Bounded rounds + moderator/judge + shared `state.json` |

## 2. Decision Flow

1. **Needs chat history?** -> Keep **inline** on main agent.
2. **One isolated job?** -> **`invoke_subagent`**.
3. **Many independent items or fixed pipeline with strict schema?** -> **`run_workflow`**.
4. **Competing designs for the same problem?** -> **`adr-arena`**.
5. **Peers must negotiate or hand off mid-task?** -> **`/swarm`** (Antigravity) or **Claude Code Agent Team** (interactive), **only after** each peer has an independent draft.

> **Creating a new AI agent, writable subagent team, or `/swarm`?** Run [agent-design-adp/SKILL.md](../agent-design-adp/SKILL.md) first to lock AJR (*minimal justified autonomy*) and ADP (*authority, memory, handback*).

## 3. Enforcing Subagents

1. **Briefs:** Generate via `contracts.py brief <feature_dir> --role <name>` (<= 4KB; file paths only, never pasted prose).
2. **Envelope:** Every subagent/workflow agent returns ONLY `{status, artifact_paths, summary (<=600 chars), open_questions}`. Full artifacts stay on disk.
3. **Disjoint ownership:** Writers receive non-overlapping `owns` globs and explicit `forbidden` paths, enforced by `contracts.py validate`.
4. **Readonly reviewers & judges:** Use `adr-judge` and `contract-auditor`: read tools only (no write, no shell, no inherited MCP). They return JSON; the workflow or orchestrator validates and writes it. The auditor reads the bundle from `contracts.py audit-prep`.
5. **Blind cross-judge:** Judge runs on a different model/tier than candidates (`adr_arena.py` refuses equal models), sees candidates in shuffled order, and scores strictly by path label (`cand-1`, `cand-2`), ignoring prose length.
6. **Locked roster:** After `contracts.py freeze`, delegate only to agents in `lock.json` on their locked model, and checkpoint as `--agent <name> --model <locked model>`.
7. **Retries & drift:** Max 2 schema retries -> mark blocker. Run `contract-auditor` after each phase to diff code vs `decisions.json`. Never paste raw logs into main.

## 4. Debate / Negotiation Protocol (Swarm & Agent Team)

1. **Independent drafts first (anti-anchoring):** Every participant writes its own proposal to `arena/<run_id>/cand-<n>/` before seeing peer outputs.
2. **Bounded rounds:** Default 1 rebuttal round, hard cap 2 rounds (`>90%` of resolvable conflicts in QUARE converge by Round 2).
3. **Structured artifacts & conflict registry:** Pre-filter conflicts (redundant vs. resource-bound vs. logical incompatibility) into JSON files in `arena/<run_id>/`; keep negotiation metadata separate from canonical `decisions.json` edits.
4. **Judge/moderator termination & escalation:** A readonly judge (from a different model family/tier) or coordinator decides convergence/winner; unresolved trade-offs escalate with rationale to Human Gate 1 instead of being silently dropped.
5. **Durable state:** Shared task list maps to `state.json` + `tasks.md`; run `contracts.py checkpoint` after each round.
6. **Team contract:** Declare the team in `team-<name>.json` (members, judge, rounds, conflict registry); see [agent-design-adp](../agent-design-adp/SKILL.md).

## 5. Anti-Patterns

- Launching `/swarm` on Turn 1 before `decisions.json` is frozen.
- Letting agents debate before independent generation (groupthink/anchoring).
- Unbounded negotiation rounds without a judge or stop condition.
- Overlapping writable `owns` globs between parallel writers.
- Returning full documents or raw test logs into the main conversation context.

## 6. Evidence from arXiv 2603.11890

QUARE (*Quality-Aware Requirements Analysis through Multi-Agent Dialectical Negotiation*, `arXiv:2603.11890v2`) supports these design choices:
- **Parallel independent generation before critique (Sec. III-B, V-A):** Running orthogonal quality agents in parallel without dialogue first, then mediating critique, increased worst-case axis coverage (`MAC = 6.7` vs. 4.6/5.1) and surfaced 3.2x more conflicts than MARE.
- **Cap negotiation at 1–2 rounds (Sec. IV-B, V-B1):** Over 90% of resolvable conflicts converged by Round 2, while a 3-round round-robin loop averaged 16.5 steps; keeping `adr-arena` to 1 rebuttal round avoids that overhead.
- **Separate conflict/negotiation trace from canonical edits (Sec. III-B, III-C, V-E):** Maintaining an auditable conflict registry and deferring canonical restructuring preserves intent, whereas late harmonization caused ~5.1% semantic drift (`100% -> 94.9%`).
- **Heterogeneous models + deterministic gates (Sec. V-C2, VI-C, VII-A, VII-C):** The authors report single-model homogeneity weakens viewpoint diversity and uncalibrated LLM judges (`75%` blind relabel agreement) inflate feasibility gaps—justifying cross-model judging paired with `run_fitness.py`.
- **Escalate unresolved trade-offs instead of dropping them (Sec. V-B1, VI-B):** Only `25.0%` of deep conflicts resolved in Phase 2; surfacing unresolved conflicts with rationale to the judge or human gate prevents silent compromises.
