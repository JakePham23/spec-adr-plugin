# Contract Audit Review Task

Feature dir: `{{FEATURE_DIR}}`
Audit input: `{{AUDIT_INPUT}}` (written by `contracts.py audit-prep`)

## Steps
1. Read `{{AUDIT_INPUT}}`: validate result, trace matrix, fitness report and the git diff since the freeze.
2. Read `{{FEATURE_DIR}}/decisions.json` (`constraints`, `negative_scope`), `{{FEATURE_DIR}}/lock.json` (locked agents and models) and `{{FEATURE_DIR}}/subagents.json` (`owns`, `forbidden`), plus `tasks.md` (`@owner`).
3. Check the diff against them. Any validate error, lock drift or failing fitness check means `verdict: "fail"`.
4. Do not write files. Return ONLY the review JSON object matching `{{PLUGIN_ROOT}}/schemas/review.schema.json` (`"kind": "review"`); the orchestrator writes it to the `review_output` path `audit-prep` printed.
