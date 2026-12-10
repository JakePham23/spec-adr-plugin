#!/usr/bin/env python3
"""Tests for AJR/ADP/team cross-checks, agent role checks, lock (freeze/amend) and locked checkpoints."""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
EXAMPLES_DIR = PLUGIN_ROOT / "templates" / "examples"

_spec = importlib.util.spec_from_file_location("wf_contracts_test", SCRIPTS_DIR / "contracts.py")
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "contracts.py"), *args],
        capture_output=True, text=True, timeout=60,
    )


def _load(name: str) -> dict:
    return json.loads((EXAMPLES_DIR / name).read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _fitness_ok() -> dict:
    return {
        "kind": "fitness",
        "checks": [
            {"id": "FIT-01", "cmd": f'"{sys.executable}" -c "pass"', "expect": "exit0", "adr_refs": ["ADR-001"]},
            {"id": "FIT-02", "cmd": f'"{sys.executable}" -c "pass"', "expect": "exit0", "adr_refs": ["ADR-002"]},
        ],
    }


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.fdir = Path(self._td.name) / "specs" / "001-demo"
        self.files = {n: _load(f"{n}.json") for n in ("decisions", "subagents", "ajr", "adp")}
        self.files["fitness"] = _fitness_ok()
        self.tasks = (EXAMPLES_DIR / "tasks.md").read_text(encoding="utf-8")

    def tearDown(self) -> None:
        self._td.cleanup()

    def materialize(self) -> None:
        for n, data in self.files.items():
            _write(self.fdir / f"{n}.json", data)
        (self.fdir / "tasks.md").write_text(self.tasks, encoding="utf-8")
        r = _run("render", str(self.fdir))
        self.assertEqual(r.returncode, 0, r.stderr)

    def validate(self) -> dict:
        r = _run("validate", str(self.fdir))
        return json.loads(r.stdout)

    def assertError(self, needle: str) -> None:
        out = self.validate()
        self.assertFalse(out["ok"], out)
        self.assertTrue(any(needle in e for e in out["errors"]), out["errors"])

    def freeze(self, *extra: str) -> subprocess.CompletedProcess:
        return _run("freeze", str(self.fdir), "--approved-by", "lead", "--model", "orch-1", *extra)

    def checkpoint(self, *extra: str) -> subprocess.CompletedProcess:
        return _run("checkpoint", str(self.fdir), "--status", "done", "--note", "n", *extra)


class TestGlobs(unittest.TestCase):
    def test_overlap(self) -> None:
        cases = [
            ("src/**/*.py", "src/a.py", True),
            ("**/*.py", "src/a.py", True),
            ("src/a*", "src/ab.py", True),
            ("src/api/**", "src/**", True),
            ("src/x.py", "src/x.py", True),
            ("src/", "src/foo/**", True),
            ("src/billing", "src/billing/a.py", True),
            ("src/*.py", "src/*.ts", False),
            ("src/billing/**", "src/ledger/**", False),
            ("src/billing/**", "tests/billing/**", False),
        ]
        for a, b, want in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(C._globs_overlap(a, b), want)
                self.assertEqual(C._globs_overlap(b, a), want)

    def test_covers(self) -> None:
        cases = [
            ("src/billing/**", "src/billing/a.py", True),
            ("src/billing/**", "src/billing/**", True),
            ("src/billing/**", "src/billing", True),
            ("src/**", "src/billing/**/*.py", True),
            ("src/*.py", "src/a.py", True),
            ("src/billing/**", "src/**", False),
            ("src/billing/**", "src/ledger/a.py", False),
            ("src/*.py", "src/sub/a.py", False),
        ]
        for owner, g, want in cases:
            with self.subTest(owner=owner, g=g):
                self.assertEqual(C._glob_covers(owner, g), want)


class TestCrossChecks(Base):
    def test_example_contracts_are_consistent(self) -> None:
        self.materialize()
        out = self.validate()
        self.assertTrue(out["ok"], out["errors"])

    def test_each_inconsistency_is_an_error(self) -> None:
        def ghost(f):
            r = copy.deepcopy(f["subagents"]["roster"][0])
            r["name"], r["owns"] = "ghost-writer", ["src/ghost/**"]
            f["subagents"]["roster"].append(r)

        cases = {
            "exceeds ajr.json minimal_autonomy_level": lambda f: (
                f["adp"]["authority"].update(tier="autonomous"),
                f["adp"]["coordination"].update(escalation_target="x"),
            ),
            "evolution.model_pin 'haiku' differs": lambda f: f["adp"]["evolution"].update(model_pin="haiku"),
            "differs from roster authority_tier": lambda f: f["subagents"]["roster"][0].update(authority_tier="propose"),
            "is outside roster owns": lambda f: f["adp"]["information_memory"].update(writes=["src/**"]),
            "need an ajr+adp pair": ghost,
            "needs a named approver": lambda f: f["ajr"].update(approver=None),
            "adr_ref ADR-999 is not in decisions.json": lambda f: f["ajr"].update(adr_ref="ADR-999"),
            "is not a roster agent or team": lambda f: f["adp"]["coordination"].update(peers=["nobody"]),
            "has no definition": lambda f: f["subagents"]["roster"][1].update(type="no-such-agent"),
            "without evaluating simpler 'deterministic_code'": lambda f: (
                f["ajr"].update(alternatives_evaluated=[{"approach": "agent_team", "sufficient": True, "why": "x"}]),
                f["adp"]["coordination"].update(mode="agent_team"),
            ),
            "chose 'agent_team' but evaluated it as insufficient": lambda f: f["adp"]["coordination"].update(mode="agent_team"),
        }
        pristine = copy.deepcopy(self.files)
        for needle, mutate in cases.items():
            with self.subTest(needle=needle):
                self.files = copy.deepcopy(pristine)
                mutate(self.files)
                shutil.rmtree(self.fdir, ignore_errors=True)
                self.materialize()
                self.assertError(needle)

    def test_readonly_agent_with_shell_tool_is_an_error(self) -> None:
        agent = self.fdir / "agents" / "auditor.md"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text("---\nname: auditor\nmodel: opus\ntools: Read, Grep, Bash(git diff:*)\n---\nx\n", encoding="utf-8")
        self.files["subagents"]["roster"][1]["agent_file"] = str(agent)
        self.materialize()
        self.assertError("readonly agent 'arch-reviewer' gets ['shell'] tools")

    def test_readonly_agent_without_tool_allowlist_is_an_error(self) -> None:
        agent = self.fdir / "agents" / "auditor.md"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text("---\nname: auditor\nmodel: opus\n---\nx\n", encoding="utf-8")
        self.files["subagents"]["roster"][1]["agent_file"] = str(agent)
        self.materialize()
        self.assertError("has no tools allowlist")

    def test_agent_file_model_must_match_roster(self) -> None:
        self.files["subagents"]["roster"][1]["tier"] = "flash"
        self.materialize()
        self.assertError("model 'flash' differs from contract-auditor.md model 'opus'")

    def test_plugin_readonly_agents_have_no_write_or_shell_tool(self) -> None:
        caps = C._load_tool_caps()
        for name in ("adr-judge", "contract-auditor", "adr-candidate"):
            fm = C._parse_frontmatter((PLUGIN_ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8"))
            found, unknown = C._tool_caps_of(C._agent_tools(fm), caps)
            with self.subTest(agent=name):
                self.assertFalse(found & {"write", "shell"}, found)
                self.assertEqual(unknown, [])
                # Claude Code: an explicit tools allowlist gives no MCP tools unless listed.
                self.assertTrue(C._agent_tools(fm), "readonly agent needs a tools allowlist")
                self.assertFalse(any(t.lower().startswith("mcp__") for t in C._agent_tools(fm)))


class TestTeam(Base):
    def setUp(self) -> None:
        super().setUp()
        base_ajr, base_adp = self.files.pop("ajr"), self.files.pop("adp")
        roster = self.files["subagents"]["roster"]
        ledger = copy.deepcopy(roster[0])
        ledger.update(name="ledger-worker", owns=["src/ledger/**", "tests/ledger/**"], forbidden=["src/billing/**"])
        roster.insert(1, ledger)
        roster[0]["forbidden"] = roster[0]["forbidden"] + ["src/ledger/**"]
        ladder = [{"approach": a, "sufficient": False, "why": "x"} for a in C.AUTONOMY_LADDER[:-1]]
        ladder.append({"approach": "agent_team", "sufficient": True, "why": "refund and ledger rules conflict"})
        for name, owns in (("billing-worker", "src/billing/**"), ("ledger-worker", "src/ledger/**")):
            ajr = copy.deepcopy(base_ajr)
            ajr.update(agent_name=name, alternatives_evaluated=ladder)
            adp = copy.deepcopy(base_adp)
            adp.update(agent_name=name, ajr_ref=f"ajr-{name}.json")
            adp["information_memory"]["writes"] = [owns]
            other = "ledger-worker" if name == "billing-worker" else "billing-worker"
            adp["coordination"].update(mode="agent_team", peers=[other], max_rounds=1)
            self.files[f"ajr-{name}"] = ajr
            self.files[f"adp-{name}"] = adp
        team_ajr = copy.deepcopy(base_ajr)
        team_ajr.update(agent_name="refund-team", alternatives_evaluated=ladder)
        self.files["ajr-refund-team"] = team_ajr
        self.files["team-refund"] = _load("team.json")
        self.tasks = (
            "- [ ] T001 [ADR-001] @billing-worker Build payload in `src/billing/payload.py`\n"
            "- [ ] T002 [ADR-002] @ledger-worker Ledger check in `src/ledger/check.py`\n"
        )

    def test_team_example_is_consistent(self) -> None:
        self.materialize()
        out = self.validate()
        self.assertTrue(out["ok"], out["errors"])

    def test_judge_on_member_model_is_an_error(self) -> None:
        self.files["team-refund"]["judge"]["model"] = "carbon-high"
        self.materialize()
        self.assertError("must differ from member models")

    def test_member_peer_outside_team_is_an_error(self) -> None:
        self.files["adp-billing-worker"]["coordination"]["peers"] = ["arch-reviewer"]
        self.materialize()
        self.assertError("are outside team 'refund-team'")

    def test_member_rounds_above_team_cap_is_an_error(self) -> None:
        self.files["adp-billing-worker"]["coordination"]["max_rounds"] = 2
        self.materialize()
        self.assertError("exceeds team 'refund-team' max_rounds")

    def test_task_needs_owner_with_two_writers(self) -> None:
        self.tasks = "- [ ] T001 [ADR-001] Build payload\n"
        self.materialize()
        self.assertError("needs an @owner")

    def test_task_path_owned_by_other_writer(self) -> None:
        self.tasks = "- [ ] T001 [ADR-001] @billing-worker Touch `src/ledger/check.py`\n"
        self.materialize()
        self.assertError("is forbidden for @billing-worker")

    def test_trace_records_task_owner(self) -> None:
        self.materialize()
        r = _run("trace", str(self.fdir))
        self.assertEqual(r.returncode, 0, r.stderr)
        row = json.loads(r.stdout)["trace"]["matrix"][0]
        self.assertEqual(row["owners"], {"T001": "billing-worker"})


class TestLock(Base):
    def test_freeze_refuses_proposed_adr(self) -> None:
        self.files["decisions"]["decisions"][1]["status"] = "proposed"
        self.materialize()
        r = self.freeze()
        self.assertEqual(r.returncode, 1)
        self.assertIn("still proposed", r.stdout)

    def test_post_freeze_phase_needs_lock(self) -> None:
        self.materialize()
        r = self.checkpoint("--phase", "implement", "--step", "T001", "--model", "orch-1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("run contracts.py freeze first", r.stdout)

    def test_locked_models_and_drift(self) -> None:
        self.materialize()
        r = self.freeze()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lock = json.loads((self.fdir / "lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["orchestrator"]["model"], "orch-1")
        self.assertEqual({a["name"]: a["model"] for a in lock["agents"]}, {"billing-worker": "carbon-high", "arch-reviewer": "opus"})
        self.assertTrue(self.validate()["ok"])
        self.assertEqual(self.freeze().returncode, 1)  # already frozen

        step = ("--phase", "implement", "--step", "T001")
        self.assertIn("pass --model", self.checkpoint(*step).stdout)
        self.assertIn("is not the locked model", self.checkpoint(*step, "--model", "orch-2").stdout)
        self.assertIn("is not the locked model", self.checkpoint(*step, "--agent", "billing-worker", "--model", "orch-1").stdout)
        self.assertIn("is not in lock.json", self.checkpoint(*step, "--agent", "stranger", "--model", "x").stdout)
        self.assertEqual(self.checkpoint(*step, "--agent", "billing-worker", "--model", "carbon-high").returncode, 0)
        self.assertEqual(self.checkpoint("--phase", "implement", "--step", "T002", "--model", "orch-1").returncode, 0)

        res = _run("resume", str(self.fdir), "--model", "orch-2")
        self.assertIn("MODEL CHANGED", res.stdout)
        self.assertIn("Lock v1", res.stdout)
        brief = json.loads(_run("brief", str(self.fdir), "--role", "billing-worker").stdout)["brief"]
        self.assertIn("model=carbon-high", brief)

        fit = json.loads((self.fdir / "fitness.json").read_text(encoding="utf-8"))
        fit["checks"][0]["cmd"] = f'"{sys.executable}" -c "print(1)"'
        _write(self.fdir / "fitness.json", fit)
        _run("render", str(self.fdir))
        self.assertError("lock drift: fitness.json changed after freeze")
        r = self.checkpoint("--phase", "implement", "--step", "T003", "--model", "orch-1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("lock drift", r.stdout)

    def test_agent_definition_drift(self) -> None:
        agent = self.fdir / "agents" / "auditor.md"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text("---\nname: auditor\nmodel: opus\ntools:\n  - Read\n---\nx\n", encoding="utf-8")
        self.files["subagents"]["roster"][1]["agent_file"] = str(agent)
        self.materialize()
        self.assertEqual(self.freeze().returncode, 0)
        agent.write_text("---\nname: auditor\nmodel: opus\ntools:\n  - Read\n---\nchanged prompt\n", encoding="utf-8")
        self.assertError("lock drift: agent 'arch-reviewer' definition (agent_sha) changed")

    def test_amend_model_needs_reverify(self) -> None:
        self.materialize()
        self.assertEqual(self.freeze().returncode, 0)

        # Change billing-worker's model through a new approved ADR, then re-freeze.
        adr = copy.deepcopy(self.files["decisions"]["decisions"][0])
        adr.update(id="ADR-003", title="Move billing-worker to carbon-max", supersedes="ADR-001", fitness=["FIT-01"])
        self.files["decisions"]["decisions"].append(adr)
        self.files["subagents"]["roster"][0]["tier"] = "carbon-max"
        self.files["adp"]["evolution"]["model_pin"] = "carbon-max"
        self.materialize()
        self.assertError("lock drift")
        self.assertEqual(self.freeze("--amend", "ADR-009").returncode, 1)
        r = self.freeze("--amend", "ADR-003")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lock = json.loads(r.stdout)["lock"]
        self.assertEqual(lock["version"], 2)
        self.assertIn("billing-worker", lock["reverify_required"])
        self.assertTrue((self.fdir / "lock-history.jsonl").is_file())

        task = ("--phase", "implement", "--step", "T001", "--agent", "billing-worker", "--model", "carbon-max")
        self.assertIn("re-verification pending", self.checkpoint(*task).stdout)
        rv = ("--phase", "verify", "--step", "reverify", "--model", "orch-1")
        self.assertIn("no passing fitness report", self.checkpoint(*rv).stdout)

        prep = _run("audit-prep", str(self.fdir))
        self.assertEqual(prep.returncode, 0, prep.stderr)
        prep_out = json.loads(prep.stdout)
        self.assertTrue(Path(prep_out["audit_input"]).is_file())
        self.assertIn("no contract-auditor review", self.checkpoint(*rv).stdout)
        _write(Path(prep_out["review_output"]), {"kind": "review", "verdict": "pass", "findings": [], "fitness_summary": "2/2"})
        _run("render", str(self.fdir))
        r = self.checkpoint(*rv)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads((self.fdir / "lock.json").read_text(encoding="utf-8"))["reverify_required"], [])
        self.assertEqual(self.checkpoint(*task).returncode, 0)


if __name__ == "__main__":
    unittest.main()
