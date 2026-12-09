#!/usr/bin/env python3
"""Extract drawing/shape/image/connector layout and coordinates from .xlsx or .drawio files."""

import argparse
import base64
import html
import json
import math
from pathlib import Path
import posixpath
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
import zlib

EMU_PER_PX = 9525.0


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _col_letter(idx_0: int) -> str:
    n = idx_0 + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _cell_ref(col_0: int, row_0: int) -> str:
    return f"{_col_letter(col_0)}{row_0 + 1}"


def _resolve_zip_path(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_part)
    return posixpath.normpath(posixpath.join(base_dir, target))


def _rels_path_for(part_path: str) -> str:
    d = posixpath.dirname(part_path)
    b = posixpath.basename(part_path)
    return posixpath.join(d, "_rels", f"{b}.rels") if d else posixpath.join("_rels", f"{b}.rels")


def _parse_rels(zf: zipfile.ZipFile, part_path: str) -> dict[str, str]:
    rp = _rels_path_for(part_path)
    if rp not in zf.namelist():
        return {}
    root = ET.fromstring(zf.read(rp))
    out: dict[str, str] = {}
    for elem in root:
        if _local(elem.tag) == "Relationship":
            rid = elem.attrib.get("Id")
            tgt = elem.attrib.get("Target")
            if rid and tgt:
                out[rid] = _resolve_zip_path(part_path, tgt)
    return out


def _col_width_to_px(width: float) -> int:
    return math.trunc(width * 7.0 + 5.0)


def _pt_to_px(pt: float) -> float:
    return pt * 96.0 / 72.0


def _parse_sheet_metrics(sheet_root: ET.Element) -> tuple[dict[int, int], int, dict[int, float], float]:
    col_px: dict[int, int] = {}
    row_px: dict[int, float] = {}
    default_col_px = 64
    default_row_px = 20.0

    for elem in sheet_root.iter():
        lname = _local(elem.tag)
        if lname == "sheetFormatPr":
            dcw = elem.attrib.get("defaultColWidth")
            drh = elem.attrib.get("defaultRowHeight")
            if dcw:
                try:
                    default_col_px = _col_width_to_px(float(dcw))
                except ValueError:
                    pass
            if drh:
                try:
                    default_row_px = _pt_to_px(float(drh))
                except ValueError:
                    pass
        elif lname == "col":
            try:
                cmin = int(elem.attrib.get("min", "0"))
                cmax = int(elem.attrib.get("max", "0"))
                w = float(elem.attrib.get("width", "0"))
            except ValueError:
                continue
            if cmin > 0 and cmax >= cmin and w > 0:
                px = _col_width_to_px(w)
                for c in range(cmin - 1, cmax):
                    col_px[c] = px
        elif lname == "row":
            r_str = elem.attrib.get("r")
            ht_str = elem.attrib.get("ht")
            if r_str and ht_str:
                try:
                    row_px[int(r_str) - 1] = _pt_to_px(float(ht_str))
                except ValueError:
                    pass
    return col_px, default_col_px, row_px, default_row_px


def _cum_x(col_0: int, col_off_emu: int, col_px: dict[int, int], def_col: int) -> float:
    x = sum(col_px.get(c, def_col) for c in range(max(0, col_0)))
    return round(x + col_off_emu / EMU_PER_PX, 2)


def _cum_y(row_0: int, row_off_emu: int, row_px: dict[int, float], def_row: float) -> float:
    y = sum(row_px.get(r, def_row) for r in range(max(0, row_0)))
    return round(y + row_off_emu / EMU_PER_PX, 2)


def _child(elem: ET.Element, name: str) -> ET.Element | None:
    for c in elem:
        if _local(c.tag) == name:
            return c
    return None


def _int_child(elem: ET.Element, name: str, default: int = 0) -> int:
    c = _child(elem, name)
    if c is not None and c.text:
        try:
            return int(c.text.strip())
        except ValueError:
            pass
    return default


def _find_cnvpr(obj_elem: ET.Element) -> tuple[str | None, str | None]:
    for el in obj_elem.iter():
        if _local(el.tag) == "cNvPr":
            return el.attrib.get("id"), el.attrib.get("name")
    return None, None


