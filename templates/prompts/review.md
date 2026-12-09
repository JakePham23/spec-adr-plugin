# Contract Audit Review Task

Feature dir: `{{FEATURE_DIR}}`
Output path: `{{OUTPUT_PATH}}`

## Steps
1. Run `python3 {{PLUGIN_ROOT}}/scripts/contracts.py validate {{FEATURE_DIR}}` and `trace {{FEATURE_DIR}}`.
2. Run `python3 {{PLUGIN_ROOT}}/scripts/run_fitness.py {{FEATURE_DIR}}`.
3. Inspect `git diff` against `{{FEATURE_DIR}}/decisions.json` (`constraints`, `negative_scope`) and `subagents.json` (`owns`, `forbidden`).
4. Write `{{OUTPUT_PATH}}` matching `{{PLUGIN_ROOT}}/schemas/review.schema.json` (`"kind": "review"`).
5. Return ONLY the compact JSON envelope (`status`, `artifact_paths`, `summary` <= 600 chars, `open_questions`).
