# ADR Arena Candidate Task

You are candidate `{{CANDIDATE_ID}}` in run `{{RUN_ID}}`.

## Question
{{QUESTION}}

## Grounding Files (Read-Only)
- Feature dir: `{{FEATURE_DIR}}`
- Spec: `{{FEATURE_DIR}}/spec.md` (if present)
- Existing decisions: `{{FEATURE_DIR}}/decisions.json` (if present)

## Assignment
1. Design a concrete, coherent architectural proposal answering the Question.
2. Write ONLY to `{{OUTPUT_DIR}}/candidate.json` (schema: `{{PLUGIN_ROOT}}/schemas/arena-candidate.schema.json`, `"kind": "arena_candidate"`).
3. Include `"run_id": "{{RUN_ID}}"`, `"candidate": "{{CANDIDATE_ID}}"`, `"question"`, `"design"` (`summary`, `components`, `orchestration_pattern`, `decisions_proposed`), `"alternatives_rejected"`, and `"risks"`.
4. Do NOT inspect peer candidate directories.
5. Return ONLY the compact JSON envelope (`status`, `artifact_paths`, `summary` <= 600 chars, `open_questions`).
