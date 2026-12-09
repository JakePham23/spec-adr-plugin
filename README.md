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
- `schemas/*.schema.json` (including `clarifications.schema.json`, `ajr.schema.json`, `adp.schema.json`, `team.schema.json`) and `schemas/tool-capabilities.json` (tool names per provider -> read / write / shell)
- `scripts/`: `contracts.py` (`init`, `doctor`, `validate`, `render`, `trace`, `freeze`, `checkpoint`, `resume`, `brief`, `audit-prep`, `mindmap-md`), `run_fitness.py`, `mindmap_render.py`, `office_layout.py`
- `workflows/adr_arena.py`
- `templates/` (`spec-kit/*`, `project-AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `rules-00-contracts.md`, `constitution-addendum.md`, `adr-template.md`, `prompts/`, `examples/`)
- `assets/mindmap-template.html` (generated from `genoffice/packages/ui/src/mindmap/mindmapTemplate.ts`; requires network at view time for CDN assets: markmap-lib, d3, KaTeX)

## Quickstart (Standalone)
```bash
P=~/.gemini/config/plugins/wf-plan-adr
python3 "$P/scripts/contracts.py" doctor --json
python3 "$P/scripts/contracts.py" init specs/001-demo --with-project-files
python3 "$P/scripts/contracts.py" validate specs/001-demo
python3 "$P/scripts/contracts.py" mindmap-md specs/001-demo [--mode human|tech]
python3 "$P/scripts/mindmap_render.py" specs/001-demo/mindmap/decisions.md specs/001-demo/mindmap/decisions.html
python3 "$P/scripts/run_fitness.py" specs/001-demo
python3 "$P/scripts/contracts.py" freeze specs/001-demo --approved-by <human> --model <orchestrator-model> [--provider <p>]
python3 "$P/scripts/contracts.py" checkpoint specs/001-demo --phase implement --step T001 --status done --note "..." --agent billing-worker --model <locked-model>
python3 "$P/scripts/contracts.py" resume specs/001-demo --model <current-model>
```

## Locked feature runs (spec-driven, provider-neutral)
- **Agent contracts.** `validate` cross-checks `ajr*.json`, `adp*.json`, `team-*.json` and `subagents.json`: authority tier within the AJR's minimal autonomy and equal to the roster; `model_pin` equal to the roster model; ADP `writes` inside roster `owns`; named approver; `adr_ref` exists; the autonomy ladder (every simpler approach rejected); one AJR+ADP pair per writer and team member once there are >=2 writers or a team; team judge off the members' models, peers inside the team, rounds within the team cap.
- **Agent roles.** Each roster `type` (or `agent_file`) must resolve to a definition in the plugin `agents/`, the repo's `.agents/`, `.claude/`, `.gemini/`, `.codex/` or `.opencode/` agent folder, or global `~/.gemini/config/agents`, `~/.claude/agents`, `~/.agents/agents`. `readonly` agents need a tool allowlist with no write or shell tool; a model in the file must equal the roster model. Tool names of any provider are mapped in `schemas/tool-capabilities.json`. Use `audit-prep --repo <worktree>` when code lives in a separate worktree.
- **Lock.** `freeze` (Human Gate 1) refuses proposed ADRs and validate errors, then writes `lock.json`: contract hashes, the orchestrator's provider/model, and every agent's provider, model, tools and definition hash. Afterwards `validate` reports `lock drift`, post-freeze phases need the lock, and `checkpoint` refuses a model, provider or agent not in it. `freeze --amend ADR-###` re-locks after an approved ADR, keeps the old lock in `lock-history.jsonl`, and blocks task checkpoints until re-verification (`run_fitness.py`, `audit-prep` + auditor review `pass`, `checkpoint --step reverify`).
- **Tasks.** `T### [ADR-###] @agent ...`: owner required with >=2 writers; backticked paths may not hit another writer's `owns` or the owner's `forbidden`; `trace` lists owners per ADR.
- **Readonly agents.** `adr-candidate`, `adr-judge` and `contract-auditor` have read tools only and return JSON; the arena workflow and the orchestrator validate and write it. The arena refuses a judge on the candidates' model.
- **Limits.** The lock is checked by these scripts when they run; nothing stops an agent that never calls them. Enforcing `owns` on each write needs a provider hook, which this plugin does not ship.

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