def _extract_anchor_info(
    anchor_elem: ET.Element,
    col_px: dict[int, int],
    def_col: int,
    row_px: dict[int, float],
    def_row: float,
) -> tuple[dict, dict, str | None]:
    kind_tag = _local(anchor_elem.tag)
    if kind_tag == "twoCellAnchor":
        fr = _child(anchor_elem, "from")
        to = _child(anchor_elem, "to")
        fc, fco, frw, fro = (
            _int_child(fr, "col"),
            _int_child(fr, "colOff"),
            _int_child(fr, "row"),
            _int_child(fr, "rowOff"),
        ) if fr is not None else (0, 0, 0, 0)
        tc, tco, trw, tro = (
            _int_child(to, "col"),
            _int_child(to, "colOff"),
            _int_child(to, "row"),
            _int_child(to, "rowOff"),
        ) if to is not None else (fc, fco, frw, fro)
        x1 = _cum_x(fc, fco, col_px, def_col)
        y1 = _cum_y(frw, fro, row_px, def_row)
        x2 = _cum_x(tc, tco, col_px, def_col)
        y2 = _cum_y(trw, tro, row_px, def_row)
        anchor = {"kind": "twoCell", "from": _cell_ref(fc, frw), "to": _cell_ref(tc, trw)}
        bbox = {"x": x1, "y": y1, "w": round(max(0.0, x2 - x1), 2), "h": round(max(0.0, y2 - y1), 2), "approx": True}
        return anchor, bbox, f"{_cell_ref(fc, frw)}:{_cell_ref(tc, trw)}"

    if kind_tag == "oneCellAnchor":
        fr = _child(anchor_elem, "from")
        ext = _child(anchor_elem, "ext")
        fc, fco, frw, fro = (
            _int_child(fr, "col"),
            _int_child(fr, "colOff"),
            _int_child(fr, "row"),
            _int_child(fr, "rowOff"),
        ) if fr is not None else (0, 0, 0, 0)
        cx = int(ext.attrib.get("cx", "0")) if ext is not None else 0
        cy = int(ext.attrib.get("cy", "0")) if ext is not None else 0
        x1 = _cum_x(fc, fco, col_px, def_col)
        y1 = _cum_y(frw, fro, row_px, def_row)
        anchor = {"kind": "oneCell", "from": _cell_ref(fc, frw)}
        bbox = {"x": x1, "y": y1, "w": round(cx / EMU_PER_PX, 2), "h": round(cy / EMU_PER_PX, 2), "approx": True}
        return anchor, bbox, _cell_ref(fc, frw)

    pos = _child(anchor_elem, "pos")
    ext = _child(anchor_elem, "ext")
    px_x = int(pos.attrib.get("x", "0")) / EMU_PER_PX if pos is not None else 0.0
    px_y = int(pos.attrib.get("y", "0")) / EMU_PER_PX if pos is not None else 0.0
    cx = int(ext.attrib.get("cx", "0")) / EMU_PER_PX if ext is not None else 0.0
    cy = int(ext.attrib.get("cy", "0")) / EMU_PER_PX if ext is not None else 0.0
    return {"kind": "absolute"}, {"x": round(px_x, 2), "y": round(px_y, 2), "w": round(cx, 2), "h": round(cy, 2), "approx": True}, None


