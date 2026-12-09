#!/usr/bin/env python3
"""Execute fitness checks from fitness.json and write dual JSON + Markdown reports."""

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys


def _load_contracts_module():
    contracts_path = Path(__file__).resolve().parent / "contracts.py"
    spec = importlib.util.spec_from_file_location("wf_contracts", contracts_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _default_cwd(feature_dir: Path) -> Path:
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
    return feature_dir.resolve().parent.parent


def run_fitness(feature_dir: Path, cwd: Path | None = None, only: list[str] | None = None, timeout: int = 120) -> tuple[dict, int]:
    fit_path = feature_dir / "fitness.json"
    if not fit_path.is_file():
        raise FileNotFoundError(f"fitness.json not found: {fit_path}")

    fit_data = json.loads(fit_path.read_text(encoding="utf-8"))
    checks = fit_data.get("checks", [])
    if only:
        only_set = set(only)
        checks = [c for c in checks if c.get("id") in only_set]

    work_dir = cwd or _default_cwd(feature_dir)
    results: list[dict] = []
    all_ok = True

    for chk in checks:
        t_sec = int(chk.get("timeout_sec") or timeout)
        try:
            proc = subprocess.run(
                chk["cmd"],
                shell=True,
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                timeout=t_sec,
            )
            exit_code = proc.returncode
            combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            tail = combined.strip().splitlines()[-40:]
        except subprocess.TimeoutExpired:
            exit_code = 124
            tail = [f"TIMEOUT after {t_sec}s"]
        passed = exit_code == 0
        if not passed:
            all_ok = False
        results.append({
            "id": chk["id"],
            "cmd": chk["cmd"],
            "adr_refs": chk.get("adr_refs", []),
            "exit_code": exit_code,
            "pass": passed,
            "output_tail": tail,
        })

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report = {
        "kind": "fitness_report",
        "ts": ts,
        "cwd": str(work_dir),
        "ok": all_ok,
        "results": results,
    }
    reports_dir = feature_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / f"fitness-{ts}.json"
    contracts_mod = _load_contracts_module()
    contracts_mod.atomic_write_text(report_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    contracts_mod.render_single_json(report_path)
    report["report_path"] = str(report_path)
    return report, (0 if all_ok else 1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run fitness checks for a feature directory.")
    parser.add_argument("feature_dir", help="Path to specs/<feature>")
    parser.add_argument("--cwd", help="Working directory to run checks in")
    parser.add_argument("--only", nargs="+", help="Run only specific FIT ids")
    parser.add_argument("--timeout", type=int, default=120, help="Default timeout in seconds")
    args = parser.parse_args()
    try:
        report, code = run_fitness(
            Path(args.feature_dir).resolve(),
            Path(args.cwd).resolve() if args.cwd else None,
            args.only,
            args.timeout,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return code
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
