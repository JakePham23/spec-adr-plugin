# Contract Checklist: [FEATURE NAME]

## Pre-Freeze (Human Gate 1)
- [ ] `clarifications.json` has `ready_for_adr: true`
- [ ] `decisions.json` covers Domain 1 (`boundary`, `orchestration`, `runtime`)
- [ ] `fitness.json` maps every ADR to at least one `FIT-##` check
- [ ] `contracts.py validate` exits 0 and `mindmap/decisions.html` reviewed

## Pre-Merge (Human Gate 2)
- [ ] All `tasks.md` items complete and traced (`contracts.py trace`)
- [ ] `run_fitness.py` exits 0
- [ ] `contract-auditor` review verdict is `pass`
- [ ] Real runtime E2E verification executed and recorded
