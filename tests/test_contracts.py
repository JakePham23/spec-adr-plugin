#!/usr/bin/env python3
"""Unit tests for wf-plan-adr scripts."""

import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import zipfile
import zlib

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
EXAMPLES_DIR = PLUGIN_ROOT / "templates" / "examples"


def _run(script: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _build_test_xlsx(path: Path) -> None:
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Arch" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheetFormatPr defaultColWidth="10" defaultRowHeight="15"/>'
        '<cols><col min="1" max="6" width="12"/></cols>'
        '<sheetData><row r="1" ht="20"/></sheetData>'
        '<drawing r:id="rId1"/>'
        '</worksheet>'
    )
    sheet_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
        '</Relationships>'
    )
    drawing_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<xdr:twoCellAnchor>'
        '  <xdr:from><xdr:col>2</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>4</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        '  <xdr:to><xdr:col>5</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>11</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
        '  <xdr:sp><xdr:nvSpPr><xdr:cNvPr id="3" name="Gateway"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        '    <xdr:spPr><a:prstGeom prst="rect"/></xdr:spPr>'
        '    <xdr:txBody><a:p><a:r><a:t>API Gateway</a:t></a:r></a:p></xdr:txBody></xdr:sp>'
        '  <xdr:clientData/>'
        '</xdr:twoCellAnchor>'
        '<xdr:twoCellAnchor>'
        '  <xdr:from><xdr:col>7</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>4</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        '  <xdr:to><xdr:col>9</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>8</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
        '  <xdr:sp><xdr:nvSpPr><xdr:cNvPr id="9" name="Billing"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        '    <xdr:spPr><a:prstGeom prst="rect"/></xdr:spPr>'
        '    <xdr:txBody><a:p><a:r><a:t>Billing Service</a:t></a:r></a:p></xdr:txBody></xdr:sp>'
        '  <xdr:clientData/>'
        '</xdr:twoCellAnchor>'
        '<xdr:twoCellAnchor>'
        '  <xdr:from><xdr:col>5</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>6</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        '  <xdr:to><xdr:col>7</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>6</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
        '  <xdr:cxnSp><xdr:nvCxnSpPr><xdr:cNvPr id="7" name="Conn"/><xdr:cNvCxnSpPr>'
        '    <a:stCxn id="3" idx="1"/><a:endCxn id="9" idx="3"/></xdr:cNvCxnSpPr></xdr:nvCxnSpPr></xdr:cxnSp>'
        '  <xdr:clientData/>'
        '</xdr:twoCellAnchor>'
        '<xdr:oneCellAnchor>'
        '  <xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        '  <xdr:ext cx="952500" cy="476250"/>'
        '  <xdr:pic><xdr:nvPicPr><xdr:cNvPr id="11" name="Logo"/><xdr:cNvPicPr/></xdr:nvPicPr>'
        '    <xdr:blipFill><a:blip r:embed="rIdImg1"/></xdr:blipFill></xdr:pic>'
        '  <xdr:clientData/>'
        '</xdr:oneCellAnchor>'
        '</xdr:wsDr>'
    )
    drawing_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdImg1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image1.png"/>'
        '</Relationships>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        zf.writestr("xl/worksheets/_rels/sheet1.xml.rels", sheet_rels)
        zf.writestr("xl/drawings/drawing1.xml", drawing_xml)
        zf.writestr("xl/drawings/_rels/drawing1.xml.rels", drawing_rels)
        zf.writestr("xl/media/image1.png", b"\x89PNG\r\n\x1a\n")