def _parse_drawing_objects(
    elem: ET.Element,
    anchor: dict,
    bbox: dict,
    cells_cov: str | None,
    drawing_rels: dict[str, str],
    objects: list[dict],
    edges: list[dict],
    cells_covered: dict[str, str],
    z_counter: list[int],
    group_id: str | None = None,
) -> None:
    lname = _local(elem.tag)
    if lname == "grpSp":
        raw_gid, gname = _find_cnvpr(elem)
        gid = f"obj-{raw_gid}" if raw_gid else f"grp-{z_counter[0]}"
        z = z_counter[0]
        z_counter[0] += 1
        objects.append({
            "id": gid,
            "type": "group",
            "name": gname or gid,
            "anchor": anchor,
            "bbox_px": bbox,
            "group": group_id,
            "z": z,
        })
        if cells_cov:
            cells_covered[gid] = cells_cov
        for child in elem:
            if _local(child.tag) in {"sp", "pic", "cxnSp", "grpSp", "graphicFrame"}:
                _parse_drawing_objects(
                    child, anchor, bbox, cells_cov, drawing_rels, objects, edges, cells_covered, z_counter, group_id=gid
                )
        return

    raw_id, name = _find_cnvpr(elem)
    oid = f"obj-{raw_id}" if raw_id else f"obj-auto-{z_counter[0]}"
    z = z_counter[0]
    z_counter[0] += 1

    if lname == "pic":
        media = None
        for el in elem.iter():
            if _local(el.tag) == "blip":
                for k, v in el.attrib.items():
                    if _local(k) in {"embed", "link"}:
                        media = drawing_rels.get(v, v)
                        break
        objects.append({
            "id": oid,
            "type": "picture",
            "name": name or oid,
            "media": media,
            "anchor": anchor,
            "bbox_px": bbox,
            "group": group_id,
            "z": z,
        })
    elif lname == "sp":
        texts = [el.text for el in elem.iter() if _local(el.tag) == "t" and el.text]
        geom = None
        for el in elem.iter():
            if _local(el.tag) == "prstGeom":
                geom = el.attrib.get("prst")
                break
        objects.append({
            "id": oid,
            "type": "shape",
            "name": name or oid,
            "geom": geom,
            "text": "".join(texts),
            "anchor": anchor,
            "bbox_px": bbox,
            "group": group_id,
            "z": z,
        })
    elif lname == "cxnSp":
        src_id = None
        tgt_id = None
        for el in elem.iter():
            t = _local(el.tag)
            if t == "stCxn" and "id" in el.attrib:
                src_id = f"obj-{el.attrib['id']}"
            elif t == "endCxn" and "id" in el.attrib:
                tgt_id = f"obj-{el.attrib['id']}"
        objects.append({
            "id": oid,
            "type": "connector",
            "name": name or oid,
            "source": src_id,
            "target": tgt_id,
            "anchor": anchor,
            "bbox_px": bbox,
            "group": group_id,
            "z": z,
        })
        if src_id or tgt_id:
            edges.append({"id": oid, "source": src_id, "target": tgt_id})
    elif lname == "graphicFrame":
        objects.append({
            "id": oid,
            "type": "chart",
            "name": name or oid,
            "anchor": anchor,
            "bbox_px": bbox,
            "group": group_id,
            "z": z,
        })

    if cells_cov:
        cells_covered[oid] = cells_cov


def parse_xlsx(path: Path) -> dict:
    with zipfile.ZipFile(path, "r") as zf:
        wb_xml = ET.fromstring(zf.read("xl/workbook.xml"))
        wb_rels = _parse_rels(zf, "xl/workbook.xml")
        sheets_out: list[dict] = []

        for elem in wb_xml.iter():
            if _local(elem.tag) != "sheet":
                continue
            sheet_name = elem.attrib.get("name", "Sheet")
            rid = None
            for k, v in elem.attrib.items():
                if _local(k) == "id":
                    rid = v
                    break
            if not rid or rid not in wb_rels:
                continue
            sheet_path = wb_rels[rid]
            if sheet_path not in zf.namelist():
                continue
            sheet_root = ET.fromstring(zf.read(sheet_path))
            col_px, def_col, row_px, def_row = _parse_sheet_metrics(sheet_root)
            sheet_rels = _parse_rels(zf, sheet_path)

            objects: list[dict] = []
            edges: list[dict] = []
            cells_covered: dict[str, str] = {}
            z_counter = [0]

            for s_el in sheet_root.iter():
                if _local(s_el.tag) != "drawing":
                    continue
                d_rid = None
                for k, v in s_el.attrib.items():
                    if _local(k) == "id":
                        d_rid = v
                        break
                if not d_rid or d_rid not in sheet_rels:
                    continue
                drawing_path = sheet_rels[d_rid]
                if drawing_path not in zf.namelist():
                    continue
                drawing_rels = _parse_rels(zf, drawing_path)
                drawing_root = ET.fromstring(zf.read(drawing_path))
                for anchor_el in drawing_root:
                    if _local(anchor_el.tag) not in {"twoCellAnchor", "oneCellAnchor", "absoluteAnchor"}:
                        continue
                    anchor, bbox, cov = _extract_anchor_info(anchor_el, col_px, def_col, row_px, def_row)
                    for child in anchor_el:
                        if _local(child.tag) in {"sp", "pic", "cxnSp", "grpSp", "graphicFrame"}:
                            _parse_drawing_objects(
                                child, anchor, bbox, cov, drawing_rels, objects, edges, cells_covered, z_counter
                            )

            sheets_out.append({
                "sheet": sheet_name,
                "objects": objects,
                "edges": edges,
                "cells_covered": cells_covered,
            })

    return {"kind": "office_layout", "format": "xlsx", "source": str(path), "sheets": sheets_out}


