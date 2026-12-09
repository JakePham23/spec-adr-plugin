#!/usr/bin/env python3
"""Contract validator, renderer, tracer, checkpointer, resumer, and mindmap-md generator."""

import argparse
import fnmatch
import hashlib
import importlib.util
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
    "team": "team.schema.json",
}

LOCK_NAME = "lock.json"
LOCK_HISTORY_NAME = "lock-history.jsonl"
# Phases that run after Human Gate 1 and therefore need a frozen lock.json.
POST_FREEZE_PHASES = {"plan", "tasks", "analyze", "implement", "verify", "done"}
# Kinds whose files are hashed into lock.json at freeze.
LOCKED_KINDS = {"decisions", "fitness", "subagents", "ajr", "adp", "team"}
AUTHORITY_ORDER = {"none": 0, "readonly": 1, "propose": 2, "execute_with_approval": 3, "autonomous": 4}
AUTONOMY_LADDER = ["deterministic_code", "fixed_workflow", "single_llm_call", "single_agent", "subagents", "agent_team"]
MODE_TO_APPROACH = {
    "inline": "single_agent",
    "workflow": "fixed_workflow",
    "subagent": "subagents",
    "arena": "subagents",
    "swarm": "agent_team",
    "agent_team": "agent_team",
}
# Provider-neutral places where an agent definition `<type>.md` may live, relative to the repo root.
AGENT_SEARCH_DIRS = [".agents/agents", ".claude/agents", ".gemini/agents", ".codex/agents", ".opencode/agent"]
GLOBAL_AGENT_SEARCH_DIRS = [".gemini/config/agents", ".claude/agents", ".agents/agents"]
TOOL_CAPS_PATH = SCHEMAS_DIR / "tool-capabilities.json"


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


def _glob_segments(glob_str: str) -> list[str]:
    s = glob_str.strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    if s.endswith("/"):
        s += "**"
    return [p for p in s.split("/") if p not in ("", ".")]


def _has_wild(seg: str) -> bool:
    return any(c in seg for c in "*?[")


def _dir_forms(segs: list[str]) -> list[list[str]]:
    """A glob without wildcards may name a file or a directory; try both readings."""
    if segs and not any(_has_wild(s) for s in segs):
        return [segs, segs + ["**"]]
    return [segs]


def _seg_overlap(a: str, b: str) -> bool:
    wa, wb = _has_wild(a), _has_wild(b)
    if not wa and not wb:
        return a == b
    if not wa:
        return fnmatch.fnmatchcase(a, b)
    if not wb:
        return fnmatch.fnmatchcase(b, a)
    pa, pb = re.split(r"[*?\[]", a, maxsplit=1)[0], re.split(r"[*?\[]", b, maxsplit=1)[0]
    sa, sb = re.split(r"[*?\]]", a)[-1], re.split(r"[*?\]]", b)[-1]
    return (pa.startswith(pb) or pb.startswith(pa)) and (sa.endswith(sb) or sb.endswith(sa))


def _segs_overlap(a: list[str], b: list[str]) -> bool:
    if not a and not b:
        return True
    if a and a[0] == "**":
        return _segs_overlap(a[1:], b) or (bool(b) and _segs_overlap(a, b[1:]))
    if b and b[0] == "**":
        return _segs_overlap(a, b[1:]) or (bool(a) and _segs_overlap(a[1:], b))
    if not a or not b:
        return False
    return _seg_overlap(a[0], b[0]) and _segs_overlap(a[1:], b[1:])


def _globs_overlap(a: str, b: str) -> bool:
    """True when some path can match both globs (conservative: unknown -> overlap)."""
    sa, sb = _glob_segments(a), _glob_segments(b)
    if not sa or not sb:
        return True
    return any(_segs_overlap(x, y) for x in _dir_forms(sa) for y in _dir_forms(sb))


def _segs_cover(owner: list[str], g: list[str]) -> bool:
    if not owner:
        return not g
    if owner[0] == "**":
        return any(_segs_cover(owner[1:], g[i:]) for i in range(len(g) + 1))
    if not g or g[0] == "**":
        return False
    o, s = owner[0], g[0]
    if _has_wild(s):
        ok = o == s or fnmatch.fnmatchcase(s, o)
    else:
        ok = fnmatch.fnmatchcase(s, o)
    return ok and _segs_cover(owner[1:], g[1:])


def _glob_covers(owner: str, g: str) -> bool:
    """True when every path matching `g` also matches `owner`."""
    so, sg = _glob_segments(owner), _glob_segments(g)
    if not so:
        return False
    return any(_segs_cover(o, sg) for o in _dir_forms(so))


