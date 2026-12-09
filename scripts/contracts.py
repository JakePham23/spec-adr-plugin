#!/usr/bin/env python3
"""Contract validator, renderer, tracer, checkpointer, resumer, and mindmap-md generator."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = PLUGIN_ROOT / "schemas"
TEMPLATES_DIR = PLUGIN_ROOT / "templates"

KIND_TO_SCHEMA = {
    "decisions": "decisions.schema.json",
    "fitness": "fitness.schema.json",
    "subagents": "subagents.schema.json",
    "state": "state.schema.json",
    "journal_entry": "journal-entry.schema.json",
    "arena_candidate": "arena-candidate.schema.json",
    "arena_judge": "arena-judge.schema.json",
    "arena_result": "arena-result.schema.json",
    "review": "review.schema.json",
    "ajr": "ajr.schema.json",
    "adp": "adp.schema.json",
    "clarifications": "clarifications.schema.json",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_type(val, expected) -> bool:
    types = expected if isinstance(expected, list) else [expected]
    for t in types:
        if t == "string" and isinstance(val, str):
            return True
        if t == "integer" and isinstance(val, int) and not isinstance(val, bool):
            return True
        if t == "number" and isinstance(val, (int, float)) and not isinstance(val, bool):
            return True
        if t == "boolean" and isinstance(val, bool):
            return True
        if t == "null" and val is None:
            return True
        if t == "array" and isinstance(val, list):
            return True
        if t == "object" and isinstance(val, dict):
            return True
    return False


def validate_against_schema(data, schema: dict, path: str = "$") -> list[str]:
    """Validate data against a subset JSON Schema (type, required, properties, items, enum, pattern, minItems, maxLength, minimum, maximum, additionalProperties)."""
    errors: list[str] = []
    if "type" in schema and not _check_type(data, schema["type"]):
        errors.append(f"{path}: expected type {schema['type']}, got {type(data).__name__}")
        return errors

    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: value {data!r} not in enum {schema['enum']}")

    if isinstance(data, str):
        if "pattern" in schema and not re.search(schema["pattern"], data):
            errors.append(f"{path}: string {data!r} does not match pattern {schema['pattern']}")
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errors.append(f"{path}: length {len(data)} > maxLength {schema['maxLength']}")

    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errors.append(f"{path}: {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            errors.append(f"{path}: {data} > maximum {schema['maximum']}")

    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            errors.append(f"{path}: len {len(data)} < minItems {schema['minItems']}")
        if "items" in schema:
            for idx, item in enumerate(data):
                errors.extend(validate_against_schema(item, schema["items"], f"{path}[{idx}]"))

    if isinstance(data, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in data:
                errors.append(f"{path}: missing required field '{req}'")
        if schema.get("additionalProperties") is False:
            extra = set(data.keys()) - set(props.keys())
            if extra:
                errors.append(f"{path}: unexpected properties {sorted(extra)}")
        for k, v in data.items():
            if k in props:
                errors.extend(validate_against_schema(v, props[k], f"{path}.{k}"))

    return errors


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "decision"


def _header_for(src_name: str, src_hash: str) -> str:
    return f"<!-- generated-from: {src_name} sha256:{src_hash} -->\n"


def _normalize_glob_prefix(glob_str: str) -> str:
    s = glob_str.strip()
    for suffix in ("/**", "/*", "**", "*"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s.rstrip("/")


def _globs_overlap(a: str, b: str) -> bool:
    if a == b:
        return True
    pa = _normalize_glob_prefix(a)
    pb = _normalize_glob_prefix(b)
    if not pa or not pb:
        return True
    return pa == pb or pb.startswith(pa + "/") or pa.startswith(pb + "/")


def _iter_contract_jsons(feature_dir: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(feature_dir.rglob("*.json")):
        if "mindmap" in p.relative_to(feature_dir).parts:
            continue
        out.append(p)
    return out


def _render_decisions_md(decisions_data: dict, src_hash: str) -> str:
    lines = [_header_for("decisions.json", src_hash)]
    lines.append(f"# Decisions: {decisions_data.get('feature', '')} (v{decisions_data.get('version', '')})\n")
    for d in decisions_data.get("decisions", []):
        ex = d.get("executor", {})
        ex_str = ex.get("type", "") + (f" ({ex['name']})" if ex.get("name") else "")
        lines.append(f"## {d['id']}: {d['title']}")
        lines.append(f"- **Topic:** {d.get('topic')} (Domain {d.get('domain_ref')}) | **Status:** {d.get('status')}")
        lines.append(f"- **Choice:** {d.get('choice')}")
        lines.append(f"- **Executor:** {ex_str} | **HITL:** {d.get('hitl') or 'none'}")
        lines.append(f"- **Fitness:** {', '.join(d.get('fitness', [])) or 'none'}\n")
    if decisions_data.get("negative_scope"):
        lines.append("## Negative Scope")
        lines.extend(f"- {item}" for item in decisions_data["negative_scope"])
        lines.append("")
    if decisions_data.get("replan_if"):
        lines.append("## Re-plan If")
        lines.extend(f"- {item}" for item in decisions_data["replan_if"])
        lines.append("")
    return "\n".join(lines)


def _render_single_adr(d: dict, src_hash: str) -> str:
    tmpl_path = TEMPLATES_DIR / "adr-template.md"
    tmpl = tmpl_path.read_text(encoding="utf-8")
    rejected = "\n".join(
        f"  - **{r['option']}**: {r['why']}" for r in d.get("rejected_alternatives", [])
    ) or "  - none"
    constraints = "\n".join(f"  - {c}" for c in d.get("constraints", [])) or "  - none"
    ex = d.get("executor", {})
    ex_str = ex.get("type", "")
    if ex.get("name"):
        ex_str += f" / {ex['name']}"
    if ex.get("tier"):
        ex_str += f" ({ex['tier']})"
    replacements = {
        "{{id}}": d["id"],
        "{{title}}": d["title"],
        "{{status}}": d["status"],
        "{{domain_ref}}": d["domain_ref"],
        "{{topic}}": d["topic"],
        "{{context}}": d["context"],
        "{{choice}}": d["choice"],
        "{{rejected_alternatives}}": rejected,
        "{{constraints}}": constraints,
        "{{hitl}}": d.get("hitl") or "none",
        "{{executor}}": ex_str,
        "{{fitness}}": ", ".join(d.get("fitness", [])) or "none",
        "{{supersedes}}": d.get("supersedes") or "none",
    }
    body = tmpl
    for k, v in replacements.items():
        body = body.replace(k, str(v))
    return _header_for("decisions.json", src_hash) + body


def _render_generic_md(path: Path, data: dict, src_hash: str) -> str:
    kind = data.get("kind", "contract")
    lines = [_header_for(path.name, src_hash), f"# {kind}: {path.stem}\n"]
    if kind == "state":
        lines.append(f"- **Feature:** {data.get('feature')}")
        lines.append(f"- **Phase:** {data.get('phase')} | **Last step:** {data.get('last_step')}")
        lines.append(f"- **Next action:** {data.get('next_action')}")
        lines.append(f"- **Model:** {data.get('model')} | **Git HEAD:** `{data.get('git_head')}`")
        lines.append(f"- **Updated:** {data.get('updated_at')}")
        c = data.get("counters", {})
        lines.append(f"- **Counters:** done={c.get('tasks_done', 0)}, blocked={c.get('tasks_blocked', 0)}")
        if data.get("blockers"):
            lines.append("\n## Blockers")
            lines.extend(f"- {b}" for b in data["blockers"])
    elif kind == "arena_candidate":
        des = data.get("design", {})
        lines.append(f"- **Run:** {data.get('run_id')} | **Candidate:** {data.get('candidate')}")
        lines.append(f"- **Question:** {data.get('question')}")
        lines.append(f"- **Pattern:** {des.get('orchestration_pattern')}")
        lines.append(f"\n## Summary\n{des.get('summary', '')}\n")
        lines.append("## Components")
        lines.extend(f"- {c}" for c in des.get("components", []))
        lines.append("\n## Alternatives Rejected")
        lines.extend(f"- {a}" for a in data.get("alternatives_rejected", []))
        lines.append("\n## Risks")
        lines.extend(f"- {r}" for r in data.get("risks", []))
    elif kind == "arena_judge":
        lines.append(f"- **Run:** {data.get('run_id')} | **Recommended base:** {data.get('recommended_base')}")
        lines.append(f"- **Verdict:** {data.get('verdict')}\n")
        lines.append("## Scores")
        for s in data.get("scores", []):
            lines.append(f"- `{s['candidate']}` | {s['criterion']}: **{s['score']}/5** — {s['evidence']}")
        lines.append("\n## Graft Suggestions")
        lines.extend(f"- {g}" for g in data.get("graft_suggestions", []))
    elif kind == "arena_result":
        lines.append(f"- **Run:** {data.get('run_id')} | **Judge:** `{data.get('judge_path')}`")
        lines.append(f"- **Dropouts:** {', '.join(data.get('dropouts', [])) or 'none'}\n")
        lines.append("## Envelopes")
        for env in data.get("envelopes", []):
            lines.append(f"- `{env.get('status')}` {env.get('artifact_paths', [])}: {env.get('summary', '')}")
    elif kind == "review":
        lines.append(f"- **Fitness:** {data.get('fitness_summary')}\n")
        lines.append("## Findings")
        for f in data.get("findings", []):
            lines.append(f"- [{f.get('severity')}] ({f.get('adr_ref', '-')}, {f.get('file', '-')}) {f.get('message')}")
    elif kind == "ajr":
        lines.append(f"- **Feature:** {data.get('feature')} | **Agent:** {data.get('agent_name')}")
        lines.append(f"- **Verdict:** {data.get('verdict')} | **Minimal autonomy:** {data.get('minimal_autonomy_level')} | **ADR:** {data.get('adr_ref')}")
        lines.append(f"- **Why not deterministic:** {data.get('why_not_deterministic')}\n")
        lines.append("## Alternatives Evaluated")
        for alt in data.get("alternatives_evaluated", []):
            lines.append(f"- `{alt.get('approach')}` (sufficient={alt.get('sufficient')}): {alt.get('why')}")
    elif kind == "adp":
        auth = data.get("authority", {})
        mem = data.get("information_memory", {})
        coord = data.get("coordination", {})
        assur = data.get("assurance", {})
        evol = data.get("evolution", {})
        lines.append(f"- **Feature:** {data.get('feature')} | **Agent:** {data.get('agent_name')} | **AJR:** `{data.get('ajr_ref')}`")
        lines.append(f"- **Purpose:** {data.get('purpose')}")
        lines.append(f"- **Authority tier:** {auth.get('tier')} | **Coordination:** {coord.get('mode')} (max_rounds={coord.get('max_rounds')}, escalate={coord.get('escalation_target')})")
        lines.append(f"- **Handback triggers:** {', '.join(auth.get('handback_triggers', []))}")
        lines.append(f"- **Memory layers:** {', '.join(mem.get('memory_layers', []))} | **Forbidden data:** {', '.join(mem.get('forbidden_data', [])) or 'none'}")
        lines.append(f"- **Assurance:** fitness={', '.join(assur.get('fitness_refs', []))} | audit={assur.get('audit_role')}")
        lines.append(f"- **Evolution:** model_pin={evol.get('model_pin')} | reverify_on={', '.join(evol.get('reverify_on', []))}")
    elif kind == "clarifications":
        lines.append(f"- **Feature:** {data.get('feature')} | **Spec:** `{data.get('spec_ref')}` | **Ready for ADR:** {data.get('ready_for_adr')}\n")
        lines.append("| ID | Topic | Question | Chosen | ADR Impact |")
        lines.append("|---|---|---|---|---|")
        for r in data.get("rounds", []):
            lines.append(
                f"| {r.get('id')} | {r.get('topic')} | {r.get('question')} | {r.get('chosen')} | {r.get('impact_on_adr')} |"
            )
        if data.get("unresolved_assumptions"):
            lines.append("\n## Unresolved Assumptions")
            lines.extend(f"- {a}" for a in data["unresolved_assumptions"])
    elif kind == "fitness_report":
        lines.append(f"- **All passed:** {data.get('ok')} | **Timestamp:** {data.get('ts')}\n")
        for r in data.get("results", []):
            lines.append(f"- `{r['id']}` exit={r['exit_code']} pass={r['pass']}: `{r['cmd']}`")
    elif kind == "trace":
        lines.append("## ADR Traceability Matrix\n")
        for row in data.get("matrix", []):
            lines.append(f"- **{row['adr']}**: tasks={row['tasks'] or ['NONE']}, fitness={row['fitness'] or ['NONE']}")
        orphans = data.get("orphans", {})
        lines.append(f"\n## Orphans\n- Tasks without ADR: {orphans.get('tasks_without_adr', [])}")
        lines.append(f"- Fitness without ADR: {orphans.get('fitness_without_adr', [])}")
        lines.append(f"- ADRs without tasks: {orphans.get('adrs_without_tasks', [])}")
    else:
        lines.append("```json\n" + json.dumps(data, indent=2, ensure_ascii=False) + "\n```")
    lines.append("")
    return "\n".join(lines)


def render_single_json(json_path: Path) -> list[str]:
    """Render one JSON file into its companion Markdown file(s). Returns list of written paths."""
    raw = json_path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or "kind" not in data:
        return []
    kind = data["kind"]
    if kind not in KIND_TO_SCHEMA and kind not in {"trace", "fitness_report"}:
        return []
    h = sha256_bytes(raw)
    written: list[str] = []
    if kind == "decisions" and json_path.name == "decisions.json":
        md_path = json_path.with_suffix(".md")
        atomic_write_text(md_path, _render_decisions_md(data, h))
        written.append(str(md_path))
        adr_dir = json_path.parent / "adr"
        adr_dir.mkdir(parents=True, exist_ok=True)
        expected_adrs: set[Path] = set()
        for d in data.get("decisions", []):
            adr_file = adr_dir / f"{d['id']}-{_slugify(d['title'])}.md"
            expected_adrs.add(adr_file)
            atomic_write_text(adr_file, _render_single_adr(d, h))
            written.append(str(adr_file))
        for old in adr_dir.glob("ADR-*.md"):
            if old not in expected_adrs:
                old.unlink()
    else:
        md_path = json_path.with_suffix(".md")
        atomic_write_text(md_path, _render_generic_md(json_path, data, h))
        written.append(str(md_path))
    return written


def cmd_render(feature_dir: Path) -> dict:
    written: list[str] = []
    for jp in _iter_contract_jsons(feature_dir):
        written.extend(render_single_json(jp))
    return {"ok": True, "rendered": written}


def _check_md_freshness(json_path: Path, data: dict, errors: list[str]) -> None:
    expected_hash = sha256_file(json_path)
    expected_prefix = f"<!-- generated-from: {json_path.name} sha256:{expected_hash} -->"
    targets: list[Path] = [json_path.with_suffix(".md")]
    if data.get("kind") == "decisions" and json_path.name == "decisions.json":
        adr_dir = json_path.parent / "adr"
        for d in data.get("decisions", []):
            targets.append(adr_dir / f"{d['id']}-{_slugify(d['title'])}.md")
    for md in targets:
        if not md.is_file():
            errors.append(f"missing rendered markdown: {md.relative_to(json_path.parent) if md.is_relative_to(json_path.parent) else md}")
            continue
        first_line = md.read_text(encoding="utf-8").splitlines()[0] if md.read_text(encoding="utf-8") else ""
        if first_line.strip() != expected_prefix:
            errors.append(f"stale rendered markdown: {md.name} (run contracts.py render)")


def cmd_validate(feature_dir: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    loaded: dict[str, dict] = {}
    ajr_records: list[tuple[Path, dict]] = []
    adp_records: list[tuple[Path, dict]] = []

    for jp in _iter_contract_jsons(feature_dir):
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{jp.name}: invalid JSON ({exc})")
            continue
        if not isinstance(data, dict) or "kind" not in data:
            continue
        kind = data["kind"]
        if kind in KIND_TO_SCHEMA:
            schema = json.loads((SCHEMAS_DIR / KIND_TO_SCHEMA[kind]).read_text(encoding="utf-8"))
            for err in validate_against_schema(data, schema):
                errors.append(f"{jp.name}: {err}")
            loaded[jp.name] = data
            if kind == "ajr":
                ajr_records.append((jp, data))
            elif kind == "adp":
                adp_records.append((jp, data))
            _check_md_freshness(jp, data, errors)
        elif kind in {"trace", "fitness_report"}:
            _check_md_freshness(jp, data, errors)

    journal_path = feature_dir / "journal.jsonl"
    if journal_path.is_file():
        j_schema = json.loads((SCHEMAS_DIR / KIND_TO_SCHEMA["journal_entry"]).read_text(encoding="utf-8"))
        for idx, line in enumerate(journal_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                for err in validate_against_schema(entry, j_schema):
                    errors.append(f"journal.jsonl:{idx}: {err}")
            except Exception as exc:
                errors.append(f"journal.jsonl:{idx}: invalid JSON ({exc})")

    decisions_data = loaded.get("decisions.json")
    fitness_data = loaded.get("fitness.json")
    subagents_data = loaded.get("subagents.json")

    adr_ids: set[str] = set()
    referenced_fits: set[str] = set()
    if decisions_data:
        for d in decisions_data.get("decisions", []):
            aid = d.get("id", "")
            if aid in adr_ids:
                errors.append(f"decisions.json: duplicate ADR id {aid}")
            adr_ids.add(aid)
            for fid in d.get("fitness", []):
                referenced_fits.add(fid)

    fit_ids: set[str] = set()
    if fitness_data:
        for chk in fitness_data.get("checks", []):
            fid = chk.get("id", "")
            fit_ids.add(fid)
            if fid not in referenced_fits:
                warnings.append(f"fitness.json: {fid} is not referenced by any decision")

    if decisions_data and fitness_data:
        for fid in sorted(referenced_fits - fit_ids):
            errors.append(f"decisions.json: references missing fitness id {fid}")

    if subagents_data:
        for r in subagents_data.get("roster", []):
            if r.get("mode") == "readonly" and r.get("authority_tier") in ("execute_with_approval", "autonomous"):
                errors.append(
                    f"subagents.json: readonly agent '{r.get('name')}' cannot have write/autonomous authority_tier ({r.get('authority_tier')})"
                )
        writers = [r for r in subagents_data.get("roster", []) if r.get("mode") == "writer"]
        for i in range(len(writers)):
            for j in range(i + 1, len(writers)):
                wi, wj = writers[i], writers[j]
                for gi in wi.get("owns", []):
                    for gj in wj.get("owns", []):
                        if _globs_overlap(gi, gj):
                            errors.append(
                                f"subagents.json: overlapping writer owns between '{wi['name']}' ({gi}) and '{wj['name']}' ({gj})"
                            )

    for adp_path, adp_data in adp_records:
        ajr_ref = adp_data.get("ajr_ref", "")
        ref_candidate = (feature_dir / ajr_ref) if ajr_ref else None
        matched_ajr = None
        for ap, adata in ajr_records:
            if (ref_candidate and ap.resolve() == ref_candidate.resolve()) or adata.get("agent_name") == adp_data.get("agent_name"):
                matched_ajr = adata
                break
        if not matched_ajr or matched_ajr.get("verdict") != "agent_justified":
            errors.append(f"{adp_path.name}: adp requires approved ajr with verdict=agent_justified")
        if fitness_data:
            for fid in adp_data.get("assurance", {}).get("fitness_refs", []):
                if fid not in fit_ids:
                    errors.append(f"{adp_path.name}: references missing fitness id {fid}")
        if adp_data.get("authority", {}).get("tier") == "autonomous":
            if not (adp_data.get("coordination", {}).get("escalation_target") or "").strip():
                errors.append(f"{adp_path.name}: autonomous authority requires non-empty coordination.escalation_target")

    tasks_path = feature_dir / "tasks.md"
    if tasks_path.is_file():
        for idx, line in enumerate(tasks_path.read_text(encoding="utf-8").splitlines(), 1):
            m = re.search(r"\b(T\d{3})\b", line)
            if not m:
                continue
            tid = m.group(1)
            tags = re.findall(r"\[(ADR-\d{3}|NO-ADR)\]", line)
            if not tags:
                errors.append(f"tasks.md:{idx}: task {tid} missing [ADR-###] or [NO-ADR] tag")
                continue
            if adr_ids:
                for t in tags:
                    if t != "NO-ADR" and t not in adr_ids:
                        errors.append(f"tasks.md:{idx}: task {tid} references unknown {t}")

    clar_data = loaded.get("clarifications.json")
    if clar_data and clar_data.get("ready_for_adr") is False and decisions_data:
        if any(d.get("status") == "approved" for d in decisions_data.get("decisions", [])):
            warnings.append("clarifications.json has ready_for_adr=false while decisions.json contains approved ADRs")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


def cmd_trace(feature_dir: Path) -> dict:
    dec_path = feature_dir / "decisions.json"
    dec_data = json.loads(dec_path.read_text(encoding="utf-8")) if dec_path.is_file() else {"decisions": []}
    fit_path = feature_dir / "fitness.json"
    fit_data = json.loads(fit_path.read_text(encoding="utf-8")) if fit_path.is_file() else {"checks": []}
    tasks_path = feature_dir / "tasks.md"

    adr_to_tasks: dict[str, list[str]] = {d["id"]: [] for d in dec_data.get("decisions", [])}
    tasks_without_adr: list[str] = []
    if tasks_path.is_file():
        for line in tasks_path.read_text(encoding="utf-8").splitlines():
            m = re.search(r"\b(T\d{3})\b", line)
            if not m:
                continue
            tid = m.group(1)
            adrs = re.findall(r"\[(ADR-\d{3})\]", line)
            has_no_adr = "[NO-ADR]" in line
            if not adrs and not has_no_adr:
                tasks_without_adr.append(tid)
            for a in adrs:
                adr_to_tasks.setdefault(a, []).append(tid)

    fit_referenced: set[str] = set()
    matrix: list[dict] = []
    for d in dec_data.get("decisions", []):
        aid = d["id"]
        fits = list(d.get("fitness", []))
        fit_referenced.update(fits)
        matrix.append({"adr": aid, "title": d.get("title", ""), "tasks": adr_to_tasks.get(aid, []), "fitness": fits})

    all_fits = [c["id"] for c in fit_data.get("checks", [])]
    fitness_without_adr = [fid for fid in all_fits if fid not in fit_referenced]
    adrs_without_tasks = [row["adr"] for row in matrix if not row["tasks"]]

    trace_obj = {
        "kind": "trace",
        "feature": dec_data.get("feature", feature_dir.name),
        "matrix": matrix,
        "orphans": {
            "tasks_without_adr": tasks_without_adr,
            "fitness_without_adr": fitness_without_adr,
            "adrs_without_tasks": adrs_without_tasks,
        },
    }
    trace_json = feature_dir / "trace.json"
    atomic_write_text(trace_json, json.dumps(trace_obj, indent=2, ensure_ascii=False) + "\n")
    render_single_json(trace_json)
    return {"ok": True, "trace": trace_obj}


def _git_head(cwd: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


def cmd_checkpoint(args: argparse.Namespace) -> dict:
    feature_dir = Path(args.feature_dir).resolve()
    feature_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    head = _git_head(feature_dir)
    model = args.model or "unknown"

    entry = {
        "kind": "journal_entry",
        "ts": now,
        "phase": args.phase,
        "step": args.step,
        "status": args.status,
        "note": args.note,
        "artifacts": args.artifact or [],
        "model": model,
        "git_head": head,
    }
    journal_path = feature_dir / "journal.jsonl"
    with open(journal_path, "a", encoding="utf-8") as jf:
        jf.write(json.dumps(entry, ensure_ascii=False) + "\n")

    state_path = feature_dir / "state.json"
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    else:
        state = {
            "kind": "state",
            "feature": feature_dir.name,
            "phase": args.phase,
            "last_step": args.step,
            "next_action": args.next or "",
            "blockers": [],
            "model": model,
            "git_head": head,
            "updated_at": now,
            "counters": {"tasks_done": 0, "tasks_blocked": 0},
        }

    state["phase"] = args.phase
    state["last_step"] = args.step
    if args.next is not None:
        state["next_action"] = args.next
    if args.blocker is not None:
        state["blockers"] = args.blocker
    state["model"] = model
    state["git_head"] = head
    state["updated_at"] = now

    counters = state.setdefault("counters", {"tasks_done": 0, "tasks_blocked": 0})
    if re.match(r"^T\d+", args.step):
        if args.status == "done":
            counters["tasks_done"] = int(counters.get("tasks_done", 0)) + 1
        elif args.status == "blocked":
            counters["tasks_blocked"] = int(counters.get("tasks_blocked", 0)) + 1

    atomic_write_text(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    render_single_json(state_path)
    return {"ok": True, "state_path": str(state_path), "journal_path": str(journal_path), "state": state}


def cmd_resume(feature_dir: Path, model: str | None) -> tuple[dict, str]:
    state_path = feature_dir / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    journal_path = feature_dir / "journal.jsonl"
    entries: list[dict] = []
    if journal_path.is_file():
        for line in journal_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    last_entries = entries[-5:]

    reviews_dir = feature_dir / "reviews"
    latest_review = None
    if reviews_dir.is_dir():
        revs = sorted(reviews_dir.glob("*.json"))
        if revs:
            latest_review = str(revs[-1])

    val = cmd_validate(feature_dir)
    warnings: list[str] = []
    if model and state.get("model") and model != state.get("model"):
        warnings.append("MODEL CHANGED: run run_fitness.py + contract-auditor before continuing")
    cur_head = _git_head(feature_dir)
    if state.get("git_head") and cur_head != "unknown" and cur_head != state.get("git_head"):
        warnings.append("git HEAD differs from state.git_head: re-run fitness")
    stale_count = sum(1 for e in val["errors"] if "rendered markdown" in e)
    if stale_count:
        warnings.append(f"{stale_count} missing/stale rendered markdown file(s)")
    if val["errors"]:
        warnings.append(f"validate errors count: {len(val['errors'])}")

    payload = {
        "feature": state.get("feature", feature_dir.name),
        "phase": state.get("phase", "unknown"),
        "last_step": state.get("last_step", "none"),
        "next_action": state.get("next_action", ""),
        "blockers": state.get("blockers", []),
        "last_journal": last_entries,
        "pointers": {
            "decisions": str(feature_dir / "decisions.json") if (feature_dir / "decisions.json").is_file() else None,
            "fitness": str(feature_dir / "fitness.json") if (feature_dir / "fitness.json").is_file() else None,
            "tasks": str(feature_dir / "tasks.md") if (feature_dir / "tasks.md").is_file() else None,
            "latest_review": latest_review,
        },
        "warnings": warnings,
    }

    lines = [
        f"RESUME {payload['feature']} | phase={payload['phase']} | last={payload['last_step']}",
        f"Next: {payload['next_action'] or '(none)'}",
        f"Blockers: {', '.join(payload['blockers']) or 'none'}",
    ]
    if warnings:
        lines.append("Warnings:")
        lines.extend(f"  - {w}" for w in warnings)
    lines.append("Pointers: " + ", ".join(f"{k}={v}" for k, v in payload["pointers"].items() if v))
    if last_entries:
        lines.append("Recent journal:")
        for e in last_entries:
            lines.append(f"  - [{e.get('ts', '')}] {e.get('phase')}/{e.get('step')}={e.get('status')}: {e.get('note', '')}")
    text = "\n".join(lines)[:4000]
    return payload, text


def cmd_brief(feature_dir: Path, role: str) -> tuple[dict, int]:
    sub_path = feature_dir / "subagents.json"
    if not sub_path.is_file():
        return {"ok": False, "error": f"subagents.json not found in {feature_dir}"}, 2
    sub_data = json.loads(sub_path.read_text(encoding="utf-8"))
    match = next((r for r in sub_data.get("roster", []) if r.get("name") == role), None)
    if not match:
        return {"ok": False, "error": f"Role '{role}' not found in subagents.json"}, 2
    envelope_schema = SCHEMAS_DIR / "envelope.schema.json"
    brief_lines = [
        f"# Subagent Brief: {match['name']} (mode={match['mode']}, tier={match['tier']})",
        f"- Owns (writable): {', '.join(match['owns']) or 'none'}",
        f"- Reads (paths): {', '.join(match['reads'])}",
        f"- Forbidden: {', '.join(match['forbidden']) or 'none'}",
        f"- Done when: {', '.join(match['done_when'])}",
    ]
    if match.get("authority_tier"):
        brief_lines.append(f"- Authority tier: {match['authority_tier']}")
    if match.get("memory_scope"):
        brief_lines.append(f"- Memory scope: {', '.join(match['memory_scope'])}")
    if match.get("handback_trigger"):
        brief_lines.append(f"- Handback trigger: {match['handback_trigger']}")
    brief_lines.append(f"- Return ONLY JSON matching: {envelope_schema}")
    text = "\n".join(brief_lines)
    byte_len = len(text.encode("utf-8"))
    if byte_len > 4096:
        return {"ok": False, "error": f"Brief exceeds 4096 bytes ({byte_len})", "bytes": byte_len}, 1
    return {"ok": True, "role": role, "bytes": byte_len, "brief": text}, 0


def cmd_mindmap_md(feature_dir: Path) -> dict:
    dec_path = feature_dir / "decisions.json"
    if not dec_path.is_file():
        raise FileNotFoundError(f"decisions.json not found in {feature_dir}")
    data = json.loads(dec_path.read_text(encoding="utf-8"))
    lines = [f"# {data.get('feature', feature_dir.name)}"]
    for d in data.get("decisions", []):
        lines.append(f"- {d['id']} {d['topic']}: {d['choice']}")
        for c in d.get("constraints", []):
            lines.append(f"  - constraint: {c}")
        if d.get("hitl"):
            lines.append(f"  - HITL: {d['hitl']}")
        for fid in d.get("fitness", []):
            lines.append(f"  - {fid}")
    out_path = feature_dir / "mindmap" / "decisions.md"
    atomic_write_text(out_path, "\n".join(lines) + "\n")
    return {"ok": True, "output": str(out_path)}


def _repo_root_for(feature_dir: Path) -> Path:
    try:
        res = subprocess.run(
            ["git", "-C", str(feature_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    except Exception:
        pass
    if feature_dir.parent.name == "specs":
        return feature_dir.parent.parent
    return feature_dir.parent


def _write_if_needed(dest: Path, content: str, force: bool, created: list[str], skipped: list[str]) -> None:
    if dest.exists() and not force:
        skipped.append(str(dest))
        return
    atomic_write_text(dest, content)
    created.append(str(dest))


def cmd_init(feature_dir: Path, name: str | None, with_project_files: bool, force: bool) -> dict:
    feature_dir.mkdir(parents=True, exist_ok=True)
    feat_name = name or feature_dir.name
    created: list[str] = []
    skipped: list[str] = []

    spec_kit_dir = TEMPLATES_DIR / "spec-kit"
    doc_map = {
        "spec-template.md": feature_dir / "spec.md",
        "plan-template.md": feature_dir / "plan.md",
        "tasks-template.md": feature_dir / "tasks.md",
        "checklist-template.md": feature_dir / "checklist.md",
    }
    for src_name, dst in doc_map.items():
        txt = (spec_kit_dir / src_name).read_text(encoding="utf-8")
        txt = txt.replace("[FEATURE NAME]", feat_name).replace("[FEATURE]", feat_name).replace("{{FEATURE}}", feat_name)
        _write_if_needed(dst, txt, force, created, skipped)

    impl_txt = (TEMPLATES_DIR / "prompts" / "implement.md").read_text(encoding="utf-8")
    impl_txt = impl_txt.replace("<FEATURE>", feat_name).replace("<FEATURE_DIR>", str(feature_dir)).replace("<PLUGIN_ROOT>", str(PLUGIN_ROOT))
    _write_if_needed(feature_dir / "prompts" / "implement.md", impl_txt, force, created, skipped)

    examples_dir = TEMPLATES_DIR / "examples"
    for jname in ("clarifications.json", "decisions.json", "fitness.json", "subagents.json"):
        raw = (examples_dir / jname).read_text(encoding="utf-8")
        raw = raw.replace("001-demo", feat_name)
        _write_if_needed(feature_dir / jname, raw, force, created, skipped)

    if with_project_files:
        repo_root = _repo_root_for(feature_dir)
        proj_map = {
            TEMPLATES_DIR / "project-AGENTS.md": repo_root / "AGENTS.md",
            TEMPLATES_DIR / "GEMINI.md": repo_root / "GEMINI.md",
            TEMPLATES_DIR / "CLAUDE.md": repo_root / "CLAUDE.md",
            TEMPLATES_DIR / "rules-00-contracts.md": repo_root / ".agents" / "rules" / "00-contracts.md",
            spec_kit_dir / "constitution-template.md": repo_root / ".specify" / "memory" / "constitution.md",
        }
        for src_p, dst_p in proj_map.items():
            txt = src_p.read_text(encoding="utf-8").replace("[PROJECT_NAME]", repo_root.name).replace("<feature>", feat_name)
            _write_if_needed(dst_p, txt, force, created, skipped)

    cmd_render(feature_dir)
    return {"ok": True, "feature_dir": str(feature_dir), "created": created, "skipped": skipped}


def cmd_doctor() -> tuple[dict, int]:
    checks: list[dict] = []
    optional_warnings: list[str] = []

    py_ok = sys.version_info >= (3, 10)
    checks.append({"name": "python_version", "ok": py_ok, "detail": f"{sys.version_info.major}.{sys.version_info.minor}"})

    missing_schemas: list[str] = []
    invalid_schemas: list[str] = []
    for sname in sorted(set(KIND_TO_SCHEMA.values())):
        sp = SCHEMAS_DIR / sname
        if not sp.is_file():
            missing_schemas.append(sname)
        else:
            try:
                json.loads(sp.read_text(encoding="utf-8"))
            except Exception as exc:
                invalid_schemas.append(f"{sname}: {exc}")
    checks.append({"name": "schemas", "ok": not missing_schemas and not invalid_schemas, "missing": missing_schemas, "invalid": invalid_schemas})

    mm_tmpl = PLUGIN_ROOT / "assets" / "mindmap-template.html"
    mm_ok = mm_tmpl.is_file() and mm_tmpl.read_text(encoding="utf-8").count("__WFADR_MINDMAP_MD__") == 1
    checks.append({"name": "mindmap_template", "ok": mm_ok})

    req_templates = [
        "constitution-template.md",
        "spec-template.md",
        "plan-template.md",
        "tasks-template.md",
        "checklist-template.md",
    ]
    missing_tmpls = [t for t in req_templates if not (TEMPLATES_DIR / "spec-kit" / t).is_file()]
    checks.append({"name": "spec_kit_templates", "ok": not missing_tmpls, "missing": missing_tmpls})

    arena_ok = (PLUGIN_ROOT / "workflows" / "adr_arena.py").is_file()
    checks.append({"name": "arena_workflow", "ok": arena_ok})

    mcp_cfg = PLUGIN_ROOT / "mcp_config.json"
    if mcp_cfg.is_file():
        try:
            mcp_data = json.loads(mcp_cfg.read_text(encoding="utf-8"))
            gen_args = mcp_data.get("mcpServers", {}).get("genoffice", {}).get("args", [])
            if gen_args and not Path(gen_args[0]).is_file():
                optional_warnings.append(f"optional genoffice CLI not found at {gen_args[0]}")
        except Exception as exc:
            optional_warnings.append(f"could not inspect mcp_config.json: {exc}")

    all_ok = all(c["ok"] for c in checks)
    return {"ok": all_ok, "plugin_root": str(PLUGIN_ROOT), "checks": checks, "optional_warnings": optional_warnings}, (0 if all_ok else 1)


def main() -> int:
    parser = argparse.ArgumentParser(description="WF Plan ADR contract CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("feature_dir")

    p_ren = sub.add_parser("render")
    p_ren.add_argument("feature_dir")

    p_tr = sub.add_parser("trace")
    p_tr.add_argument("feature_dir")

    p_cp = sub.add_parser("checkpoint")
    p_cp.add_argument("feature_dir")
    p_cp.add_argument("--phase", required=True)
    p_cp.add_argument("--step", required=True)
    p_cp.add_argument("--status", required=True, choices=["done", "failed", "blocked"])
    p_cp.add_argument("--note", required=True)
    p_cp.add_argument("--next", default=None)
    p_cp.add_argument("--model", default=None)
    p_cp.add_argument("--artifact", action="append")
    p_cp.add_argument("--blocker", action="append")

    p_res = sub.add_parser("resume")
    p_res.add_argument("feature_dir")
    p_res.add_argument("--model", default=None)
    p_res.add_argument("--json", action="store_true")

    p_br = sub.add_parser("brief")
    p_br.add_argument("feature_dir")
    p_br.add_argument("--role", required=True)

    p_mm = sub.add_parser("mindmap-md")
    p_mm.add_argument("feature_dir")

    p_init = sub.add_parser("init")
    p_init.add_argument("feature_dir")
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--with-project-files", action="store_true")
    p_init.add_argument("--force", action="store_true")

    p_doc = sub.add_parser("doctor")
    p_doc.add_argument("--json", action="store_true")

    args = parser.parse_args()
    try:
        if args.cmd == "validate":
            res = cmd_validate(Path(args.feature_dir).resolve())
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["ok"] else 1
        if args.cmd == "render":
            res = cmd_render(Path(args.feature_dir).resolve())
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "trace":
            res = cmd_trace(Path(args.feature_dir).resolve())
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "checkpoint":
            res = cmd_checkpoint(args)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "resume":
            payload, text = cmd_resume(Path(args.feature_dir).resolve(), args.model)
            if args.json:
                print(json.dumps(payload, indent=2, ensure_ascii=False))
            else:
                print(text)
            return 0
        if args.cmd == "brief":
            res, code = cmd_brief(Path(args.feature_dir).resolve(), args.role)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return code
        if args.cmd == "mindmap-md":
            res = cmd_mindmap_md(Path(args.feature_dir).resolve())
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "init":
            res = cmd_init(Path(args.feature_dir).resolve(), args.name, args.with_project_files, args.force)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "doctor":
            res, code = cmd_doctor()
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return code
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