class TestWfPlanAdr(unittest.TestCase):
    def _copy_examples(self, feature_dir: Path) -> None:
        feature_dir.mkdir(parents=True, exist_ok=True)
        for f in ("decisions.json", "fitness.json", "subagents.json", "tasks.md"):
            shutil.copy2(EXAMPLES_DIR / f, feature_dir / f)

    def test_validate_before_and_after_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)

            res1 = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(res1.returncode, 1)
            out1 = json.loads(res1.stdout)
            self.assertFalse(out1["ok"])
            self.assertTrue(any("rendered markdown" in e for e in out1["errors"]))

            ren = _run("contracts.py", "render", str(fdir))
            self.assertEqual(ren.returncode, 0, ren.stderr)

            res2 = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(res2.returncode, 0, res2.stdout)
            self.assertTrue(json.loads(res2.stdout)["ok"])

    def test_missing_fit_id_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            dec = json.loads((fdir / "decisions.json").read_text(encoding="utf-8"))
            dec["decisions"][0]["fitness"].append("FIT-99")
            (fdir / "decisions.json").write_text(json.dumps(dec), encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            res = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(res.returncode, 1)
            self.assertTrue(any("FIT-99" in e for e in json.loads(res.stdout)["errors"]))

    def test_overlapping_writer_owns_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            sub = json.loads((fdir / "subagents.json").read_text(encoding="utf-8"))
            sub["roster"].append({
                "name": "billing-sub",
                "type": "self",
                "tier": "flash",
                "mode": "writer",
                "owns": ["src/billing/sub/**"],
                "reads": ["specs/001-demo/decisions.json"],
                "forbidden": [],
                "done_when": ["ok"],
                "output": "envelope",
            })
            (fdir / "subagents.json").write_text(json.dumps(sub), encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            res = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(res.returncode, 1)
            self.assertTrue(any("overlapping writer owns" in e for e in json.loads(res.stdout)["errors"]))

    def test_task_without_adr_tag_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            (fdir / "tasks.md").write_text("- [ ] T001 Missing ADR tag\n", encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            res = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(res.returncode, 1)
            self.assertTrue(any("missing [ADR-###]" in e for e in json.loads(res.stdout)["errors"]))

    def test_checkpoint_and_resume_model_change(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            _run("contracts.py", "render", str(fdir))
            fr = _run("contracts.py", "freeze", str(fdir), "--approved-by", "lead", "--model", "model-a")
            self.assertEqual(fr.returncode, 0, fr.stdout + fr.stderr)

            cp1 = _run(
                "contracts.py", "checkpoint", str(fdir),
                "--phase", "implement", "--step", "T001", "--status", "done",
                "--note", "Built payload", "--next", "Start T002", "--model", "model-a",
            )
            self.assertEqual(cp1.returncode, 0, cp1.stderr)
            cp2 = _run(
                "contracts.py", "checkpoint", str(fdir),
                "--phase", "implement", "--step", "T002", "--status", "done",
                "--note", "Built router", "--next", "Start T003", "--model", "model-a",
            )
            self.assertEqual(cp2.returncode, 0, cp2.stderr)

            res = _run("contracts.py", "resume", str(fdir), "--model", "model-b")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Start T003", res.stdout)
            self.assertIn("Built payload", res.stdout)
            self.assertIn("Built router", res.stdout)
            self.assertIn("MODEL CHANGED", res.stdout)

    def test_brief_over_4kb_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            sub = json.loads((fdir / "subagents.json").read_text(encoding="utf-8"))
            sub["roster"][0]["done_when"] = ["x" * 4200]
            (fdir / "subagents.json").write_text(json.dumps(sub), encoding="utf-8")

            res = _run("contracts.py", "brief", str(fdir), "--role", "billing-worker")
            self.assertEqual(res.returncode, 1)

    def test_office_layout_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = Path(td) / "sample.xlsx"
            _build_test_xlsx(xlsx_path)
            res = _run("office_layout.py", str(xlsx_path))
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(data["kind"], "office_layout")
            sheet = data["sheets"][0]
            self.assertEqual(sheet["cells_covered"]["obj-3"], "C5:F12")
            self.assertEqual(sheet["edges"][0]["source"], "obj-3")
            self.assertEqual(sheet["edges"][0]["target"], "obj-9")
            pic = next(o for o in sheet["objects"] if o["type"] == "picture")
            self.assertEqual(pic["media"], "xl/media/image1.png")

    def test_office_layout_drawio_uncompressed_and_compressed(self) -> None:
        inner_xml = (
            '<mxGraphModel><root>'
            '<mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="2" value="&lt;b&gt;Start&lt;/b&gt;" vertex="1" parent="1"><mxGeometry x="10" y="20" width="80" height="40" as="geometry"/></mxCell>'
            '<mxCell id="3" value="End" vertex="1" parent="1"><mxGeometry x="200" y="20" width="80" height="40" as="geometry"/></mxCell>'
            '<mxCell id="4" edge="1" parent="1" source="2" target="3"/>'
            '</root></mxGraphModel>'
        )
        comp = zlib.compressobj(level=9, wbits=-15)
        compressed = comp.compress(urllib.parse.quote(inner_xml).encode("utf-8")) + comp.flush()
        b64 = base64.b64encode(compressed).decode("ascii")

        with tempfile.TemporaryDirectory() as td:
            uncomp_file = Path(td) / "plain.drawio"
            uncomp_file.write_text(f'<mxfile><diagram name="P1">{inner_xml}</diagram></mxfile>', encoding="utf-8")
            comp_file = Path(td) / "zipped.drawio"
            comp_file.write_text(f'<mxfile><diagram name="P1">{b64}</diagram></mxfile>', encoding="utf-8")

            for fp in (uncomp_file, comp_file):
                res = _run("office_layout.py", str(fp))
                self.assertEqual(res.returncode, 0, res.stderr)
                page = json.loads(res.stdout)["pages"][0]
                texts = {o["id"]: o["text"] for o in page["objects"]}
                self.assertEqual(texts["2"], "Start")
                self.assertEqual(texts["3"], "End")
                self.assertEqual(page["edges"][0]["source"], "2")
                self.assertEqual(page["edges"][0]["target"], "3")

    def test_mindmap_md_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            mm_md = _run("contracts.py", "mindmap-md", str(fdir))
            self.assertEqual(mm_md.returncode, 0, mm_md.stderr)
            in_md = fdir / "mindmap" / "decisions.md"
            out_html = fdir / "mindmap" / "decisions.html"
            ren = _run("mindmap_render.py", str(in_md), str(out_html))
            self.assertEqual(ren.returncode, 0, ren.stderr)
            html_txt = out_html.read_text(encoding="utf-8")
            self.assertIn("markmap", html_txt)
            self.assertIn(urllib.parse.quote("# 001-demo", safe="-_.!~*'()"), html_txt)

    def test_mindmap_md_human_and_tech_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)

            # Default (human) mode
            mm_human = _run("contracts.py", "mindmap-md", str(fdir))
            self.assertEqual(mm_human.returncode, 0, mm_human.stderr)
            md_human = (fdir / "mindmap" / "decisions.md").read_text(encoding="utf-8")
            self.assertIn("ADR-001 — Refund approval boundary", md_human)
            self.assertIn("AI prepares refund evidence, but a finance lead must approve refunds over 5M VND before execution.", md_human)
            self.assertIn("Out of scope (do not touch)", md_human)
            self.assertIn("Agents & permissions", md_human)
            self.assertIn("FIT-01", md_human)

            # Tech mode
            mm_tech = _run("contracts.py", "mindmap-md", str(fdir), "--mode", "tech")
            self.assertEqual(mm_tech.returncode, 0, mm_tech.stderr)
            md_tech = (fdir / "mindmap" / "decisions.md").read_text(encoding="utf-8")
            self.assertIn("ADR-001 boundary: Refund approval boundary", md_tech)
            self.assertIn("choice: agent_with_approval:", md_tech)
            self.assertIn("constraint: billing module must not import llm module directly", md_tech)

            # Backward-compatible without plain_summary
            dec_path = fdir / "decisions.json"
            dec = json.loads(dec_path.read_text(encoding="utf-8"))
            for d in dec["decisions"]:
                d.pop("plain_summary", None)
            dec_path.write_text(json.dumps(dec, indent=2), encoding="utf-8")
            self.assertEqual(_run("contracts.py", "render", str(fdir)).returncode, 0)
            val = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
            self.assertEqual(_run("contracts.py", "mindmap-md", str(fdir)).returncode, 0)
            md_fallback = (fdir / "mindmap" / "decisions.md").read_text(encoding="utf-8")
            self.assertIn("Summary: agent_with_approval:", md_fallback)

            # With fitness description present (schema-valid)
            fit_path = fdir / "fitness.json"
            fit_obj = json.loads(fit_path.read_text(encoding="utf-8"))
            fit_obj["checks"][0]["description"] = "Verify refund ledger boundary"
            fit_path.write_text(json.dumps(fit_obj, indent=2), encoding="utf-8")
            self.assertEqual(_run("contracts.py", "render", str(fdir)).returncode, 0)
            val_fit = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val_fit.returncode, 0, val_fit.stdout + val_fit.stderr)
            self.assertEqual(_run("contracts.py", "mindmap-md", str(fdir)).returncode, 0)
            md_fit = (fdir / "mindmap" / "decisions.md").read_text(encoding="utf-8")
            self.assertIn("FIT-01: Verify refund ledger boundary", md_fit)

    def test_run_fitness_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            fit = {
                "kind": "fitness",
                "checks": [
                    {"id": "FIT-01", "cmd": f'"{sys.executable}" -c "pass"', "expect": "exit0", "adr_refs": ["ADR-001"]},
                    {"id": "FIT-02", "cmd": f'"{sys.executable}" -c "import sys;sys.exit(3)"', "expect": "exit0", "adr_refs": ["ADR-002"]},
                ],
            }
            (fdir / "fitness.json").write_text(json.dumps(fit), encoding="utf-8")
            res = _run("run_fitness.py", str(fdir), "--cwd", td)
            self.assertEqual(res.returncode, 1)
            report = json.loads(res.stdout)
            self.assertFalse(report["ok"])
            self.assertTrue(Path(report["report_path"]).is_file())
            self.assertTrue(Path(report["report_path"]).with_suffix(".md").is_file())

    def test_ajr_and_adp_validate_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            shutil.copy2(EXAMPLES_DIR / "ajr.json", fdir / "ajr.json")
            shutil.copy2(EXAMPLES_DIR / "adp.json", fdir / "adp.json")

            ren = _run("contracts.py", "render", str(fdir))
            self.assertEqual(ren.returncode, 0, ren.stderr)
            self.assertTrue((fdir / "ajr.md").is_file())
            self.assertTrue((fdir / "adp.md").is_file())
            self.assertIn("generated-from: ajr.json sha256:", (fdir / "ajr.md").read_text(encoding="utf-8"))
            self.assertIn("generated-from: adp.json sha256:", (fdir / "adp.md").read_text(encoding="utf-8"))

            val = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val.returncode, 0, val.stdout)
            self.assertTrue(json.loads(val.stdout)["ok"])

    def test_adp_without_justified_ajr_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            shutil.copy2(EXAMPLES_DIR / "adp.json", fdir / "adp.json")
            _run("contracts.py", "render", str(fdir))

            val1 = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val1.returncode, 1)
            self.assertTrue(any("agent_justified" in e for e in json.loads(val1.stdout)["errors"]))

            ajr = json.loads((EXAMPLES_DIR / "ajr.json").read_text(encoding="utf-8"))
            ajr["verdict"] = "use_deterministic"
            (fdir / "ajr.json").write_text(json.dumps(ajr), encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            val2 = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val2.returncode, 1)
            self.assertTrue(any("agent_justified" in e for e in json.loads(val2.stdout)["errors"]))

    def test_readonly_subagent_with_autonomous_tier_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            sub = json.loads((fdir / "subagents.json").read_text(encoding="utf-8"))
            sub["roster"][1]["authority_tier"] = "autonomous"
            (fdir / "subagents.json").write_text(json.dumps(sub), encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            val = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val.returncode, 1)
            self.assertTrue(any("readonly agent" in e for e in json.loads(val.stdout)["errors"]))

    def test_brief_includes_adp_fields(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            res = _run("contracts.py", "brief", str(fdir), "--role", "billing-worker")
            self.assertEqual(res.returncode, 0, res.stderr)
            brief_txt = json.loads(res.stdout)["brief"]
            self.assertIn("Authority tier: execute_with_approval", brief_txt)
            self.assertIn("Handback trigger:", brief_txt)

    def test_init_scaffolds_and_validates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            fdir = repo / "specs" / "002-new"
            res = _run("contracts.py", "init", str(fdir), "--with-project-files")
            self.assertEqual(res.returncode, 0, res.stderr)
            for rel in (
                "AGENTS.md",
                "GEMINI.md",
                "CLAUDE.md",
                ".agents/rules/00-contracts.md",
                ".specify/memory/constitution.md",
                "specs/002-new/spec.md",
                "specs/002-new/plan.md",
                "specs/002-new/tasks.md",
                "specs/002-new/clarifications.json",
                "specs/002-new/clarifications.md",
            ):
                self.assertTrue((repo / rel).is_file(), f"Missing {rel}")

            val = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val.returncode, 0, val.stdout)
            self.assertTrue(json.loads(val.stdout)["ok"])

    def test_clarifications_not_ready_warns_with_approved_adr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fdir = Path(td) / "specs" / "001-demo"
            self._copy_examples(fdir)
            clar = json.loads((EXAMPLES_DIR / "clarifications.json").read_text(encoding="utf-8"))
            clar["ready_for_adr"] = False
            (fdir / "clarifications.json").write_text(json.dumps(clar), encoding="utf-8")
            _run("contracts.py", "render", str(fdir))

            val = _run("contracts.py", "validate", str(fdir))
            self.assertEqual(val.returncode, 0, val.stdout)
            out = json.loads(val.stdout)
            self.assertTrue(out["ok"])
            self.assertTrue(any("ready_for_adr=false" in w for w in out["warnings"]))

    def test_doctor_passes(self) -> None:
        res = _run("contracts.py", "doctor", "--json")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(json.loads(res.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
