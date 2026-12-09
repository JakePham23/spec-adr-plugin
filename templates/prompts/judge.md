# ADR Arena Judge Task

You are the readonly cross-judge for run `{{RUN_ID}}`.

## Question
{{QUESTION}}

## Rubric (Score 1–5 per criterion with concrete evidence)
{{RUBRIC_LIST}}

## Candidate Files to Evaluate (Judge strictly by label, blind to model)
{{CANDIDATE_PATHS}}

## Assignment
1. Read every candidate file listed above end-to-end.
2. Score each candidate on every rubric criterion (1–5) with specific evidence from its `candidate.json`.
3. Write `{{OUTPUT_PATH}}` matching `{{PLUGIN_ROOT}}/schemas/arena-judge.schema.json` (`"kind": "arena_judge"`), naming `recommended_base`, `graft_suggestions`, and `verdict`.
4. Return ONLY the compact JSON envelope (`status`, `artifact_paths`, `summary` <= 600 chars, `open_questions`).
