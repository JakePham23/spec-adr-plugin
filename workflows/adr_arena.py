"""Dynamic workflow script for ADR Arena (Fan-out -> optional Rebuttal -> Cross-Judge).

Candidates and the judge have read tools only and return their full JSON objects; this script
validates them against the plugin schemas and writes every file itself. Candidate files are written
only after the whole fan-out has returned, so no candidate can read a peer's proposal.
"""

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import random

DEFAULT_PLUGIN_ROOT = (
    str(Path(__file__).resolve().parent.parent)
    if "__file__" in globals()
    else str(Path.home() / ".gemini" / "config" / "plugins" / "wf-plan-adr")
)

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


def _fill(tmpl: str, mapping: dict[str, str]) -> str:
    out = tmpl
    for k, v in mapping.items():
        out = out.replace(k, v)
    return out


def _load_contracts(plugin_root: Path):
    spec = importlib.util.spec_from_file_location("wf_contracts", plugin_root / "scripts" / "contracts.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


async def main() -> None:
    feature_dir = Path(args["feature_dir"]).resolve()
    question = args["question"]
    rubric = list(args["rubric"])
    n = int(args.get("candidates", 3))
    rebuttal = bool(args.get("rebuttal", False))
    candidate_type = args.get("candidate_type", "adr-candidate")
    judge_type = args.get("judge_type", "adr-judge")
    candidate_model = args.get("candidate_model", "inherit")
    judge_model = args.get("judge_model", "pro")
    plugin_root = Path(args.get("plugin_root", DEFAULT_PLUGIN_ROOT)).resolve()

    # Cross-model judging is a rule, not a hint.
    if judge_model == "inherit" or judge_model == candidate_model:
        raise RuntimeError(
            f"judge_model must be an explicit model different from candidate_model "
            f"(candidate_model={candidate_model!r}, judge_model={judge_model!r})"
        )
    if candidate_model == "inherit":
        log(f"candidate_model=inherit: the orchestrator's model must differ from judge_model {judge_model!r}")

    contracts = _load_contracts(plugin_root)
    cand_schema = json.loads((plugin_root / "schemas" / "arena-candidate.schema.json").read_text(encoding="utf-8"))
    judge_schema = json.loads((plugin_root / "schemas" / "arena-judge.schema.json").read_text(encoding="utf-8"))

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = feature_dir / "arena" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / "frame.json", {
        "run_id": run_id, "question": question, "rubric": rubric, "candidates": n,
        "candidate_model": candidate_model, "judge_model": judge_model,
    })

    cand_tmpl = (plugin_root / "templates" / "prompts" / "candidate.md").read_text(encoding="utf-8")
    judge_tmpl = (plugin_root / "templates" / "prompts" / "judge.md").read_text(encoding="utf-8")

    async def run_one_candidate(idx: int) -> dict:
        cid = f"cand-{idx + 1}"
        prompt = _fill(cand_tmpl, {
            "{{CANDIDATE_ID}}": cid,
            "{{RUN_ID}}": run_id,
            "{{QUESTION}}": question,
            "{{FEATURE_DIR}}": str(feature_dir),
            "{{PLUGIN_ROOT}}": str(plugin_root),
        })
        try:
            return await agent(
                prompt=prompt,
                schema=cand_schema,
                role=f"ADR candidate {idx + 1}",
                type_name=candidate_type,
                model=candidate_model,
            )
        except Exception as exc:
            return {"_error": f"{cid} failed: {str(exc)[:500]}"}

    phase("Fan out")
    results = await parallel(list(range(n)), run_one_candidate)

    # Write candidate files only now, after every candidate has returned.
    valid_candidates: list[tuple[str, Path]] = []
    dropouts: dict[str, str] = {}
    for idx, obj in enumerate(results):
        cid = f"cand-{idx + 1}"
        if not isinstance(obj, dict) or obj.get("_error"):
            dropouts[cid] = obj.get("_error", "no result") if isinstance(obj, dict) else "no result"
            continue
        obj["run_id"], obj["candidate"] = run_id, cid
        errs = contracts.validate_against_schema(obj, cand_schema)
        if errs:
            dropouts[cid] = "schema: " + "; ".join(errs[:3])
            continue
        cfile = run_dir / cid / "candidate.json"
        _write_json(cfile, obj)
        valid_candidates.append((cid, cfile))

    if len(valid_candidates) < 2:
        raise RuntimeError(f"Arena requires >=2 valid candidates, got {len(valid_candidates)} (dropouts={dropouts})")

    rebuttal_paths: list[Path] = []
    if rebuttal:
        phase("Rebuttal")

        async def run_rebuttal(item: tuple[str, Path]) -> tuple[str, dict | None]:
            cid, cfile = item
            peers = [str(p) for ocid, p in valid_candidates if ocid != cid]
            prompt = (
                f"You are `{cid}`. Read your proposal `{cfile}` and peer proposals: {', '.join(peers)}.\n"
                f"Return ONLY a JSON object {{\"candidate\": \"{cid}\", \"strengths\": [...], \"weaknesses\": [...], "
                f"\"would_adopt\": [...]}} about the peer proposals. Do not write files."
            )
            try:
                return cid, await agent(
                    prompt=prompt,
                    schema=REBUTTAL_SCHEMA,
                    role=f"ADR rebuttal {cid}",
                    type_name=candidate_type,
                    model=candidate_model,
                )
            except Exception:
                return cid, None

        for cid, obj in await parallel(list(valid_candidates), run_rebuttal):
            if isinstance(obj, dict) and not contracts.validate_against_schema(obj, REBUTTAL_SCHEMA):
                rp = run_dir / cid / "rebuttal.json"
                _write_json(rp, obj)
                rebuttal_paths.append(rp)

    phase("Judge")
    order = list(valid_candidates)
    random.shuffle(order)  # mitigate position bias
    cand_lines = [f"- `{cid}`: `{cfile}`" for cid, cfile in order]
    cand_lines.extend(f"- rebuttal: `{rp}`" for rp in rebuttal_paths)
    j_prompt = _fill(judge_tmpl, {
        "{{RUN_ID}}": run_id,
        "{{QUESTION}}": question,
        "{{RUBRIC_LIST}}": "\n".join(f"- {r}" for r in rubric),
        "{{CANDIDATE_PATHS}}": "\n".join(cand_lines),
        "{{PLUGIN_ROOT}}": str(plugin_root),
    })
    judge_obj = await agent(
        prompt=j_prompt,
        schema=judge_schema,
        role="ADR cross-judge",
        type_name=judge_type,
        model=judge_model,
    )
    judge_obj["run_id"] = run_id
    judge_errs = contracts.validate_against_schema(judge_obj, judge_schema)
    labels = {cid for cid, _ in valid_candidates}
    if judge_obj.get("recommended_base") not in labels:
        judge_errs.append(f"recommended_base {judge_obj.get('recommended_base')!r} is not one of {sorted(labels)}")
    judge_out = run_dir / "judge.json"
    if judge_errs:
        _write_json(run_dir / "judge.invalid.json", judge_obj)
        raise RuntimeError(f"judge output invalid: {judge_errs[:3]} (saved to judge.invalid.json)")
    _write_json(judge_out, judge_obj)

    result_obj = {
        "kind": "arena_result",
        "run_id": run_id,
        "envelopes": [
            {
                "status": "ok",
                "artifact_paths": [str(judge_out)] + [str(c) for _, c in valid_candidates],
                "summary": f"base={judge_obj.get('recommended_base')}; {str(judge_obj.get('verdict', ''))[:500]}",
                "open_questions": [],
            }
        ],
        "judge_path": str(judge_out),
        "dropouts": sorted(dropouts),
    }
    result_path = run_dir / "result.json"
    _write_json(result_path, result_obj)
    for p in [judge_out, result_path] + [c for _, c in valid_candidates]:
        contracts.render_single_json(p)
    log(f"Arena {run_id} complete. Result: {result_path} | Judge: {judge_out} | Dropouts: {dropouts}")


await main()
