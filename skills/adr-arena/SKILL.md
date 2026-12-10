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
`scripts/arena.py` does every deterministic step; you spawn the agents with the **Agent** tool. Candidates and the judge have read tools only (`Read`, `Grep`, `Glob`) and return JSON; you write that JSON to the `raw_output` paths the script prints, and the script validates it and writes the real files.

1. **Prepare:**
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/arena.py" prepare specs/<f> \
     --question "<question>" --rubric "simplicity,verifiability,cost" \
     --candidates 3 --candidate-model sonnet --judge-model opus [--rebuttal]
   ```
   It refuses a judge model equal to the candidate model or `inherit`, and prints one `spawn` entry per candidate.
2. **Fan out:** In **one message**, call the Agent tool once per `spawn` entry: `subagent_type: "wf-plan-adr:adr-candidate"`, `model: <candidate_model>`, prompt = the content of its `prompt` file. Wait until **all** have returned, then write each returned JSON object to its `raw_output` path (never earlier, so no candidate can read a peer).
3. **Collect:** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/arena.py" candidates <run_dir>` validates each object against `arena-candidate.schema.json`, writes `cand-n/candidate.json`, needs >=2 valid candidates, and writes a judge prompt with the candidates in shuffled order.
4. **Rebuttal (only with `--rebuttal`, max 1 round):** spawn the `rebuttal_spawn` entries the same way (one message, candidate model), write their JSON to `raw_output`, then run `arena.py rebuttals <run_dir>`.
5. **Judge:** call the Agent tool once with `subagent_type: "wf-plan-adr:adr-judge"`, `model: <judge_model>`, prompt = the content of `prompts/judge.md`. Write its JSON to `raw/judge.json` and run `arena.py judge <run_dir>`; it checks the schema and `recommended_base`, then writes and renders `judge.json` and `result.json`.

On a schema failure, re-spawn that one agent at most twice with the error; after that leave it as a dropout.

- **Debate / Critique only:** Use a Claude Code agent team (interactive) only for a critique round after independent `candidate.json` files exist.

## Phase 3: Pick, Graft & Record
1. Read `arena/<run_id>/judge.json` and each `candidate.json` end-to-end.
2. If candidates **converge**, ship the consensus shape. If they **wildly diverge**, reframe `question`/`rubric` and re-run—do not average.
3. Pick the base by rubric scores, graft 1–2 strong ideas from other candidates, write into `decisions.json` (`status: "proposed"`), then run `contracts.py render` and `contracts.py checkpoint`.