def _strip_html(raw: str) -> str:
    unescaped = html.unescape(raw)
    return re.sub(r"<[^>]+>", "", unescaped).strip()


def _decode_diagram(diagram_el: ET.Element) -> ET.Element:
    for child in diagram_el:
        if _local(child.tag) == "mxGraphModel":
            return child
    text = (diagram_el.text or "").strip()
    if not text:
        raise ValueError("Empty diagram element in .drawio")
    raw = base64.b64decode(text)
    inflated = zlib.decompress(raw, -15)
    xml_str = urllib.parse.unquote(inflated.decode("utf-8"))
    return ET.fromstring(xml_str)


def parse_drawio(path: Path) -> dict:
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    diagrams = [root] if _local(root.tag) == "mxGraphModel" else [el for el in root.iter() if _local(el.tag) == "diagram"]
    pages: list[dict] = []
    for idx, diag in enumerate(diagrams):
        model = diag if _local(diag.tag) == "mxGraphModel" else _decode_diagram(diag)
        name = diag.attrib.get("name", f"Page-{idx + 1}")
        objects: list[dict] = []
        edges: list[dict] = []
        for z, cell in enumerate(model.iter()):
            if _local(cell.tag) != "mxCell":
                continue
            cid = cell.attrib.get("id", f"cell-{z}")
            if cell.attrib.get("vertex") == "1":
                geom = _child(cell, "mxGeometry")
                bbox = {
                    "x": float(geom.attrib.get("x", 0)) if geom is not None else 0.0,
                    "y": float(geom.attrib.get("y", 0)) if geom is not None else 0.0,
                    "w": float(geom.attrib.get("width", 0)) if geom is not None else 0.0,
                    "h": float(geom.attrib.get("height", 0)) if geom is not None else 0.0,
                }
                objects.append({
                    "id": cid,
                    "type": "vertex",
                    "text": _strip_html(cell.attrib.get("value", "")),
                    "parent": cell.attrib.get("parent"),
                    "bbox_px": bbox,
                    "z": z,
                })
            elif cell.attrib.get("edge") == "1":
                edges.append({
                    "id": cid,
                    "source": cell.attrib.get("source"),
                    "target": cell.attrib.get("target"),
                    "label": _strip_html(cell.attrib.get("value", "")),
                })
        pages.append({"page": name, "objects": objects, "edges": edges})
    return {"kind": "office_layout", "format": "drawio", "source": str(path), "pages": pages}


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract layout objects and coordinates from .xlsx or .drawio.")
    parser.add_argument("input_file", help="Path to .xlsx or .drawio file")
    parser.add_argument("--out", help="Optional output JSON path")
    args = parser.parse_args()

    src = Path(args.input_file)
    ext = src.suffix.lower()
    if ext in {".docx", ".pptx"}:
        print(json.dumps({"ok": False, "error": "use genoffice docs/slides read"}), file=sys.stderr)
        return 2
    if not src.is_file():
        print(json.dumps({"ok": False, "error": f"File not found: {src}"}), file=sys.stderr)
        return 2

    if ext == ".xlsx":
        data = parse_xlsx(src)
    elif ext == ".drawio":
        data = parse_drawio(src)
    else:
        print(json.dumps({"ok": False, "error": f"Unsupported extension: {ext}"}), file=sys.stderr)
        return 2

    out_text = json.dumps(data, indent=2, ensure_ascii=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text + "\n", encoding="utf-8")
    print(out_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
