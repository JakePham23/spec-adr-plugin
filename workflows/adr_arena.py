"""Dynamic workflow script for ADR Arena (Fan-out -> optional Rebuttal -> Cross-Judge)."""

from datetime import datetime, timezone
import json
from pathlib import Path

DEFAULT_PLUGIN_ROOT = (
    str(Path(__file__).resolve().parent.parent)
    if "__file__" in globals()
    else str(Path.home() / ".gemini" / "config" / "plugins" / "wf-plan-adr")
)

ENVELOPE_SCHEMA = {
    "type": "object",
    "required": ["status", "artifact_paths", "summary", "open_questions"],
    "properties": {
        "status": {"type": "string", "enum": ["ok", "partial", "failed", "needs_adr_amend"]},
        "artifact_paths": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
}


def _fill(tmpl: str, mapping: dict[str, str]) -> str:
    out = tmpl
    for k, v in mapping.items():
        out = out.replace(k, v)
    return out


async def main() -> None:
    feature_dir = Path(args["feature_dir"]).resolve()
    question = args["question"]
    rubric = list(args["rubric"])
    n = int(args.get("candidates", 3))
    rebuttal = bool(args.get("rebuttal", False))
    candidate_type = args.get("candidate_type", "self")
    judge_type = args.get("judge_type", "self")
    candidate_model = args.get("candidate_model", "inherit")
    judge_model = args.get("judge_model", "pro")
    plugin_root = Path(args.get("plugin_root", DEFAULT_PLUGIN_ROOT)).resolve()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = feature_dir / "arena" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    frame_path = run_dir / "frame.json"
    frame_path.write_text(
        json.dumps({"run_id": run_id, "question": question, "rubric": rubric, "candidates": n}, indent=2),
        encoding="utf-8",
    )

    cand_tmpl = (plugin_root / "templates" / "prompts" / "candidate.md").read_text(encoding="utf-8")
    judge_tmpl = (plugin_root / "templates" / "prompts" / "judge.md").read_text(encoding="utf-8")

    cand_dirs: list[Path] = []
    for i in range(n):
        d = run_dir / f"cand-{i + 1}"
        d.mkdir(parents=True, exist_ok=True)
        cand_dirs.append(d)

    async def run_one_candidate(idx: int) -> dict:
        cid = f"cand-{idx + 1}"
        out_dir = cand_dirs[idx]
        prompt = _fill(cand_tmpl, {
            "{{CANDIDATE_ID}}": cid,
            "{{RUN_ID}}": run_id,
            "{{QUESTION}}": question,
            "{{FEATURE_DIR}}": str(feature_dir),
            "{{OUTPUT_DIR}}": str(out_dir),
            "{{PLUGIN_ROOT}}": str(plugin_root),
        })
        try:
            res = await agent(
                prompt=prompt,
                schema=ENVELOPE_SCHEMA,
                role=f"ADR candidate {idx + 1}",
                type_name=candidate_type,
                model=candidate_model,
            )
            return res
        except Exception as exc:
            return {
                "status": "failed",
                "artifact_paths": [],
                "summary": f"{cid} failed: {str(exc)[:500]}",
                "open_questions": [],
            }

    phase("Fan out")
    envelopes = await parallel(list(range(n)), run_one_candidate)

    valid_candidates: list[tuple[str, Path]] = []
    dropouts: list[str] = []
    for idx, env in enumerate(envelopes):
        cid = f"cand-{idx + 1}"
        cfile = cand_dirs[idx] / "candidate.json"
        if env.get("status") != "failed" and cfile.is_file():
            valid_candidates.append((cid, cfile))
        else:
            dropouts.append(cid)

    if len(valid_candidates) < 2:
        raise RuntimeError(f"Arena requires >=2 successful candidates, got {len(valid_candidates)} (dropouts={dropouts})")

    rebuttal_paths: list[Path] = []
    if rebuttal:
        phase("Rebuttal")

        async def run_rebuttal(item: tuple[int, tuple[str, Path]]) -> dict:
            idx, (cid, cfile) = item
            peers = [str(p) for ocid, p in valid_candidates if ocid != cid]
            reb_out = cfile.parent / "rebuttal.json"
            prompt = (
                f"Read your proposal `{cfile}` and peer proposals: {', '.join(peers)}.\n"
                f"Write a concise JSON rebuttal at `{reb_out}` listing strengths, weaknesses, and what you would adopt. "
                f"Return ONLY the compact JSON envelope."
            )
            try:
                return await agent(
                    prompt=prompt,
                    schema=ENVELOPE_SCHEMA,
                    role=f"ADR rebuttal {cid}",
                    type_name=candidate_type,
                    model=candidate_model,
                )
            except Exception as exc:
                return {
                    "status": "failed",
                    "artifact_paths": [],
                    "summary": f"{cid} rebuttal failed: {str(exc)[:500]}",
                    "open_questions": [],
                }

        await parallel(list(enumerate(valid_candidates)), run_rebuttal)
        rebuttal_paths = [p.parent / "rebuttal.json" for _, p in valid_candidates if (p.parent / "rebuttal.json").is_file()]

    phase("Judge")
    judge_out = run_dir / "judge.json"
    cand_lines = [f"- `{cid}`: `{cfile}`" for cid, cfile in valid_candidates]
    if rebuttal_paths:
        cand_lines.extend(f"- rebuttal: `{rp}`" for rp in rebuttal_paths)

    j_prompt = _fill(judge_tmpl, {
        "{{RUN_ID}}": run_id,
        "{{QUESTION}}": question,
        "{{RUBRIC_LIST}}": "\n".join(f"- {r}" for r in rubric),
        "{{CANDIDATE_PATHS}}": "\n".join(cand_lines),
        "{{OUTPUT_PATH}}": str(judge_out),
        "{{PLUGIN_ROOT}}": str(plugin_root),
    })
    judge_env = await agent(
        prompt=j_prompt,
        schema=ENVELOPE_SCHEMA,
        role="ADR cross-judge",
        type_name=judge_type,
        model=judge_model,
    )

    result_obj = {
        "kind": "arena_result",
        "run_id": run_id,
        "envelopes": envelopes + [judge_env],
        "judge_path": str(judge_out),
        "dropouts": dropouts,
    }
    result_path = run_dir / "result.json"
    result_path.write_text(json.dumps(result_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log(f"Arena {run_id} complete. Result: {result_path} | Judge: {judge_out} | Dropouts: {dropouts}")


await main()