def _iter_contract_jsons(feature_dir: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(feature_dir.rglob("*.json")):
        if "mindmap" in p.relative_to(feature_dir).parts:
            continue
        out.append(p)
    return out


def _ts_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# --- Agent definitions (provider-neutral) -------------------------------------------------------


def _load_tool_caps() -> dict[str, set[str]]:
    data = json.loads(TOOL_CAPS_PATH.read_text(encoding="utf-8"))
    return {cap: {t.lower() for t in names} for cap, names in data.get("capabilities", {}).items()}


def _parse_frontmatter(text: str) -> dict:
    """Parse the simple YAML front matter used by agent files (scalars, inline lists, dash lists)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fm: dict = {}
    key = None
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", ln)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                fm[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()]
            elif val == "":
                fm[key] = []
            else:
                fm[key] = val.strip("'\"")
            continue
        m = re.match(r"^\s+-\s*(.+)$", ln)
        if m and key is not None and isinstance(fm.get(key), list):
            fm[key].append(m.group(1).strip().strip("'\""))
    return fm


def _agent_tools(fm: dict) -> list[str] | None:
    """Tool allowlist of an agent file; None when the file declares none (the agent inherits every tool)."""
    tools = fm.get("tools")
    if tools is None:
        return None
    if isinstance(tools, str):
        return [t.strip() for t in tools.split(",") if t.strip()]
    return list(tools)


def _tool_caps_of(tools: list[str] | None, caps: dict[str, set[str]]) -> tuple[set[str], list[str]]:
    if tools is None:
        return {"read", "write", "shell"}, []
    found: set[str] = set()
    unknown: list[str] = []
    for t in tools:
        base = t.split("(", 1)[0].strip().lower()
        if base in ("*", "all"):
            found |= {"read", "write", "shell"}
            continue
        hits = [c for c, names in caps.items() if base in names]
        if hits:
            found.update(hits)
        else:
            unknown.append(t)
    return found, unknown


def _roster_model(r: dict) -> str:
    return r.get("model") or r.get("tier") or ""


def _display_path(p: Path, repo: Path) -> str:
    rp = p.resolve()
    for base, prefix in ((PLUGIN_ROOT, "plugin:"), (repo.resolve(), "")):
        if rp.is_relative_to(base):
            return prefix + rp.relative_to(base).as_posix()
    home = Path.home().resolve()
    if rp.is_relative_to(home):
        return "~/" + rp.relative_to(home).as_posix()
    return rp.as_posix()


def _resolve_agent_file(feature_dir: Path, r: dict) -> tuple[Path | None, str | None]:
    repo = _repo_root_for(feature_dir)
    if r.get("agent_file"):
        p = Path(r["agent_file"])
        p = p if p.is_absolute() else repo / p
        return (p, None) if p.is_file() else (None, f"agent_file not found: {r['agent_file']}")
    t = r.get("type") or "self"
    if t == "self":
        return None, None
    search_dirs = (
        [PLUGIN_ROOT / "agents"]
        + [repo / x for x in AGENT_SEARCH_DIRS]
        + [Path.home() / x for x in GLOBAL_AGENT_SEARCH_DIRS]
    )
    for d in search_dirs:
        p = d / f"{t}.md"
        if p.is_file():
            return p, None
    return None, (
        f"agent type '{t}' has no definition (looked in plugin agents/, {', '.join(AGENT_SEARCH_DIRS)}, "
        f"and ~/{', ~/'.join(GLOBAL_AGENT_SEARCH_DIRS)}; or set agent_file)"
    )


def _agent_lock_entries(feature_dir: Path, roster: list[dict], errors: list[str], warnings: list[str]) -> list[dict]:
    """Check every roster agent against its definition file and return the entries frozen into lock.json."""
    caps = _load_tool_caps()
    repo = _repo_root_for(feature_dir)
    entries: list[dict] = []
    for r in roster:
        name = r.get("name", "?")
        entry = {
            "name": name,
            "provider": r.get("provider", ""),
            "model": _roster_model(r),
            "mode": r.get("mode"),
            "authority_tier": r.get("authority_tier", ""),
            "owns": sorted(r.get("owns", [])),
            "forbidden": sorted(r.get("forbidden", [])),
            "agent_file": None,
            "agent_sha": None,
            "tools": None,
        }
        entries.append(entry)
        path, err = _resolve_agent_file(feature_dir, r)
        if err:
            errors.append(f"subagents.json: '{name}': {err}")
            continue
        if path is None:
            continue  # type "self": runs as a copy of the orchestrator, pinned by roster model
        fm = _parse_frontmatter(path.read_text(encoding="utf-8"))
        tools = _agent_tools(fm)
        entry.update(agent_file=_display_path(path, repo), agent_sha="sha256:" + sha256_file(path), tools=tools)
        found, unknown = _tool_caps_of(tools, caps)
        if unknown:
            warnings.append(f"agent '{name}' ({path.name}): unknown tool names {unknown}; add them to schemas/tool-capabilities.json")
        if r.get("mode") == "readonly":
            if tools is None:
                errors.append(f"subagents.json: readonly agent '{name}' has no tools allowlist in {path.name} (it inherits every tool)")
            elif found & {"write", "shell"}:
                errors.append(f"subagents.json: readonly agent '{name}' gets {sorted(found & {'write', 'shell'})} tools from {path.name}")
        elif r.get("mode") == "writer" and "write" not in found:
            warnings.append(f"writer agent '{name}' has no write tool in {path.name}")
        fm_model = fm.get("model") if isinstance(fm.get("model"), str) else ""
        if fm_model and fm_model != "inherit" and entry["model"] and fm_model != entry["model"]:
            errors.append(f"subagents.json: agent '{name}' model '{entry['model']}' differs from {path.name} model '{fm_model}'")
    return entries


# --- AJR / ADP / team cross-checks --------------------------------------------------------------


def _find_ajr(feature_dir: Path, ref: str, name: str, ajr_records: list[tuple[Path, dict]]) -> tuple[Path, dict] | None:
    ref_path = (feature_dir / ref).resolve() if ref else None
    for ap, adata in ajr_records:
        if ref_path and ap.resolve() == ref_path:
            return ap, adata
    for ap, adata in ajr_records:
        if adata.get("agent_name") == name:
            return ap, adata
    return None


def _check_ladder(label: str, ajr: dict, chosen: str | None, errors: list[str]) -> None:
    """The chosen approach must follow from rejecting every simpler one (minimal justified autonomy)."""
    if chosen not in AUTONOMY_LADDER:
        return
    verdicts: dict[str, list] = {}
    for alt in ajr.get("alternatives_evaluated", []):
        verdicts.setdefault(alt.get("approach"), []).append(alt.get("sufficient"))
    for appr in AUTONOMY_LADDER[: AUTONOMY_LADDER.index(chosen)]:
        if False not in verdicts.get(appr, []):
            errors.append(f"{label}: chose '{chosen}' without evaluating simpler '{appr}' as insufficient")
    if verdicts.get(chosen) and True not in verdicts[chosen]:
        errors.append(f"{label}: chose '{chosen}' but evaluated it as insufficient")


def _check_agent_contracts(
    feature_dir: Path,
    decisions_data: dict | None,
    subagents_data: dict | None,
    ajr_records: list[tuple[Path, dict]],
    adp_records: list[tuple[Path, dict]],
    team_records: list[tuple[Path, dict]],
    fit_ids: set[str] | None,
    errors: list[str],
    warnings: list[str],
) -> None:
    roster = subagents_data.get("roster", []) if subagents_data else []
    by_name = {r.get("name"): r for r in roster}
    team_names = {t.get("name") for _, t in team_records}
    adr_ids = {d.get("id") for d in (decisions_data or {}).get("decisions", [])}

    adp_by_agent: dict[str, tuple[Path, dict]] = {}
    for p, a in adp_records:
        n = a.get("agent_name")
        if n in adp_by_agent:
            errors.append(f"{p.name}: second adp for agent '{n}' (one ajr+adp pair per agent)")
        adp_by_agent[n] = (p, a)

    for p, j in ajr_records:
        if j.get("verdict") == "agent_justified" and not (j.get("approver") or "").strip():
            errors.append(f"{p.name}: verdict agent_justified needs a named approver")
        if decisions_data and j.get("adr_ref") not in adr_ids:
            errors.append(f"{p.name}: adr_ref {j.get('adr_ref')} is not in decisions.json")

    writers = [r.get("name") for r in roster if r.get("mode") == "writer"]
    members = {m for _, t in team_records for m in t.get("members", [])}
    if len(writers) >= 2 or team_records:
        for n in sorted(set(writers) | members):
            if n not in adp_by_agent:
                errors.append(f"agent '{n}': >=2 writers or an agent team need an ajr+adp pair for every writer and team member")

    for n, (p, a) in adp_by_agent.items():
        tier = a.get("authority", {}).get("tier", "")
        coord = a.get("coordination", {})
        found = _find_ajr(feature_dir, a.get("ajr_ref", ""), n, ajr_records)
        if not found or found[1].get("verdict") != "agent_justified":
            errors.append(f"{p.name}: adp requires approved ajr with verdict=agent_justified")
        else:
            jp, j = found
            if AUTHORITY_ORDER.get(tier, 0) > AUTHORITY_ORDER.get(j.get("minimal_autonomy_level"), 0):
                errors.append(f"{p.name}: authority tier '{tier}' exceeds {jp.name} minimal_autonomy_level '{j.get('minimal_autonomy_level')}'")
            _check_ladder(jp.name, j, MODE_TO_APPROACH.get(coord.get("mode")), errors)
        if fit_ids is not None:
            for fid in a.get("assurance", {}).get("fitness_refs", []):
                if fid not in fit_ids:
                    errors.append(f"{p.name}: references missing fitness id {fid}")
        else:
            errors.append(f"{p.name}: assurance.fitness_refs need a fitness.json")
        if tier == "autonomous" and not (coord.get("escalation_target") or "").strip():
            errors.append(f"{p.name}: autonomous authority requires non-empty coordination.escalation_target")
        scope = a.get("scope", "coding")
        for peer in coord.get("peers", []):
            if peer not in by_name and peer not in team_names and not (scope == "product" and peer in adp_by_agent):
                errors.append(f"{p.name}: peer '{peer}' is not a roster agent or team")

        r = by_name.get(n)
        if scope == "product" and r is None:
            continue
        if roster and r is None:
            errors.append(f"{p.name}: agent '{n}' is not in the subagents.json roster")
        if not r:
            continue
        if not r.get("authority_tier"):
            warnings.append(f"subagents.json: '{n}' has no authority_tier (adp says '{tier}')")
        elif r["authority_tier"] != tier:
            errors.append(f"{p.name}: authority tier '{tier}' differs from roster authority_tier '{r['authority_tier']}' for '{n}'")
        if r.get("mode") == "readonly" and AUTHORITY_ORDER.get(tier, 0) > AUTHORITY_ORDER["propose"]:
            errors.append(f"{p.name}: readonly agent '{n}' cannot have authority tier '{tier}'")
        evo = a.get("evolution", {})
        if evo.get("model_pin", "") != _roster_model(r):
            errors.append(f"{p.name}: evolution.model_pin '{evo.get('model_pin', '')}' differs from roster model '{_roster_model(r)}' for '{n}'")
        if evo.get("provider") and r.get("provider") and evo["provider"] != r["provider"]:
            errors.append(f"{p.name}: evolution.provider '{evo['provider']}' differs from roster provider '{r['provider']}' for '{n}'")
        for w in a.get("information_memory", {}).get("writes", []):
            if not any(_glob_covers(o, w) for o in r.get("owns", [])):
                errors.append(f"{p.name}: writes '{w}' is outside roster owns {r.get('owns', [])} for '{n}'")

    for p, t in team_records:
        tn = t.get("name")
        mem = t.get("members", [])
        for m in mem:
            if m not in by_name:
                errors.append(f"{p.name}: member '{m}' is not in the subagents.json roster")
        judge = t.get("judge", {})
        if judge.get("name") in mem:
            errors.append(f"{p.name}: judge '{judge.get('name')}' must not be a team member")
        member_models = {_roster_model(by_name[m]) for m in mem if m in by_name}
        if judge.get("model") in member_models:
            errors.append(f"{p.name}: judge model '{judge.get('model')}' must differ from member models {sorted(member_models)}")
        found = _find_ajr(feature_dir, t.get("ajr_ref", ""), tn, ajr_records)
        if not found or found[1].get("verdict") != "agent_justified":
            errors.append(f"{p.name}: team '{tn}' requires its own ajr with verdict=agent_justified")
        else:
            _check_ladder(found[0].name, found[1], "agent_team", errors)
        for m in mem:
            if m not in adp_by_agent:
                continue
            mp, ma = adp_by_agent[m]
            coord = ma.get("coordination", {})
            if coord.get("mode") not in ("agent_team", "swarm"):
                errors.append(f"{mp.name}: team member '{m}' must use coordination.mode agent_team or swarm")
            extra = set(coord.get("peers", [])) - set(mem) - {tn}
            if extra:
                errors.append(f"{mp.name}: peers {sorted(extra)} are outside team '{tn}'")
            if coord.get("max_rounds", 0) > t.get("max_rounds", 0):
                errors.append(f"{mp.name}: max_rounds {coord.get('max_rounds')} exceeds team '{tn}' max_rounds {t.get('max_rounds')}")


# --- Lock (Human Gate 1) ------------------------------------------------------------------------


def _load_lock(feature_dir: Path) -> dict | None:
    lp = feature_dir / LOCK_NAME
    return json.loads(lp.read_text(encoding="utf-8")) if lp.is_file() else None


def _locked_files(feature_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for jp in sorted(feature_dir.glob("*.json")):
        if jp.name == LOCK_NAME:
            continue
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("kind") in LOCKED_KINDS:
            out[jp.name] = "sha256:" + sha256_file(jp)
    return out


AMEND_HINT = " (change it through a new approved ADR, then contracts.py freeze --amend ADR-###)"


def _check_lock(feature_dir: Path, lock: dict, entries: list[dict], errors: list[str]) -> None:
    cur, old = _locked_files(feature_dir), lock.get("hashes", {})
    for n in sorted(set(old) | set(cur)):
        if n not in cur:
            errors.append(f"lock drift: {n} was frozen but is missing{AMEND_HINT}")
        elif n not in old:
            errors.append(f"lock drift: {n} was added after freeze{AMEND_HINT}")
        elif cur[n] != old[n]:
            errors.append(f"lock drift: {n} changed after freeze{AMEND_HINT}")
    locked = {a["name"]: a for a in lock.get("agents", [])}
    for e in entries:
        la = locked.get(e["name"])
        if la is None:
            continue  # roster changes already show up as subagents.json drift
        for k in ("agent_file", "agent_sha", "tools"):
            if la.get(k) != e.get(k):
                errors.append(f"lock drift: agent '{e['name']}' definition ({k}) changed after freeze{AMEND_HINT}")
                break


def _latest_after(paths: list[Path], prefix: str, since: str) -> Path | None:
    hits = [p for p in sorted(paths) if p.stem.startswith(prefix) and p.stem[len(prefix):] >= since]
    return hits[-1] if hits else None


def _reverify_evidence(feature_dir: Path, lock: dict) -> str | None:
    since = lock.get("frozen_at", "")
    rep = _latest_after(list((feature_dir / "reports").glob("fitness-*.json")), "fitness-", since)
    if not rep or not json.loads(rep.read_text(encoding="utf-8")).get("ok"):
        return "no passing fitness report since the last freeze (run run_fitness.py)"
    rev = _latest_after(list((feature_dir / "reviews").glob("review-*.json")), "review-", since)
    if not rev:
        return "no contract-auditor review since the last freeze (run contracts.py audit-prep, then the auditor)"
    data = json.loads(rev.read_text(encoding="utf-8"))
    if data.get("kind") != "review" or data.get("verdict") != "pass":
        return f"latest review {rev.name} is not verdict=pass"
    return None

def _render_decisions_md(decisions_data: dict, src_hash: str) -> str:
    lines = [_header_for("decisions.json", src_hash)]
    lines.append(f"# Decisions: {decisions_data.get('feature', '')} (v{decisions_data.get('version', '')})\n")
    for d in decisions_data.get("decisions", []):
        ex = d.get("executor", {})
        ex_str = ex.get("type", "") + (f" ({ex['name']})" if ex.get("name") else "")
        lines.append(f"## {d['id']}: {d['title']}")
        lines.append(f"- **Topic:** {d.get('topic')} (Domain {d.get('domain_ref')}) | **Status:** {d.get('status')}")
        if (d.get("plain_summary") or "").strip():
            lines.append(f"- **Summary:** {d['plain_summary'].strip()}")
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
            agents = sorted({o for o in row.get("owners", {}).values() if o})
            lines.append(
                f"- **{row['adr']}**: tasks={row['tasks'] or ['NONE']}, agents={agents or ['orchestrator']}, "
                f"fitness={row['fitness'] or ['NONE']}"
            )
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


TASK_OWNER_RE = re.compile(r"(?<![\w.])@([A-Za-z0-9][A-Za-z0-9_.-]*)")


def _task_owner(line: str) -> list[str]:
    return TASK_OWNER_RE.findall(line)


def _check_tasks(tasks_path: Path, adr_ids: set[str], roster: list[dict], errors: list[str]) -> None:
    """Each task names its ADR(s) and, once there are >=2 writers, its owner `@agent`."""
    by_name = {r.get("name"): r for r in roster}
    writers = [r for r in roster if r.get("mode") == "writer"]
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
        owners = _task_owner(line)
        if len(owners) > 1:
            errors.append(f"tasks.md:{idx}: task {tid} has more than one @owner {owners}")
        owner = owners[0] if owners else None
        if owner and owner not in by_name:
            errors.append(f"tasks.md:{idx}: task {tid} owner @{owner} is not in the subagents.json roster")
        if not owner and len(writers) >= 2:
            errors.append(f"tasks.md:{idx}: task {tid} needs an @owner (roster has >=2 writers)")
        r = by_name.get(owner)
        if not r or r.get("mode") != "writer":
            continue
        for path in re.findall(r"`([^`\s]*/[^`\s]*)`", line):
            if any(_globs_overlap(f, path) for f in r.get("forbidden", [])):
                errors.append(f"tasks.md:{idx}: task {tid} path `{path}` is forbidden for @{owner}")
            for w in writers:
                if w is not r and any(_globs_overlap(o, path) for o in w.get("owns", [])):
                    errors.append(f"tasks.md:{idx}: task {tid} path `{path}` is owned by @{w.get('name')}, not @{owner}")


def cmd_validate(feature_dir: Path, check_lock: bool = True) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    loaded: dict[str, dict] = {}
    ajr_records: list[tuple[Path, dict]] = []
    adp_records: list[tuple[Path, dict]] = []
    team_records: list[tuple[Path, dict]] = []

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
            elif kind == "team":
                team_records.append((jp, data))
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

    _check_agent_contracts(
        feature_dir, decisions_data, subagents_data, ajr_records, adp_records, team_records,
        fit_ids if fitness_data else None, errors, warnings,
    )
    roster = subagents_data.get("roster", []) if subagents_data else []
    agent_entries = _agent_lock_entries(feature_dir, roster, errors, warnings)

    tasks_path = feature_dir / "tasks.md"
    if tasks_path.is_file():
        _check_tasks(tasks_path, adr_ids, roster, errors)

    if check_lock:
        lock = _load_lock(feature_dir)
        if lock is not None:
            _check_lock(feature_dir, lock, agent_entries, errors)
            if lock.get("reverify_required"):
                warnings.append(f"REVERIFY pending after amend for {lock['reverify_required']}")

    clar_data = loaded.get("clarifications.json")
    if clar_data and clar_data.get("ready_for_adr") is False and decisions_data:
        if any(d.get("status") == "approved" for d in decisions_data.get("decisions", [])):
            warnings.append("clarifications.json has ready_for_adr=false while decisions.json contains approved ADRs")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "agents": agent_entries}


def cmd_trace(feature_dir: Path) -> dict:
    dec_path = feature_dir / "decisions.json"
    dec_data = json.loads(dec_path.read_text(encoding="utf-8")) if dec_path.is_file() else {"decisions": []}
    fit_path = feature_dir / "fitness.json"
    fit_data = json.loads(fit_path.read_text(encoding="utf-8")) if fit_path.is_file() else {"checks": []}
    tasks_path = feature_dir / "tasks.md"

    adr_to_tasks: dict[str, list[str]] = {d["id"]: [] for d in dec_data.get("decisions", [])}
    tasks_without_adr: list[str] = []
    task_owner: dict[str, str | None] = {}
    if tasks_path.is_file():
        for line in tasks_path.read_text(encoding="utf-8").splitlines():
            m = re.search(r"\b(T\d{3})\b", line)
            if not m:
                continue
            tid = m.group(1)
            owners = _task_owner(line)
            task_owner[tid] = owners[0] if owners else None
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
        tids = adr_to_tasks.get(aid, [])
        matrix.append({
            "adr": aid,
            "title": d.get("title", ""),
            "tasks": tids,
            "owners": {t: task_owner.get(t) for t in tids},
            "fitness": fits,
        })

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


def _record_checkpoint(
    feature_dir: Path,
    *,
    phase: str,
    step: str,
    status: str,
    note: str,
    model: str | None,
    agent: str = "orchestrator",
    next_action: str | None = None,
    artifacts: list[str] | None = None,
    blockers: list[str] | None = None,
) -> dict:
    """Append one journal entry and update state.json (the shared write path for checkpoint/freeze)."""
    feature_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    head = _git_head(feature_dir)
    state_path = feature_dir / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else None
    # Never overwrite a known model with "unknown" when a caller omits --model.
    model = model or (state or {}).get("model") or "unknown"

    entry = {
        "kind": "journal_entry",
        "ts": now,
        "phase": phase,
        "step": step,
        "status": status,
        "note": note,
        "artifacts": artifacts or [],
        "model": model,
        "agent": agent,
        "git_head": head,
    }
    journal_path = feature_dir / "journal.jsonl"
    with open(journal_path, "a", encoding="utf-8") as jf:
        jf.write(json.dumps(entry, ensure_ascii=False) + "\n")

    if state is None:
        state = {
            "kind": "state",
            "feature": feature_dir.name,
            "phase": phase,
            "last_step": step,
            "next_action": next_action or "",
            "blockers": [],
            "model": model,
            "git_head": head,
            "updated_at": now,
            "counters": {"tasks_done": 0, "tasks_blocked": 0},
        }

    state["phase"] = phase
    state["last_step"] = step
    if next_action is not None:
        state["next_action"] = next_action
    if blockers is not None:
        state["blockers"] = blockers
    if agent == "orchestrator":
        state["model"] = model
    state["git_head"] = head
    state["updated_at"] = now

    counters = state.setdefault("counters", {"tasks_done": 0, "tasks_blocked": 0})
    if re.match(r"^T\d+", step):
        if status == "done":
            counters["tasks_done"] = int(counters.get("tasks_done", 0)) + 1
        elif status == "blocked":
            counters["tasks_blocked"] = int(counters.get("tasks_blocked", 0)) + 1

    atomic_write_text(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    render_single_json(state_path)
    return {"ok": True, "state_path": str(state_path), "journal_path": str(journal_path), "state": state}


def _checkpoint_refusal(feature_dir: Path, args: argparse.Namespace, lock: dict | None) -> str | None:
    """Spec-driven gate: post-freeze phases need a lock, and every frozen run stays on its locked models."""
    if lock is None:
        if args.phase in POST_FREEZE_PHASES:
            return f"phase '{args.phase}' comes after Human Gate 1: run contracts.py freeze first"
        return None
    agent = args.agent or "orchestrator"
    if agent == "orchestrator":
        want = lock.get("orchestrator", {})
    else:
        want = next((a for a in lock.get("agents", []) if a.get("name") == agent), None)
        if want is None:
            return f"agent '{agent}' is not in lock.json{AMEND_HINT}"
    if not args.model:
        return f"contracts are frozen: pass --model (locked model for '{agent}' is '{want.get('model')}')"
    if args.model != want.get("model"):
        return f"model '{args.model}' is not the locked model '{want.get('model')}' for '{agent}'{AMEND_HINT}"
    if args.provider and want.get("provider") and args.provider != want["provider"]:
        return f"provider '{args.provider}' is not the locked provider '{want['provider']}' for '{agent}'{AMEND_HINT}"
    if args.status != "done":
        return None
    drift: list[str] = []
    sub_path = feature_dir / "subagents.json"
    roster = json.loads(sub_path.read_text(encoding="utf-8")).get("roster", []) if sub_path.is_file() else []
    _check_lock(feature_dir, lock, _agent_lock_entries(feature_dir, roster, [], []), drift)
    if drift:
        return "; ".join(drift[:3])
    if args.step == "reverify":
        return _reverify_evidence(feature_dir, lock)
    if lock.get("reverify_required"):
        return (
            f"re-verification pending for {lock['reverify_required']}: run run_fitness.py and the contract-auditor, "
            "then checkpoint --step reverify --status done"
        )
    return None


def cmd_checkpoint(args: argparse.Namespace) -> tuple[dict, int]:
    feature_dir = Path(args.feature_dir).resolve()
    lock = _load_lock(feature_dir)
    refusal = _checkpoint_refusal(feature_dir, args, lock)
    if refusal:
        return {"ok": False, "error": refusal}, 1
    blockers = args.blocker
    if lock is not None and args.step == "reverify" and args.status == "done":
        lock["reverify_required"] = []
        atomic_write_text(feature_dir / LOCK_NAME, json.dumps(lock, indent=2, ensure_ascii=False) + "\n")
        state_path = feature_dir / "state.json"
        if blockers is None and state_path.is_file():
            old = json.loads(state_path.read_text(encoding="utf-8")).get("blockers", [])
            blockers = [b for b in old if not b.startswith("REVERIFY")]
    res = _record_checkpoint(
        feature_dir,
        phase=args.phase,
        step=args.step,
        status=args.status,
        note=args.note,
        model=args.model,
        agent=args.agent or "orchestrator",
        next_action=args.next,
        artifacts=args.artifact,
        blockers=blockers,
    )
    return res, 0


def cmd_freeze(feature_dir: Path, approved_by: str, model: str, provider: str | None, amend: str | None) -> tuple[dict, int]:
    """Human Gate 1: hash the contracts and pin the orchestrator and every roster agent (model, tools, file)."""
    lock_path = feature_dir / LOCK_NAME
    old = _load_lock(feature_dir)
    if old and not amend:
        return {"ok": False, "error": "contracts are already frozen; add an approved ADR and run freeze --amend ADR-###"}, 1
    if amend and not old:
        return {"ok": False, "error": "--amend needs an existing lock.json; run freeze without --amend first"}, 1
    if not approved_by.strip():
        return {"ok": False, "error": "--approved-by must name the human who passed Gate 1"}, 1
    dec_path = feature_dir / "decisions.json"
    if not dec_path.is_file():
        return {"ok": False, "error": f"decisions.json not found in {feature_dir}"}, 1
    val = cmd_validate(feature_dir, check_lock=False)
    if not val["ok"]:
        return {"ok": False, "error": "validate failed; fix the contracts before freeze", "errors": val["errors"]}, 1
    dec = json.loads(dec_path.read_text(encoding="utf-8"))
    proposed = [d["id"] for d in dec.get("decisions", []) if d.get("status") == "proposed"]
    if proposed:
        return {"ok": False, "error": f"Human Gate 1 not passed: ADRs still proposed {proposed}"}, 1
    if amend:
        adr = next((d for d in dec.get("decisions", []) if d.get("id") == amend), None)
        if not adr or adr.get("status") != "approved":
            return {"ok": False, "error": f"--amend {amend} must name an approved ADR in decisions.json"}, 1

    teams = []
    for jp in sorted(feature_dir.glob("*.json")):
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("kind") == "team":
            teams.append(data.get("name"))

    lock = {
        "kind": "lock",
        "feature": dec.get("feature", feature_dir.name),
        "version": (old.get("version", 0) + 1) if old else 1,
        "frozen_at": _ts_now(),
        "approved_by": approved_by,
        "amended_by": amend,
        "git_head": _git_head(feature_dir),
        "orchestrator": {"provider": provider or "", "model": model},
        "hashes": _locked_files(feature_dir),
        "agents": val["agents"],
        "teams": teams,
        "reverify_required": [],
    }
    if old:
        changed = set(old.get("reverify_required", []))
        if old.get("orchestrator") != lock["orchestrator"]:
            changed.add("orchestrator")
        if old.get("hashes") != lock["hashes"]:
            changed.add("contracts")
        old_agents = {a["name"]: a for a in old.get("agents", [])}
        for a in lock["agents"]:
            o = old_agents.get(a["name"])
            if o is None or any(o.get(k) != a.get(k) for k in ("provider", "model", "agent_sha", "tools", "authority_tier", "owns")):
                changed.add(a["name"])
        lock["reverify_required"] = sorted(changed)
        with open(feature_dir / LOCK_HISTORY_NAME, "a", encoding="utf-8") as hf:
            hf.write(json.dumps(old, ensure_ascii=False) + "\n")
    atomic_write_text(lock_path, json.dumps(lock, indent=2, ensure_ascii=False) + "\n")

    state_path = feature_dir / "state.json"
    blockers = json.loads(state_path.read_text(encoding="utf-8")).get("blockers", []) if state_path.is_file() else []
    blockers = [b for b in blockers if not b.startswith("REVERIFY")]
    if lock["reverify_required"]:
        blockers.append(f"REVERIFY {lock['reverify_required']}: run run_fitness.py + contract-auditor, then checkpoint --step reverify")
    _record_checkpoint(
        feature_dir,
        phase="freeze",
        step=f"amend:{amend}" if amend else "freeze",
        status="done",
        note=f"lock v{lock['version']} approved by {approved_by}",
        model=model,
        artifacts=[str(lock_path)],
        blockers=blockers,
    )
    return {"ok": True, "lock_path": str(lock_path), "lock": lock}, 0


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
        revs = sorted(reviews_dir.glob("review-*.json"))
        if revs:
            latest_review = str(revs[-1])

    val = cmd_validate(feature_dir)
    lock = _load_lock(feature_dir)
    warnings: list[str] = []
    if lock:
        want = lock.get("orchestrator", {}).get("model")
        if model and model != want:
            warnings.append(f"MODEL CHANGED: '{model}' is not the locked orchestrator model '{want}'; switch back or amend{AMEND_HINT}")
        if lock.get("reverify_required"):
            warnings.append(f"REVERIFY pending for {lock['reverify_required']}: run run_fitness.py + contract-auditor first")
        drift = sum(1 for e in val["errors"] if e.startswith("lock drift"))
        if drift:
            warnings.append(f"{drift} lock drift error(s): contracts or agents changed after freeze")
    elif model and state.get("model") and model != state.get("model"):
        warnings.append("MODEL CHANGED: run run_fitness.py + contract-auditor before continuing")
    cur_head = _git_head(feature_dir)
    if state.get("git_head") and cur_head != "unknown" and cur_head != state.get("git_head"):
        warnings.append("git HEAD differs from state.git_head: re-run fitness")
    stale_count = sum(1 for e in val["errors"] if "rendered markdown" in e)
    if stale_count:
        warnings.append(f"{stale_count} missing/stale rendered markdown file(s)")
    if val["errors"]:
        warnings.append(f"validate errors count: {len(val['errors'])}")

    lock_summary = None
    if lock:
        lock_summary = {
            "version": lock.get("version"),
            "frozen_at": lock.get("frozen_at"),
            "approved_by": lock.get("approved_by"),
            "orchestrator": lock.get("orchestrator"),
            "agents": {a["name"]: a.get("model") for a in lock.get("agents", [])},
            "reverify_required": lock.get("reverify_required", []),
        }

    payload = {
        "feature": state.get("feature", feature_dir.name),
        "phase": state.get("phase", "unknown"),
        "last_step": state.get("last_step", "none"),
        "next_action": state.get("next_action", ""),
        "blockers": state.get("blockers", []),
        "last_journal": last_entries,
        "lock": lock_summary,
        "pointers": {
            "decisions": str(feature_dir / "decisions.json") if (feature_dir / "decisions.json").is_file() else None,
            "fitness": str(feature_dir / "fitness.json") if (feature_dir / "fitness.json").is_file() else None,
            "tasks": str(feature_dir / "tasks.md") if (feature_dir / "tasks.md").is_file() else None,
            "lock": str(feature_dir / LOCK_NAME) if lock else None,
            "latest_review": latest_review,
        },
        "warnings": warnings,
    }

    lines = [
        f"RESUME {payload['feature']} | phase={payload['phase']} | last={payload['last_step']}",
        f"Next: {payload['next_action'] or '(none)'}",
        f"Blockers: {', '.join(payload['blockers']) or 'none'}",
    ]
    if lock_summary:
        orch = lock_summary["orchestrator"] or {}
        agents = ", ".join(f"{k}={v}" for k, v in lock_summary["agents"].items()) or "none"
        lines.append(
            f"Lock v{lock_summary['version']} ({lock_summary['approved_by']}): "
            f"orchestrator={orch.get('provider') or '-'}/{orch.get('model')}; agents: {agents}"
        )
    else:
        lines.append("Lock: none (contracts not frozen; run contracts.py freeze at Human Gate 1)")
    if warnings:
        lines.append("Warnings:")
        lines.extend(f"  - {w}" for w in warnings)
    lines.append("Pointers: " + ", ".join(f"{k}={v}" for k, v in payload["pointers"].items() if v))
    if last_entries:
        lines.append("Recent journal:")
        for e in last_entries:
            who = f"{e.get('agent')}@{e.get('model')}" if e.get("agent") else e.get("model")
            lines.append(f"  - [{e.get('ts', '')}] {e.get('phase')}/{e.get('step')}={e.get('status')} ({who}): {e.get('note', '')}")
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
    lock = _load_lock(feature_dir)
    locked = next((a for a in (lock or {}).get("agents", []) if a.get("name") == role), None)
    if locked:
        brief_lines.append(
            f"- Locked (v{lock.get('version')}): provider={locked.get('provider') or '-'}, model={locked.get('model')}, "
            f"tools={locked.get('tools') if locked.get('tools') is not None else 'orchestrator'}"
        )
        brief_lines.append(
            f"- Checkpoint as: contracts.py checkpoint <feature_dir> --agent {role} --model {locked.get('model')} ..."
        )
    brief_lines.append(f"- Return ONLY JSON matching: {envelope_schema}")
    text = "\n".join(brief_lines)
    byte_len = len(text.encode("utf-8"))
    if byte_len > 4096:
        return {"ok": False, "error": f"Brief exceeds 4096 bytes ({byte_len})", "bytes": byte_len}, 1
    return {"ok": True, "role": role, "bytes": byte_len, "brief": text}, 0


def cmd_audit_prep(feature_dir: Path, repo_override: Path | None = None) -> dict:
    """Run the deterministic checks for a readonly auditor and collect them in one file it can read.

    The auditor then needs no shell or write tool: it reads the file and returns review JSON, and the
    orchestrator writes it to `review_output`.
    """
    ts = _ts_now()
    val = cmd_validate(feature_dir)
    tr = cmd_trace(feature_dir)
    fit_section = "fitness.json not found"
    if (feature_dir / "fitness.json").is_file():
        rf_path = Path(__file__).resolve().parent / "run_fitness.py"
        spec = importlib.util.spec_from_file_location("wf_run_fitness", rf_path)
        rf = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(rf)
        report, _ = rf.run_fitness(feature_dir)
        fit_section = json.dumps(report, indent=2, ensure_ascii=False)
    lock = _load_lock(feature_dir)
    base = (lock or {}).get("git_head") or "HEAD"
    if base == "unknown":
        base = "HEAD"
    repo = repo_override.resolve() if repo_override else _repo_root_for(feature_dir)

    def _git(*a: str) -> str:
        try:
            res = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, timeout=30, check=False)
            return res.stdout if res.returncode == 0 else f"(git {' '.join(a)} failed: {res.stderr.strip()[:300]})"
        except Exception as exc:
            return f"(git unavailable: {exc})"

    diff = _git("diff", base)
    if len(diff) > 200_000:
        diff = diff[:200_000] + "\n... (truncated at 200000 chars)"
    out = feature_dir / "reviews" / f"audit-input-{ts}.md"
    body = [
        f"# Audit input {ts}",
        f"- Feature: `{feature_dir}`",
        f"- Repo: `{repo}`",
        f"- Diff base: `{base}` ({'lock git_head' if lock else 'HEAD'})",
        "\n## validate\n```json\n" + json.dumps({k: val[k] for k in ("ok", "errors", "warnings")}, indent=2, ensure_ascii=False) + "\n```",
        "\n## trace\n```json\n" + json.dumps(tr["trace"], indent=2, ensure_ascii=False) + "\n```",
        "\n## fitness\n```json\n" + fit_section + "\n```",
        "\n## git status --short\n```\n" + _git("status", "--short") + "\n```",
        "\n## git diff --stat\n```\n" + _git("diff", "--stat", base) + "\n```",
        "\n## git diff\n```diff\n" + diff + "\n```",
        "",
    ]
    atomic_write_text(out, "\n".join(body))
    return {
        "ok": True,
        "audit_input": str(out),
        "review_output": str(feature_dir / "reviews" / f"review-{ts}.json"),
    }


def _short_text(text: str, limit: int = 140) -> str:
    s = " ".join(str(text).split())
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return (cut or s[:limit]) + "..."


def _load_optional_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def cmd_mindmap_md(feature_dir: Path, mode: str = "human") -> dict:
    dec_path = feature_dir / "decisions.json"
    if not dec_path.is_file():
        raise FileNotFoundError(f"decisions.json not found in {feature_dir}")
    data = json.loads(dec_path.read_text(encoding="utf-8"))

    fit_data = _load_optional_json(feature_dir / "fitness.json") or {}
    fit_map: dict[str, str] = {}
    for c in fit_data.get("checks", []):
        cid = c.get("id")
        if cid:
            fit_map[cid] = c.get("description") or c.get("name") or c.get("title") or ""

    sub_data = _load_optional_json(feature_dir / "subagents.json") or {}
    roster = sub_data.get("roster", [])

    lines = [f"# {data.get('feature', feature_dir.name)}"]
    if mode == "tech":
        for d in data.get("decisions", []):
            title = d.get("title") or d["topic"]
            lines.append(f"- {d['id']} {d['topic']}: {title}")
            if d.get("choice"):
                lines.append(f"  - choice: {d['choice']}")
            for c in d.get("constraints", []):
                lines.append(f"  - constraint: {c}")
            if d.get("hitl"):
                lines.append(f"  - HITL: {d['hitl']}")
            for fid in d.get("fitness", []):
                desc = fit_map.get(fid, "")
                lines.append(f"  - {fid}: {desc}" if desc else f"  - {fid}")
        if data.get("negative_scope"):
            lines.append("- negative_scope")
            for item in data["negative_scope"]:
                lines.append(f"  - {item}")
        if data.get("replan_if"):
            lines.append("- replan_if")
            for item in data["replan_if"]:
                lines.append(f"  - {item}")
    else:
        lines.append("- Decisions")
        for d in data.get("decisions", []):
            title = d.get("title") or d["topic"]
            status = d.get("status", "proposed")
            lines.append(f"  - **{d['id']} — {title}** ({d['topic']}, {status})")
            plain = (d.get("plain_summary") or "").strip()
            summary = plain if plain else _short_text(d.get("choice", ""), 140)
            if summary:
                lines.append(f"    - Summary: {summary}")
            if (d.get("context") or "").strip():
                lines.append(f"    - Why: {_short_text(d['context'], 140)}")
            ex = d.get("executor") or {}
            if ex:
                ex_str = ex.get("type", "")
                if ex.get("name"):
                    ex_str += f": {ex['name']}"
                if ex.get("tier"):
                    ex_str += f" ({ex['tier']})"
                lines.append(f"    - Owner: {ex_str}")
            if d.get("hitl"):
                lines.append(f"    - Human approval (HITL): {_short_text(str(d['hitl']), 120)}")
            cs = d.get("constraints", [])
            if cs:
                lines.append("    - Guardrails")
                for c in cs[:3]:
                    lines.append(f"      - {_short_text(c, 120)}")
                if len(cs) > 3:
                    lines.append(f"      - (+{len(cs) - 3} more in decisions.md)")
            fits = d.get("fitness", [])
            if fits:
                lines.append("    - Verification")
                for fid in fits:
                    desc = fit_map.get(fid, "")
                    lines.append(f"      - {fid}: {_short_text(desc, 90)}" if desc else f"      - {fid}")

        if data.get("negative_scope"):
            lines.append("- Out of scope (do not touch)")
            for item in data["negative_scope"]:
                lines.append(f"  - {_short_text(item, 120)}")

        if roster:
            lines.append("- Agents & permissions")
            for r in roster:
                name = r.get("name", "?")
                rmode = r.get("mode", "")
                tier = r.get("authority_tier", "")
                model = _roster_model(r)
                parts = [p for p in (rmode, tier, model) if p]
                if rmode == "writer" and r.get("owns"):
                    parts.append(f"owns: {', '.join(r['owns'])}")
                lines.append(f"  - **{name}**: {', '.join(parts)}")

        if data.get("replan_if"):
            lines.append("- Re-plan triggers")
            for item in data["replan_if"]:
                lines.append(f"  - {_short_text(item, 120)}")

    out_path = feature_dir / "mindmap" / "decisions.md"
    atomic_write_text(out_path, "\n".join(lines) + "\n")
    return {"ok": True, "mode": mode, "output": str(out_path)}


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

    try:
        caps = _load_tool_caps()
        caps_ok = all(caps.get(c) for c in ("read", "write", "shell"))
    except Exception:
        caps_ok = False
    checks.append({"name": "tool_capabilities", "ok": caps_ok})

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
    p_cp.add_argument("--model", default=None, help="Model actually running this step (required once frozen)")
    p_cp.add_argument("--provider", default=None)
    p_cp.add_argument("--agent", default=None, help="Roster agent name; default orchestrator")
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
    p_mm.add_argument("--mode", choices=["human", "tech"], default="human", help="human (default, concise for Gate 1) or tech (full technical details)")

    p_fr = sub.add_parser("freeze", help="Human Gate 1: write lock.json pinning contracts, agents and models")
    p_fr.add_argument("feature_dir")
    p_fr.add_argument("--approved-by", required=True)
    p_fr.add_argument("--model", required=True, help="Orchestrator model for the whole feature run")
    p_fr.add_argument("--provider", default=None)
    p_fr.add_argument("--amend", default=None, metavar="ADR-###", help="Re-freeze after an approved amending ADR")

    p_ap = sub.add_parser("audit-prep", help="Collect validate/trace/fitness/diff for a readonly auditor")
    p_ap.add_argument("feature_dir")
    p_ap.add_argument("--repo", default=None, help="Git repo/worktree to diff (default: repo containing feature_dir)")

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
            res, code = cmd_checkpoint(args)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return code
        if args.cmd == "freeze":
            res, code = cmd_freeze(Path(args.feature_dir).resolve(), args.approved_by, args.model, args.provider, args.amend)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return code
        if args.cmd == "audit-prep":
            res = cmd_audit_prep(Path(args.feature_dir).resolve(), Path(args.repo) if args.repo else None)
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
            res = cmd_mindmap_md(Path(args.feature_dir).resolve(), args.mode)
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
