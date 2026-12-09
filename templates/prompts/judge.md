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
3. Do not write files. Return ONLY the full judge JSON object matching `{{PLUGIN_ROOT}}/schemas/arena-judge.schema.json` (`"kind": "arena_judge"`), with `recommended_base` set to one candidate label, plus `graft_suggestions` and `verdict`. The workflow validates it and writes `judge.json`.
4. The candidate list order is shuffled; it carries no ranking. If the evidence does not separate two candidates, say so in `verdict` instead of guessing.
