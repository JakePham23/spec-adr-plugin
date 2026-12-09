---
name: agent-design-adp
description: "Design and specify AI agents, coding subagents, or agent teams using AJR (Agency Justification Record) and ADP (Agentic Delegation Policy) from arXiv:2607.17225v1, integrated with QUARE debate rules and wf-plan-adr contracts."
---

# Agent Design with AJR & ADP

Prevent agent-washing and lock down delegated autonomy before building any AI agent, multi-subagent pipeline, or agent team.

## When to Trigger vs Skip
- **Skip:** Inline edits on 1–3 files, or a single `readonly` lookup/audit subagent.
- **REQUIRED:** Creating a product AI agent, a multi-agent workflow, `>= 2` writable coding subagents, or an agent team / `/swarm`.

## Step 1 — AJR Gate (`ajr.json`, Minimal Justified Autonomy)
Evaluate alternatives from simplest to most autonomous in `specs/<f>/ajr.json` (schema: `schemas/ajr.schema.json`):
1. `deterministic_code` (regex, AST, script)
2. `fixed_workflow` (prompt chaining / routing)
3. `single_llm_call`
4. `single_agent`
5. `subagents` (hub-and-spoke)
6. `agent_team` (peer negotiation / `/swarm`)

Every approach simpler than the one you choose MUST appear with `sufficient: false`, and the chosen one must not be marked insufficient (`contracts.py validate` enforces the ladder; ADP `coordination.mode` gives the chosen approach: `inline`->`single_agent`, `workflow`->`fixed_workflow`, `subagent`/`arena`->`subagents`, `agent_team`/`swarm`->`agent_team`). `approver` must name a human and `adr_ref` an ADR in `decisions.json`.

Record `why_not_deterministic`, `minimal_autonomy_level`, and `verdict`:
- If `verdict == "use_deterministic"`, **STOP** and implement with deterministic code or a fixed workflow. Do not spawn an agent.
- Only proceed to Step 2 when `verdict == "agent_justified"`.

## Step 2 — ADP Specification (`adp.json`)
Specify all 6 pillars in `specs/<f>/adp.json` (schema: `schemas/adp.schema.json`):
1. **Purpose:** Bound `ajr_ref` and concrete scope.
2. **Graduated Authority & Handback:** Set `authority.tier` (`readonly` | `propose` | `execute_with_approval` | `autonomous`), `allowed_actions`, `approval_required_actions`, `forbidden_actions`, and >=1 `handback_triggers` (when control MUST return to a human).
3. **Information & Memory Scope:** Explicit `reads`, `writes`, `memory_layers` (`working`, `episodic`, `semantic`, `procedural`), `forbidden_data` (no secrets/PII), and `retention`.
4. **Coordination:** Set `mode` (`inline` | `subagent` | `workflow` | `arena` | `swarm` | `agent_team`), `peers`, `max_rounds` (`0..2`), and `escalation_target`.
5. **Assurance:** Link >=1 `FIT-##` check in `assurance.fitness_refs`, an `audit_role` (`contract-auditor`), and `runtime_verification`.
6. **Evolution:** Pin `model_pin` (exact model ID of your provider, equal to the roster `tier`/`model`), optional `provider`, `reverify_on` triggers (`model_change`, `prompt_change`, `schema_change`), and `owner`.

## Step 3 — Wiring Subagents, Agent Teams & Product Agents
- **Coding subagents:** Map ADP into `subagents.json`: `owns` disjoint and covering ADP `writes`, `forbidden`, `authority_tier` equal to ADP `authority.tier`, `tier`/`model` equal to `model_pin`, optional `provider`, `memory_scope`, `handback_trigger`. Point `type` at an agent definition (plugin `agents/`, `.agents/agents/`, `.claude/agents/`, `.gemini/agents/`, ...) or set `agent_file`; `type: "self"` runs a copy of the orchestrator. Generate <=4KB briefs via `contracts.py brief <feature_dir> --role <name>`.
- **Agent team / `/swarm`:** Allowed ONLY when AJR proves competing goals/constraints require peer negotiation (QUARE pattern). Write `team-<name>.json` (schema `schemas/team.schema.json`, example `templates/examples/team.json`): `members` (>=2, all in the roster, each with its own AJR+ADP using `coordination.mode: agent_team`, peers only inside the team), a `judge` that is not a member and runs on a different model, `conflict_axes`, team `max_rounds` (1-2, members may not exceed it), `termination`, `conflict_registry`, `shared_tasks`, and a team AJR (`agent_name` = team name). Enforce: independent drafts first -> bounded rebuttal -> blind cross-judge / Human Gate 1. Never run on Turn 1.
- **Role check:** `validate` reads each roster agent's definition file. A `readonly` agent must declare a tool allowlist with no write or shell tool (`schemas/tool-capabilities.json` maps tool names of each provider; add yours there), and a model in the file must equal the roster model.
- **Product AI agents:** Set `"scope": "product"` in `adp.json` when specifying a runtime product agent that is not in the coding `subagents.json` roster, and emit runtime guardrail tests matching `authority.forbidden_actions` and `handback_triggers` into `fitness.json`.

## Step 4 — Validate & Render
```bash
P=~/.gemini/config/plugins/wf-plan-adr
python3 "$P/scripts/contracts.py" render specs/<f>
python3 "$P/scripts/contracts.py" validate specs/<f>
python3 "$P/scripts/contracts.py" checkpoint specs/<f> --phase decide --step adp --status done --note "AJR+ADP validated"
```

## Checklist & Anti-Patterns
- **1 agent = 1 pair (`ajr-<agent>.json` + `adp-<agent>.json`):** Never merge a `readonly` agent and a `writer`/`execute_with_approval` agent into the same ADP. With >=2 writers or any team, every writer and member needs its pair (`validate` errors otherwise).
- After Human Gate 1 the pairs, roster, models and agent files are locked (`contracts.py freeze`); change them only through a new ADR + `freeze --amend`.
- Never write `adp.json` without an approved `ajr.json` (`verdict: "agent_justified"`).
- Never give a `readonly` subagent an `execute_with_approval` or `autonomous` tier (`contracts.py validate` rejects it).
- Never deploy an `autonomous` agent without `coordination.escalation_target`, `handback_triggers`, and deterministic `FIT-##` checks.
- Never allow unbounded team/debate rounds (`max_rounds > 2`).
