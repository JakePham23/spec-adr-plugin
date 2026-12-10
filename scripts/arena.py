#!/usr/bin/env python3
"""ADR Arena helper for Claude Code (independent fan-out -> optional rebuttal -> blind cross-judge).

Claude Code has no script-driven agent runner, so the orchestrator spawns the agents with the Agent
tool and this script does every deterministic step around them:

  prepare     create arena/<run_id>/, frame.json and one prompt file per candidate
  candidates  validate raw/cand-<n>.json, write cand-<n>/candidate.json, write the rebuttal and judge prompts
  judge       validate raw/judge.json (+ raw/rebuttal-cand-<n>.json), write judge.json and result.json, render

The orchestrator writes raw agent output to arena/<run_id>/raw/ only after every agent of a step
has returned, so no candidate can read a peer's proposal. Python 3.10+ stdlib only.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import random
import sys

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

REBUTTAL_SCHEMA = {
    "type": "object",
    "required": ["candidate", "strengths", "weaknesses", "would_adopt"],
    "properties": {
        "candidate": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "weaknesses": {"type": "array", "items": {"type": "string"}},
        "would_adopt": {"type": "array", "items": {"type": "string"}},
    },
}


def _contracts():
    spec = importlib.util.spec_from_file_location("wf_contracts", PLUGIN_ROOT / "scripts" / "contracts.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _schema(name: str) -> dict:
    return json.loads((PLUGIN_ROOT / "schemas" / name).read_text(encoding="utf-8"))


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _fill(tmpl: str, mapping: dict[str, str]) -> str:
    for k, v in mapping.items():
        tmpl = tmpl.replace(k, v)
    return tmpl


def _template(name: str) -> str:
    return (PLUGIN_ROOT / "templates" / "prompts" / name).read_text(encoding="utf-8")


def cmd_prepare(a: argparse.Namespace) -> dict:
    # Cross-model judging is a rule, not a hint.
    if a.judge_model == "inherit" or a.judge_model == a.candidate_model:
        raise SystemExit(
            f"judge-model must be an explicit model different from candidate-model "
            f"(candidate-model={a.candidate_model!r}, judge-model={a.judge_model!r})"
        )
    if not 2 <= a.candidates <= 4:
        raise SystemExit("candidates must be 2-4")
    rubric = [r.strip() for r in a.rubric.split(",") if r.strip()]
    if not rubric:
        raise SystemExit("rubric needs at least one criterion")

    feature_dir = Path(a.feature_dir).resolve()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = feature_dir / "arena" / run_id
    if run_dir.exists():
        raise SystemExit(f"{run_dir} already exists; wait a second and retry")
    _write_json(run_dir / "frame.json", {
        "run_id": run_id, "question": a.question, "rubric": rubric, "candidates": a.candidates,
        "rebuttal": a.rebuttal, "candidate_model": a.candidate_model, "judge_model": a.judge_model,
        "feature_dir": str(feature_dir),
    })
    tmpl = _template("candidate.md")
    prompts = []
    for i in range(a.candidates):
        cid = f"cand-{i + 1}"
        p = run_dir / "prompts" / f"{cid}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_fill(tmpl, {
            "{{CANDIDATE_ID}}": cid, "{{RUN_ID}}": run_id, "{{QUESTION}}": a.question,
            "{{FEATURE_DIR}}": str(feature_dir), "{{PLUGIN_ROOT}}": str(PLUGIN_ROOT),
        }), encoding="utf-8")
        prompts.append({"candidate": cid, "prompt": str(p), "raw_output": str(run_dir / "raw" / f"{cid}.json")})
    return {
        "ok": True, "run_id": run_id, "run_dir": str(run_dir),
        "candidate_model": a.candidate_model, "judge_model": a.judge_model, "spawn": prompts,
        "next": "Spawn every candidate in ONE message (subagent_type wf-plan-adr:adr-candidate, model "
                f"{a.candidate_model}); after all return, write each JSON to its raw_output, then run "
                "`arena.py candidates <run_dir>`.",
    }


def cmd_candidates(a: argparse.Namespace) -> dict:
    run_dir = Path(a.run_dir).resolve()
    frame = _read_json(run_dir / "frame.json")
    C = _contracts()
    schema = _schema("arena-candidate.schema.json")
    valid: list[tuple[str, Path]] = []
    dropouts: dict[str, str] = {}
    for i in range(frame["candidates"]):
        cid = f"cand-{i + 1}"
        raw = run_dir / "raw" / f"{cid}.json"
        if not raw.is_file():
            dropouts[cid] = "no result"
            continue
        try:
            obj = _read_json(raw)
        except json.JSONDecodeError as exc:
            dropouts[cid] = f"invalid JSON: {exc}"
            continue
        if not isinstance(obj, dict):
            dropouts[cid] = "not an object"
            continue
        obj["run_id"], obj["candidate"] = frame["run_id"], cid
        errs = C.validate_against_schema(obj, schema)
        if errs:
            dropouts[cid] = "schema: " + "; ".join(errs[:3])
            continue
        cfile = run_dir / cid / "candidate.json"
        _write_json(cfile, obj)
        valid.append((cid, cfile))
    _write_json(run_dir / "dropouts.json", dropouts)
    if len(valid) < 2:
        return {"ok": False, "error": f"arena requires >=2 valid candidates, got {len(valid)}", "dropouts": dropouts}

    out: dict = {"ok": True, "run_dir": str(run_dir), "valid": [c for c, _ in valid], "dropouts": dropouts}
    if frame.get("rebuttal"):
        reb = []
        for cid, cfile in valid:
            peers = ", ".join(f"`{p}`" for o, p in valid if o != cid)
            p = run_dir / "prompts" / f"rebuttal-{cid}.md"
            p.write_text(
                f"You are `{cid}` in ADR Arena run `{frame['run_id']}`. Read your proposal `{cfile}` and the peer "
                f"proposals: {peers}.\nReturn ONLY a JSON object {{\"candidate\": \"{cid}\", \"strengths\": [...], "
                f"\"weaknesses\": [...], \"would_adopt\": [...]}} about the peer proposals. Do not write files.\n",
                encoding="utf-8",
            )
            reb.append({"candidate": cid, "prompt": str(p), "raw_output": str(run_dir / "raw" / f"rebuttal-{cid}.json")})
        out["rebuttal_spawn"] = reb

    order = list(valid)
    random.shuffle(order)  # mitigate position bias
    lines = [f"- `{cid}`: `{cfile}`" for cid, cfile in order]
    if frame.get("rebuttal"):
        lines += [f"- rebuttal of `{cid}`: `{run_dir / cid / 'rebuttal.json'}` (if present)" for cid, _ in order]
    jp = run_dir / "prompts" / "judge.md"
    jp.write_text(_fill(_template("judge.md"), {
        "{{RUN_ID}}": frame["run_id"], "{{QUESTION}}": frame["question"],
        "{{RUBRIC_LIST}}": "\n".join(f"- {r}" for r in frame["rubric"]),
        "{{CANDIDATE_PATHS}}": "\n".join(lines), "{{PLUGIN_ROOT}}": str(PLUGIN_ROOT),
    }), encoding="utf-8")
    out["judge_spawn"] = {"prompt": str(jp), "raw_output": str(run_dir / "raw" / "judge.json"), "model": frame["judge_model"]}
    out["next"] = (
        ("Spawn the rebuttals in ONE message (wf-plan-adr:adr-candidate, model " + frame["candidate_model"]
         + "), write them to their raw_output, run `arena.py rebuttals <run_dir>`; then ") if frame.get("rebuttal") else ""
    ) + ("spawn wf-plan-adr:adr-judge with model " + frame["judge_model"]
         + ", write its JSON to raw/judge.json and run `arena.py judge <run_dir>`.")
    return out


def cmd_rebuttals(a: argparse.Namespace) -> dict:
    run_dir = Path(a.run_dir).resolve()
    C = _contracts()
    written, rejected = [], {}
    for raw in sorted((run_dir / "raw").glob("rebuttal-cand-*.json")):
        cid = raw.stem.removeprefix("rebuttal-")
        try:
            obj = _read_json(raw)
        except json.JSONDecodeError as exc:
            rejected[cid] = f"invalid JSON: {exc}"
            continue
        errs = C.validate_against_schema(obj, REBUTTAL_SCHEMA)
        if errs or not (run_dir / cid / "candidate.json").is_file():
            rejected[cid] = "; ".join(errs[:3]) or "no valid candidate"
            continue
        _write_json(run_dir / cid / "rebuttal.json", obj)
        written.append(cid)
    return {"ok": True, "written": written, "rejected": rejected}


def cmd_judge(a: argparse.Namespace) -> dict:
    run_dir = Path(a.run_dir).resolve()
    frame = _read_json(run_dir / "frame.json")
    C = _contracts()
    schema = _schema("arena-judge.schema.json")
    obj = _read_json(run_dir / "raw" / "judge.json")
    obj["run_id"] = frame["run_id"]
    errs = C.validate_against_schema(obj, schema)
    valid = sorted(p.parent.name for p in run_dir.glob("cand-*/candidate.json"))
    if obj.get("recommended_base") not in valid:
        errs.append(f"recommended_base {obj.get('recommended_base')!r} is not one of {valid}")
    if errs:
        _write_json(run_dir / "judge.invalid.json", obj)
        return {"ok": False, "error": f"judge output invalid: {errs[:3]} (saved to judge.invalid.json)"}
    judge_out = run_dir / "judge.json"
    _write_json(judge_out, obj)
    dropouts = _read_json(run_dir / "dropouts.json") if (run_dir / "dropouts.json").is_file() else {}
    cands = [run_dir / c / "candidate.json" for c in valid]
    result = {
        "kind": "arena_result",
        "run_id": frame["run_id"],
        "envelopes": [{
            "status": "ok",
            "artifact_paths": [str(judge_out)] + [str(c) for c in cands],
            "summary": f"base={obj.get('recommended_base')}; {str(obj.get('verdict', ''))[:500]}",
            "open_questions": [],
        }],
        "judge_path": str(judge_out),
        "dropouts": sorted(dropouts),
    }
    result_path = run_dir / "result.json"
    _write_json(result_path, result)
    for p in [judge_out, result_path] + cands:
        C.render_single_json(p)
    return {"ok": True, "result": str(result_path), "judge": str(judge_out), "dropouts": dropouts}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="Create the run folder, frame.json and candidate prompts")
    p.add_argument("feature_dir")
    p.add_argument("--question", required=True)
    p.add_argument("--rubric", required=True, help="Comma-separated criteria (hidden from candidates)")
    p.add_argument("--candidates", type=int, default=3)
    p.add_argument("--rebuttal", action="store_true")
    p.add_argument("--candidate-model", default="sonnet")
    p.add_argument("--judge-model", default="opus")
    for name, hlp in (("candidates", "Validate raw candidates; write candidate.json and the judge prompt"),
                      ("rebuttals", "Validate raw rebuttals; write rebuttal.json"),
                      ("judge", "Validate raw/judge.json; write judge.json and result.json")):
        sub.add_parser(name, help=hlp).add_argument("run_dir")
    a = ap.parse_args()
    out = {"prepare": cmd_prepare, "candidates": cmd_candidates, "rebuttals": cmd_rebuttals, "judge": cmd_judge}[a.cmd](a)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
