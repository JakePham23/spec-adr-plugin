# WF Plan ADR (`wf-plan-adr`)

Plugin providing Domain 1 ADR contracts (`boundary`, `topology`, `orchestration`, `hitl`, `runtime`), a multi-candidate ADR Arena, a spec-kit bridge, durable execution state (`state.json` + `journal.jsonl`), dual JSON + Markdown rendering, fitness checks, mindmap visualization, and XLSX/draw.io layout extraction.

## Layout
- `plugin.json`, `mcp_config.json`, `rules/AGENTS.md`
- `agents/`: `adr-candidate.md`, `adr-judge.md`, `contract-auditor.md`
- `skills/wf-plan-adr/` (+ `references/domain1-checklist.md`, `durability-and-context.md`, `eval-and-guardrails.md`)
- `skills/spec-grill/` (standalone branch-by-branch interview -> `clarifications.json` + `spec.md`)
- `skills/spec-bridge/` (standalone Spec-Driven workflow + `.specify/` auto-bridge)
- `skills/adr-arena/`
- `skills/agent-topology/`
- `skills/agent-design-adp/` (AJR `ajr.json` + ADP `adp.json` agent specification)
- `schemas/*.schema.json` (including `clarifications.schema.json`, `ajr.schema.json`, `adp.schema.json`)
- `scripts/`: `contracts.py` (`init`, `doctor`, `validate`, `render`, `trace`, `checkpoint`, `resume`, `brief`, `mindmap-md`), `run_fitness.py`, `mindmap_render.py`, `office_layout.py`
- `workflows/adr_arena.py`
- `templates/` (`spec-kit/*`, `project-AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `rules-00-contracts.md`, `constitution-addendum.md`, `adr-template.md`, `prompts/`, `examples/`)
- `assets/mindmap-template.html` (generated from `genoffice/packages/ui/src/mindmap/mindmapTemplate.ts`; requires network at view time for CDN assets: markmap-lib, d3, KaTeX)

## Quickstart (Standalone)
```bash
P=~/.gemini/config/plugins/wf-plan-adr
python3 "$P/scripts/contracts.py" doctor --json
python3 "$P/scripts/contracts.py" init specs/001-demo --with-project-files
python3 "$P/scripts/contracts.py" validate specs/001-demo
python3 "$P/scripts/contracts.py" mindmap-md specs/001-demo
python3 "$P/scripts/mindmap_render.py" specs/001-demo/mindmap/decisions.md specs/001-demo/mindmap/decisions.html
python3 "$P/scripts/run_fitness.py" specs/001-demo
python3 "$P/scripts/contracts.py" checkpoint specs/001-demo --phase freeze --step gate-1 --status done --note "Frozen contracts" --next "/plan"
python3 "$P/scripts/contracts.py" resume specs/001-demo
```

## Standalone Install / Portability
Copy this directory to `~/.gemini/config/plugins/wf-plan-adr/` (or `.agents/plugins/wf-plan-adr/` in a project) and run `python3 scripts/contracts.py doctor --json`. Zero external `spec-kit` or Python third-party packages required (Python 3.10+ stdlib only). If using optional `genoffice` MCP, copy `mcp_config.example.json` to `mcp_config.json` and set `<path-to-genoffice>`.

## Optional `aider-okf` MCP
`aider-okf` requires its own Python virtualenv (`aider-chat`, `mcp`, etc.), so it is not pre-registered in `mcp_config.json`. To enable it in your global or project `mcp_config.json`:
```json
{
  "mcpServers": {
    "okf-local": {
      "command": "/path/to/your/venv/bin/python3",
      "args": ["<path-to-aider-okf>/aider_okf.py"]
    }
  }
}
```

## Follow-ups (Out of Scope for v0.1.0)
- Upstream `sheet read --visuals` into `genoffice` CLI/MCP so XLSX shapes/anchors come directly from `genoffice`.
- Extend `office_layout.py` for DOCX floating anchors (`wp:anchor`) and PPTX group transforms (currently delegated to `genoffice docs/slides read`).
- Extract a shared mindmap package for both `genoffice` and `QuestionHub`.
