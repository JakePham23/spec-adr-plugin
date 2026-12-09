---
name: adr-arena
description: "Run a controlled multi-candidate ADR architecture arena (independent fan-out, optional rebuttal, blind cross-judge) and synthesize the winner into decisions.json."
---

# ADR Arena

Use when a Domain 1 decision has >=2 viable architectural shapes and guessing upfront is risky.

## Phase 1: Frame
1. State the `question` and grounding paths (`spec.md`, `decisions.json`).
2. Define 3–6 concrete `rubric` criteria (e.g., `simplicity`, `verifiability`, `cost`, `latency`). **Keep the rubric hidden from candidates.**
3. Choose N = 2–4 candidates.

## Phase 2: Execute Arena
- **Default (`run_workflow`):**
  Call `run_workflow` with `ScriptPath: "~/.gemini/config/plugins/wf-plan-adr/workflows/adr_arena.py"` and `Args`:
  ```json
  {
    "feature_dir": "<abs_path>/specs/<feature>",
    "question": "<question>",
    "rubric": ["simplicity", "verifiability", "cost"],
    "candidates": 3,
    "rebuttal": false,
    "candidate_type": "adr-candidate",
    "judge_type": "adr-judge",
    "candidate_model": "<candidate model>",
    "judge_model": "<a different model>"
  }
  ```
  The workflow refuses `judge_model` equal to `candidate_model` or `inherit`. Candidates and the judge have read tools only and return JSON; the workflow validates each object against its schema, writes `cand-n/candidate.json` only after all candidates returned (so none can read a peer), shuffles candidate order for the judge, and writes `judge.json` and `result.json`.
- **Fallback (`invoke_subagent`):** Spawn N parallel `adr-candidate` subagents with `templates/prompts/candidate.md`, collect all their JSON, and only then write `arena/<run_id>/cand-n/candidate.json`; spawn 1 readonly `adr-judge` (different model) with `templates/prompts/judge.md` and write its JSON to `judge.json`. Run `contracts.py render` afterwards.
- **Debate / Critique only:** Use `/swarm` or Claude Code Agent Team (interactive) only for the rebuttal/critique round after independent `candidate.json` files exist.

## Phase 3: Pick, Graft & Record
1. Read `arena/<run_id>/judge.json` and each `candidate.json` end-to-end.
2. If candidates **converge**, ship the consensus shape. If they **wildly diverge**, reframe `question`/`rubric` and re-run—do not average.
3. Pick the base by rubric scores, graft 1–2 strong ideas from other candidates, write into `decisions.json` (`status: "proposed"`), then run `contracts.py render` and `contracts.py checkpoint`.
