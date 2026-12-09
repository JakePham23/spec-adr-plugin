#!/usr/bin/env python3
"""Render a Markdown mindmap into an interactive HTML file using assets/mindmap-template.html."""

import argparse
import json
from pathlib import Path
import sys
import urllib.parse


def render_mindmap(in_md: Path, out_html: Path, template_path: Path | None = None) -> dict:
    """Render in_md into out_html and return a status dict."""
    if not in_md.is_file():
        raise FileNotFoundError(f"Input markdown not found: {in_md}")
    if template_path is None:
        template_path = Path(__file__).resolve().parent.parent / "assets" / "mindmap-template.html"
    template = template_path.read_text(encoding="utf-8")
    placeholder = "__WFADR_MINDMAP_MD__"
    if template.count(placeholder) != 1:
        raise ValueError(f"Expected 1 placeholder in {template_path}, found {template.count(placeholder)}")
    md_text = in_md.read_text(encoding="utf-8")
    encoded = urllib.parse.quote(md_text, safe="-_.!~*'()")
    html_out = template.replace(placeholder, encoded)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html_out, encoding="utf-8")
    return {"ok": True, "input": str(in_md), "output": str(out_html), "bytes": len(html_out.encode("utf-8"))}


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Markdown mindmap to interactive HTML.")
    parser.add_argument("in_md", help="Input markdown file path")
    parser.add_argument("out_html", help="Output HTML file path")
    args = parser.parse_args()
    try:
        res = render_mindmap(Path(args.in_md), Path(args.out_html))
        print(json.dumps(res, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
