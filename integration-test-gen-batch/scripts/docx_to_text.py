#!/usr/bin/env python3
"""Convert a .docx specification to Markdown-ish text (headings, paragraphs, lists, tables).

Standard library only (zipfile + xml), so no installation is required.
Embedded images (e.g. flowcharts) are listed as placeholders; ask the user for a PDF/image export if they matter.

Usage:
  python3 docx_to_text.py <file.docx> [-o output.md]
"""
import argparse
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def load_styles(z: zipfile.ZipFile) -> dict:
    """styleId -> style name (lowercase)."""
    try:
        root = ET.fromstring(z.read("word/styles.xml"))
    except KeyError:
        return {}
    styles = {}
    for s in root.iter(W + "style"):
        sid = s.get(W + "styleId")
        name = s.find(W + "name")
        if sid and name is not None:
            styles[sid] = (name.get(W + "val") or "").lower()
    return styles


def para_text(p) -> str:
    parts = []
    for node in p.iter():
        if node.tag == W + "t":
            parts.append(node.text or "")
        elif node.tag == W + "tab":
            parts.append("\t")
        elif node.tag in (W + "br", W + "cr"):
            parts.append("\n")
        elif node.tag == W + "drawing" or node.tag.endswith("}pict"):
            parts.append("[圖片]")
    return "".join(parts).strip()


def heading_level(p, styles: dict) -> int:
    ppr = p.find(W + "pPr")
    if ppr is None:
        return 0
    outline = ppr.find(W + "outlineLvl")
    if outline is not None:
        try:
            return int(outline.get(W + "val")) + 1
        except (TypeError, ValueError):
            pass
    ps = ppr.find(W + "pStyle")
    if ps is None:
        return 0
    sid = ps.get(W + "val") or ""
    name = styles.get(sid, sid.lower())
    if name == "title":
        return 1
    m = re.search(r"(?:heading|標題)\s*(\d)", name) or re.search(r"(?:heading|標題)\s*(\d)", sid.lower())
    return int(m.group(1)) if m else 0


def is_list_item(p) -> bool:
    ppr = p.find(W + "pPr")
    return ppr is not None and ppr.find(W + "numPr") is not None


def cell_text(tc) -> str:
    texts = [para_text(p) for p in tc.findall(W + "p")]
    return "<br>".join(t for t in texts if t).replace("|", "\\|").replace("\n", "<br>")


def table_md(tbl) -> str:
    rows = []
    for tr in tbl.findall(W + "tr"):
        rows.append([cell_text(tc) for tc in tr.findall(W + "tc")])
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


def convert(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        styles = load_styles(z)
        body = ET.fromstring(z.read("word/document.xml")).find(W + "body")
    blocks = []
    for el in body:
        if el.tag == W + "p":
            text = para_text(el)
            if not text:
                continue
            lvl = heading_level(el, styles)
            if lvl:
                blocks.append("#" * min(lvl, 6) + " " + text)
            elif is_list_item(el):
                blocks.append("- " + text)
            else:
                blocks.append(text)
        elif el.tag == W + "tbl":
            md = table_md(el)
            if md:
                blocks.append(md)
    return "\n\n".join(blocks) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("docx")
    ap.add_argument("-o", "--output")
    a = ap.parse_args()
    md = convert(a.docx)
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(md)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
