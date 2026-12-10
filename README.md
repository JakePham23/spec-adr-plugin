# WF Plan ADR (`wf-plan-adr`)

Plugin providing Domain 1 ADR contracts (`boundary`, `topology`, `orchestration`, `hitl`, `runtime`), a multi-candidate ADR Arena, a spec-kit bridge, durable execution state (`state.json` + `journal.jsonl`), dual JSON + Markdown rendering, fitness checks, mindmap visualization, and XLSX/draw.io layout extraction.

## Layout
- `.claude-plugin/plugin.json` (Claude Code manifest)
- `agents/`: `adr-candidate.md` (sonnet), `adr-judge.md` (opus), `contract-auditor.md` (opus): read tools only (`Read`, `Grep`, `Glob`)
- `skills/wf-plan-adr/` (+ `references/domain1-checklist.md`, `durability-and-context.md`, `eval-and-guardrails.md`)
- `skills/spec-grill/` (standalone branch-by-branch interview with `AskUserQuestion` -> `clarifications.json` + `spec.md`)
- `skills/spec-bridge/` (standalone Spec-Driven workflow + `.specify/` auto-bridge)
- `skills/adr-arena/`
- `skills/agent-topology/`
- `skills/agent-design-adp/` (AJR `ajr.json` + ADP `adp.json` agent specification)
- `schemas/*.schema.json` (including `clarifications.schema.json`, `ajr.schema.json`, `adp.schema.json`, `team.schema.json`) and `schemas/tool-capabilities.json` (tool names per provider -> read / write / shell)
- `scripts/`: `contracts.py` (`init`, `doctor`, `validate`, `render`, `trace`, `freeze`, `checkpoint`, `resume`, `brief`, `audit-prep`, `mindmap-md`), `arena.py` (`prepare`, `candidates`, `rebuttals`, `judge`), `run_fitness.py`, `mindmap_render.py`, `office_layout.py`
- `templates/` (`spec-kit/*`, `project-AGENTS.md`, `CLAUDE.md`, `rules-00-contracts.md`, `constitution-addendum.md`, `adr-template.md`, `prompts/`, `examples/`)
- `assets/mindmap-template.html` (generated from `genoffice/packages/ui/src/mindmap/mindmapTemplate.ts`; requires network at view time for CDN assets: markmap-lib, d3, KaTeX)

## Install (Claude Code)
This repository is its own marketplace (`.claude-plugin/marketplace.json`, name `spec-adr`):
```text
/plugin marketplace add JakePham23/spec-adr-plugin
/plugin install wf-plan-adr@spec-adr
```
Until `feat/claude-code` is merged into `main`, add the branch: `/plugin marketplace add https://github.com/JakePham23/spec-adr-plugin.git#feat/claude-code`.
For a local try-out without a marketplace: `claude --plugin-dir <path-to-this-repo>`.
Requires Python 3.10+ (stdlib only) on `PATH` as `python3` (on Windows use `python` or `py -3` in the commands below).

Skills are invoked as `/wf-plan-adr:wf-plan-adr`, `/wf-plan-adr:spec-grill`, `/wf-plan-adr:adr-arena`, `/wf-plan-adr:agent-topology`, `/wf-plan-adr:agent-design-adp` and `/wf-plan-adr:spec-bridge`, or by asking, for example "Run wf-plan-adr for feature X", "Grill my requirements for feature X", "Run adr-arena on orchestration options", "Resume feature X". Agents are `wf-plan-adr:adr-candidate`, `wf-plan-adr:adr-judge` and `wf-plan-adr:contract-auditor`.

## Quickstart (scripts)
Inside skills the plugin path is `${CLAUDE_PLUGIN_ROOT}`; from a shell, set `P` to the installed plugin folder.
```bash
python3 "$P/scripts/contracts.py" doctor --json
python3 "$P/scripts/contracts.py" init specs/001-demo --with-project-files
python3 "$P/scripts/contracts.py" validate specs/001-demo
python3 "$P/scripts/contracts.py" mindmap-md specs/001-demo
python3 "$P/scripts/mindmap_render.py" specs/001-demo/mindmap/decisions.md specs/001-demo/mindmap/decisions.html
python3 "$P/scripts/run_fitness.py" specs/001-demo
python3 "$P/scripts/contracts.py" freeze specs/001-demo --approved-by <human> --model <orchestrator-model> [--provider anthropic]
python3 "$P/scripts/contracts.py" checkpoint specs/001-demo --phase implement --step T001 --status done --note "..." --agent billing-worker --model <locked-model>
python3 "$P/scripts/contracts.py" resume specs/001-demo --model <current-model>
```
`init --with-project-files` writes `AGENTS.md`, `CLAUDE.md` (`@AGENTS.md`), `.agents/rules/00-contracts.md` and `.specify/memory/constitution.md`. `AGENTS.md` holds the absolute plugin path at init time; Claude Code keeps each plugin version in its own cache folder, so re-run `init --with-project-files --force` (or fix the path) after a plugin update.

## Locked feature runs (spec-driven, provider-neutral)
- **Agent contracts.** `validate` cross-checks `ajr*.json`, `adp*.json`, `team-*.json` and `subagents.json`: authority tier within the AJR's minimal autonomy and equal to the roster; `model_pin` equal to the roster model; ADP `writes` inside roster `owns`; named approver; `adr_ref` exists; the autonomy ladder (every simpler approach rejected); one AJR+ADP pair per writer and team member once there are >=2 writers or a team; team judge off the members' models, peers inside the team, rounds within the team cap.
- **Agent roles.** Each roster `type` (or `agent_file`) must resolve to a definition in the plugin `agents/` or the repo's `.agents/`, `.claude/`, `.gemini/`, `.codex/` or `.opencode/` agent folder. `readonly` agents need a tool allowlist with no write or shell tool; a model in the file must equal the roster model. Tool names of any provider are mapped in `schemas/tool-capabilities.json`.
- **Lock.** `freeze` (Human Gate 1) refuses proposed ADRs and validate errors, then writes `lock.json`: contract hashes, the orchestrator's provider/model, and every agent's provider, model, tools and definition hash. Afterwards `validate` reports `lock drift`, post-freeze phases need the lock, and `checkpoint` refuses a model, provider or agent not in it. `freeze --amend ADR-###` re-locks after an approved ADR, keeps the old lock in `lock-history.jsonl`, and blocks task checkpoints until re-verification (`run_fitness.py`, `audit-prep` + auditor review `pass`, `checkpoint --step reverify`).
- **Tasks.** `T### [ADR-###] @agent ...`: owner required with >=2 writers; backticked paths may not hit another writer's `owns` or the owner's `forbidden`; `trace` lists owners per ADR.
- **Readonly agents.** `adr-candidate`, `adr-judge` and `contract-auditor` have read tools only and return JSON; `arena.py` and the orchestrator validate and write it. The arena refuses a judge on the candidates' model.
- **Limits.** The lock is checked by these scripts when they run; nothing stops an agent that never calls them. Enforcing `owns` on each write needs a provider hook, which this plugin does not ship.

## Optional MCP servers
The plugin ships no MCP server. `mcp_config.example.json` shows the optional `genoffice` server; to use it in Claude Code, add the same `mcpServers` entry to your project `.mcp.json` (or `claude mcp add`) with your `<path-to-genoffice>`. An optional `aider-okf` server needs its own Python virtualenv (`aider-chat`, `mcp`):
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
