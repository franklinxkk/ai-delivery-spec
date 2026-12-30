#!/usr/bin/env python3
"""Typeset a local PRD or prepare an editable Word template into a new Word document, with an optional PDF proof."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

try:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, Cm, RGBColor
    from PIL import Image
except ImportError as e:
    raise SystemExit("Word 输出可选依赖缺失。请在本解释器安装 python-docx 和 Pillow。") from e


def element(name, **attrs):
    node = OxmlElement("w:" + name)
    for key, val in attrs.items():
        node.set(qn("w:" + key), str(val))
    return node


def sheet(*, template=False):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2.35)
    s.top_margin = s.bottom_margin = Cm(2.15)
    for name, size in (("Normal", 11), ("Heading 1", 21), ("Heading 2", 15), ("Heading 3", 12), ("Caption", 9.5)):
        style = doc.styles[name]
        fmt = style.paragraph_format
        fmt.space_after, fmt.line_spacing, fmt.widow_control = Pt(5 if name != "Caption" else 8), 1.15, True
        if template:
            fmt.line_spacing = 1.02
            fmt.space_after = Pt(4)
        fmt.keep_with_next = name.startswith("Heading")
        fmt.space_before = Pt({"Heading 2": 13, "Heading 3": 9}.get(name, 0))
        if name.startswith("Heading"):
            style.font.bold = True
        if name == "Caption":
            style.font.bold = False
        style.font.name, style.font.size = "Calibri", Pt(size)
        style.font.color.rgb = RGBColor.from_string({
            "Heading 1": "102D42", "Heading 2": "06625E", "Heading 3": "173D54", "Caption": "496477"
        }.get(name, "243748"))
        style.font.italic = False
        fonts = style._element.rPr.rFonts
        for item in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
            fonts.attrib.pop(qn("w:" + item), None)
        fonts.set(qn("w:eastAsia"), "微软雅黑")
    s.footer_distance = Cm(1.08)
    return doc


def folio(doc):
    p = doc.sections[0].footer.paragraphs[0]
    p.style = doc.styles["Caption"]
    fmt = p.paragraph_format
    fmt.keep_with_next = False
    fmt.space_after = Pt(0)
    fmt.tab_stops.add_tab_stop(Cm(16.25), WD_TAB_ALIGNMENT.RIGHT)
    edge = element("pBdr")
    edge.append(element("top", val="single", sz=6, space=6, color="C9DADB"))
    p._p.get_or_add_pPr().append(edge)
    title = next((x for x in doc.paragraphs if x.style.name == "Heading 1"), None)
    if title and 0 < len(title.text) <= 28 and "{" not in title.text:
        # Keep running titles live after Word edits.
        p._p.append(element("fldSimple", instr="STYLEREF 1"))
    p.add_run("\t")
    p._p.append(element("fldSimple", instr="PAGE"))
    p.add_run("  /  ")
    p._p.append(element("fldSimple", instr="NUMPAGES"))


def inline(p, line):
    for chunk in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", line):
        if chunk.startswith("**") and chunk.endswith("**") and len(chunk) > 4:
            p.add_run(chunk[2:-2]).bold = True
        elif chunk.startswith("`") and chunk.endswith("`") and len(chunk) > 2:
            p.add_run(chunk[1:-1]).font.name = "Consolas"
        else:
            p.add_run(chunk)


def cells(line):
    return [v.strip().replace(r"\|", "|") for v in re.split(r"(?<!\\)\|", line.strip()[1:-1])]


def draw_table(doc, lines, where, *, template=False):
    rows = [cells(v) for v in lines]
    count = len(rows[0])
    if len(rows) < 3 or any(len(row) != count for row in rows) or not all(
        re.fullmatch(r":?-{3,}:?", v) for v in rows[1]
    ):
        raise ValueError(f"第 {where} 行表头、分隔行或列数不一致。检查竖线，单元格内的竖线请转义。")
    del rows[1]
    if count > 7:
        raise ValueError(f"第 {where} 行有 {count} 列。请沿用团队宽表或横向排版，此排版器只处理 1 至 7 列。")
    t = doc.add_table(rows=0, cols=count)
    t.autofit = False
    margins = element("tblCellMar")
    for side in ("left", "right"):
        margins.append(element(side, w=108, type="dxa"))
    t._tbl.tblPr.append(margins)
    # Chinese headers take more width than Latin identifiers of the same length.
    # Reserve a readable header before sharing spare space by longest cell.
    def units(value):
        return sum(1 if ord(ch) > 255 else 0.55 for ch in value)
    weights = [min(32, max(6, max(units(row[i]) for row in rows))) ** 0.55 for i in range(count)]
    floors = [min(11, max(4, units(v))) * .39 + .45 for v in rows[0]]
    spare = 16.3 - sum(floors)
    if spare > 0:
        weights = [m + spare * v / sum(weights) for m, v in zip(floors, weights)]
    numbered = count > 1 and rows[0][0] == "序号" and all(
        re.fullmatch(r"(?:[0-9]{1,3}|\{[0-9]{1,3}\})", r[0]) for r in rows[1:]
    )
    if numbered:
        # Short row numbers leave more space for controls and explanations.
        first = 1.55
        available = 16.3 - first
        widths = [available * n / sum(weights[1:]) for n in weights[1:]]
        # Give surplus from short labels to the column with the longest prose.
        lengths = [max(units(r[j]) for r in rows) for j in range(1, count)]
        longest = lengths.index(max(lengths))
        for j, size in enumerate(lengths):
            if j != longest:
                excess = max(0, widths[j] - max(2.4, .41 * size + .5))
                widths[j] -= excess
                widths[longest] += excess
        weights = [first, *widths]
    for c, w in zip(t.columns, weights):
        c.width = Cm(16.3 * w / sum(weights))
    lines = element("tblBorders")
    for pos in ("top", "bottom", "insideH"):
        lines.append(element(pos, val="single", sz=5, color="BFCDDA"))
    t._tbl.tblPr.append(lines)
    compact = len(rows) <= 6 and sum(len(v) for row in rows for v in row) <= 320
    for i, row in enumerate(rows):
        r = t.add_row()
        props = r._tr.get_or_add_trPr()
        props.append(element("cantSplit"))
        if not i:
            props.append(element("tblHeader"))
        for j, (cell, value) in enumerate(zip(r.cells, row)):
            cell.width = t.columns[j].width
            p = cell.paragraphs[0]
            if not i and units(value) > cell.width.cm / .39 - 1.2:
                breaks = [k + 1 for k, ch in enumerate(value) if ch == "，"]
                if breaks and not any(mark in value for mark in ("`", "**")):
                    cut = min(breaks, key=lambda k: abs(units(value[:k]) - units(value[k:])))
                    if min(units(value[:cut]), units(value[cut:])) >= 3:
                        value = value[:cut] + "\n" + value[cut:]
            inline(p, value)
            if numbered and j == 0:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next = not i or (compact and i < len(rows) - 1)
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(4 if numbered else 5)
            p.paragraph_format.line_spacing = 1.04 if template or numbered else 1.12
            for run in p.runs:
                run.font.size = Pt(10.5)
                if not i:
                    run.bold = True
            if not i:
                cell._tc.get_or_add_tcPr().append(element("shd", fill="E3EFEE"))


def measure_picture(folder, label, src):
    limit = 16.3
    if custom := re.fullmatch(r'(.+?)\s+"([0-9]+(?:\.[0-9]+)?)cm"', src):
        src = custom[1]
        limit = float(custom[2])
        if not 1 <= limit <= 16.3:
            raise ValueError("请将图片宽度设在 1 至 16.3 cm 之间。")
    f = (folder / src).resolve()
    if not label.strip() or folder not in f.parents or not f.is_file() or f.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError(f"图片 {src} 需要图题和稿件目录内的 PNG/JPG，请检查路径。")
    with Image.open(f) as im:
        w, h = im.size
        im.verify()
    width = min(limit, 18.5 * w / h, w * 2.54 / 96)
    if h / w > 1.7:
        print(f"复核长图可读性，必要时分段截取关键操作。{src}")
    return f, width


def draw_figures(doc, folder, images):
    pair = len(images) == 2
    if pair:
        grid = doc.add_table(rows=1, cols=2)
        grid.autofit = False
        row = grid.rows[0]
        row._tr.get_or_add_trPr().append(element("cantSplit"))
    for index, (label, src) in enumerate(images):
        f, width = measure_picture(folder, label, src)
        box = row.cells[index] if pair else doc
        p = box.paragraphs[0] if pair else doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt = p.paragraph_format
        fmt.keep_with_next = True
        fmt.space_before, fmt.space_after, fmt.line_spacing = Pt(6), Pt(4), 1
        shape = p.add_run().add_picture(str(f), width=Cm(min(width, 7.5) if pair else width))
        shape._inline.docPr.set("descr", label)
        cap = box.add_paragraph(label, style="Caption")
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.keep_together = True
        cap.paragraph_format.keep_with_next = pair
        if pair:
            p._p.addprevious(cap._p)
            cap.paragraph_format.space_before = Pt(5)
            cap.paragraph_format.space_after = Pt(0)
            cap.runs[0].bold = True


def compose(source, *, template=False):
    source = source.resolve()
    lines = source.read_text(encoding="utf-8-sig").splitlines()
    doc = sheet(template=template)
    i = 0
    if lines and lines[0] == "---":
        if "---" not in lines[1:]:
            raise ValueError("请补全稿件开头的元数据结束行。")
        i = lines.index("---", 1) + 1
    if template:
        guide = Path(__file__).resolve().parents[1] / "references/templates/unified-requirement-prd-template.md"
        hints = set(re.findall(r"(?m)^<!-- ([^<>\n]+) -->\s*\n\|", guide.read_text(encoding="utf-8")))
        note = doc.add_paragraph(style="Caption")
        note.paragraph_format.keep_with_next = True
        note.add_run("填写说明　").bold = True
        note.add_run("替换花括号中的内容，按需复制功能章节。交付前删除提示和空白栏目。")
    new_page = False
    while i < len(lines):
        text = lines[i].strip()
        i += 1
        if not text or text in ("---", "***", "___") or re.fullmatch(r"<!--\s*ADS:[^>]+-->", text):
            continue
        if text == "<!-- page -->":
            new_page = True
            continue
        if template and re.fullmatch(r"<!--[^<>]+-->", text):
            # Only surface guidance intentionally marked for a public worksheet.
            hint = text[4:-3].strip()
            if hint in hints:
                p = doc.add_paragraph(hint, style="Caption")
                p.paragraph_format.keep_with_next = True
            continue
        heading = re.fullmatch(r"(#{1,3})\s+(.+)", text)
        if new_page and not heading:
            doc.add_page_break()
        if heading:
            title = doc.add_heading(level=len(heading[1]))
            title.paragraph_format.page_break_before = new_page
            inline(title, heading[2])
        elif text.startswith("!["):
            token = r"!\[([^\]]*)\]\((.+?)\)"
            m = re.fullmatch(token + r"\s+" + token, text) or re.fullmatch(token, text)
            if not m or any("![" in v for v in m.groups()):
                raise ValueError(f"第 {i} 行需要一张独立图片或两张用空格分隔的并排图片。")
            draw_figures(doc, source.parent, list(zip(m.groups()[::2], m.groups()[1::2])))
        elif text.startswith("|") and text.endswith("|"):
            start = i
            while i < len(lines) and re.fullmatch(r"\|.*\|", lines[i].strip()):
                i += 1
            draw_table(doc, lines[start-1:i], start, template=template)
        elif text.startswith("```"):
            start = i
            while i < len(lines) and lines[i].strip() != "```":
                i += 1
            if i == len(lines):
                raise ValueError(f"第 {start} 行起的数据示例缺少结束行。")
            p = doc.add_paragraph()
            r = p.add_run("\n".join(lines[start:i]))
            r.font.name, r.font.size = "Consolas", Pt(10)
            i += 1
        elif "<!--" in text or "![" in text or text.startswith("####"):
            raise ValueError(f"第 {i} 行仍有注释、非独立图片或过深的标题，请先整理待分发正文。")
        else:
            bullet = text.startswith("- ")
            para = doc.add_paragraph(style="List Bullet" if bullet else "Normal")
            if para._p.getprevious() is not None and para._p.getprevious().tag == qn("w:tbl"):
                para.paragraph_format.space_before = Pt(8)
            inline(para, text[2:] if bullet else text)
        new_page = False
    if not doc.tables and not any(p.text.strip() or p._p.xpath(".//w:drawing") for p in doc.paragraphs):
        raise ValueError("没有可排版的正文。")
    folio(doc)
    return doc

def proof(path):
    if office := (shutil.which("soffice") or shutil.which("libreoffice")):
        subprocess.run([office, "-env:UserInstallation=" + (path.parent / "profile").as_uri(),
                        "--headless", "--convert-to", "pdf", "--outdir", str(path.parent), str(path)],
                       timeout=120, check=True)
    elif os.name == "nt":
        script = """
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject Word.Application
try {
    $app.Visible = $false
    $app.DisplayAlerts = 0
    $app.AutomationSecurity = 3
    $doc = $app.Documents.Open($env:ADS_PROOF, $false, $true, $false)
    try { $doc.ExportAsFixedFormat([IO.Path]::ChangeExtension($env:ADS_PROOF, 'pdf'), 17) }
    finally { $doc.Close(0) }
} finally { $app.Quit() }
"""
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       env=dict(os.environ, ADS_PROOF=str(path)), check=True, timeout=120)
    else:
        raise ValueError("未找到 LibreOffice。可省略 --pdf，仅生成 Word。")
    result = path.with_suffix(".pdf")
    if not result.is_file() or not result.read_bytes().startswith(b"%PDF"):
        raise ValueError("未能生成 PDF，请检查本地排版环境。")
    return result


def main():
    ap = argparse.ArgumentParser(description="将已整理的 Markdown 需求文档或填写模板排成新 Word，不改原件。")
    ap.add_argument("source", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--template", action="store_true", help="制作待填写的 Word 母版，保留填写提示，不用于正式分发稿")
    ap.add_argument("--pdf", action="store_true", help="同时输出供人工复核的 PDF，需 LibreOffice 或 Windows Word")
    args = ap.parse_args()
    out = args.output.absolute()
    if out.suffix.lower() != ".docx" or args.source.suffix.lower() != ".md":
        ap.error("请提供 .md 输入和新 .docx 输出路径")
    outputs = [out] + ([out.with_suffix(".pdf")] if args.pdf else [])
    try:
        for dest in outputs:
            if dest.exists() or dest.is_symlink():
                raise ValueError(f"目标已存在，请另选文件名。{dest}")
        doc = compose(args.source, template=args.template)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as td:
            draft = Path(td) / "proof.docx"
            doc.save(draft)
            files = [draft] + ([proof(draft)] if args.pdf else [])
            for origin, dest in zip(files, outputs):
                with origin.open("rb") as src, dest.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                print(dest)
        print("已生成待填写模板，不能用于业务验收。" if args.template else "文件已生成。请复核换页、图文对应、数据与权限，未检验业务结论。")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        ap.error(str(e))


if __name__ == "__main__":
    main()
