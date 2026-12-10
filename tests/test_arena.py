#!/usr/bin/env python3
"""Tests for scripts/arena.py: prepare -> candidates -> judge, with agent output simulated on disk."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ARENA = PLUGIN_ROOT / "scripts" / "arena.py"
EXAMPLES_DIR = PLUGIN_ROOT / "templates" / "examples"


def _run(*args: str) -> tuple[int, dict]:
    r = subprocess.run([sys.executable, str(ARENA), *args], capture_output=True, text=True, timeout=60)
    try:
        return r.returncode, json.loads(r.stdout)
    except json.JSONDecodeError:
        return r.returncode, {"stderr": r.stderr}


def _candidate() -> dict:
    d = json.loads((EXAMPLES_DIR / "decisions.json").read_text(encoding="utf-8"))["decisions"][0]
    keep = ("id", "topic", "domain_ref", "title", "context", "choice", "rejected_alternatives",
            "constraints", "hitl", "executor", "fitness")
    return {
        "kind": "arena_candidate", "run_id": "x", "candidate": "x", "question": "q",
        "design": {"summary": "s", "components": ["a"], "orchestration_pattern": "inline",
                   "decisions_proposed": [{k: d[k] for k in keep}]},
        "alternatives_rejected": ["b: too complex"], "risks": ["r"],
    }


class TestArena(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.fdir = Path(self._td.name) / "specs" / "001-demo"
        self.fdir.mkdir(parents=True)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_judge_model_must_differ(self) -> None:
        rc, _ = _run("prepare", str(self.fdir), "--question", "q", "--rubric", "a",
                     "--candidate-model", "opus", "--judge-model", "opus")
        self.assertNotEqual(rc, 0)

    def test_full_run(self) -> None:
        rc, out = _run("prepare", str(self.fdir), "--question", "Which orchestration?", "--rubric", "simplicity,cost",
                       "--candidates", "3")
        self.assertEqual(rc, 0, out)
        run_dir = Path(out["run_dir"])
        self.assertEqual(len(out["spawn"]), 3)
        self.assertNotIn("simplicity", Path(out["spawn"][0]["prompt"]).read_text(encoding="utf-8"))

        raw = run_dir / "raw"
        raw.mkdir()
        (raw / "cand-1.json").write_text(json.dumps(_candidate()), encoding="utf-8")
        (raw / "cand-2.json").write_text(json.dumps(_candidate()), encoding="utf-8")
        (raw / "cand-3.json").write_text('{"kind": "arena_candidate"}', encoding="utf-8")
        rc, out = _run("candidates", str(run_dir))
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["valid"], ["cand-1", "cand-2"])
        self.assertIn("cand-3", out["dropouts"])
        self.assertIn("simplicity", Path(out["judge_spawn"]["prompt"]).read_text(encoding="utf-8"))

        judge = {"kind": "arena_judge", "run_id": "x", "rubric": ["simplicity", "cost"],
                 "scores": [{"candidate": "cand-1", "criterion": "simplicity", "score": 4, "evidence": "e"}],
                 "recommended_base": "cand-9", "graft_suggestions": [], "verdict": "v"}
        (raw / "judge.json").write_text(json.dumps(judge), encoding="utf-8")
        rc, out = _run("judge", str(run_dir))
        self.assertNotEqual(rc, 0)
        self.assertIn("recommended_base", out["error"])

        judge["recommended_base"] = "cand-2"
        (raw / "judge.json").write_text(json.dumps(judge), encoding="utf-8")
        rc, out = _run("judge", str(run_dir))
        self.assertEqual(rc, 0, out)
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["kind"], "arena_result")
        self.assertEqual(result["dropouts"], ["cand-3"])


if __name__ == "__main__":
    unittest.main()
