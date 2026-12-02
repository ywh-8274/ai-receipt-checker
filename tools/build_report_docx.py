# 과제6 보고서 Word 파일 만들기: report/과제6_보고서.md → report/과제6)AI 모델 평가 및 개선_2026116772_양우희.docx
# 실행: python tools/build_report_docx.py   (필요: pip install python-docx)
# 보고서 마크다운에서 쓰는 문법(제목, 표, 그림, 목록, 인용, 코드블록, **굵게**, `코드`)만 변환한다.
import pathlib
import re

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORT = ROOT / "report"
SRC = REPORT / "과제6_보고서.md"
OUT = REPORT / "과제6)AI 모델 평가 및 개선_2026116772_양우희.docx"
FONT, MONO = "맑은 고딕", "Consolas"
BLUE = RGBColor(0x1F, 0x4F, 0xA8)
TEXT_W = 17.0  # A4 21cm - 여백 2cm x2 (cm)


def set_font(run, name=FONT, size=None, bold=None, color=None):
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for k in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(k), name if name != MONO or k != "w:eastAsia" else FONT)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def shade(cell, hex_fill):
    tcpr = cell._element.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcpr.append(shd)


def bottom_border(par, color="2F6FDB", size=12):
    ppr = par._element.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    b = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", str(size)), ("w:space", "4"), ("w:color", color)):
        b.set(qn(k), v)
    bdr.append(b)
    ppr.append(bdr)


INLINE = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")


def add_inline(par, text, size=10.5, color=None, bold=False):
    text = text.replace("\\*", "*")
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            set_font(par.add_run(part[2:-2]), size=size, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`"):
            set_font(par.add_run(part[1:-1]), name=MONO, size=size - 1, color=RGBColor(0x40, 0x40, 0x40))
        else:
            set_font(par.add_run(part), size=size, bold=bold or None, color=color)


def spacing(par, before=0, after=4, line=1.3):
    pf = par.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(before), Pt(after), line


def add_table(doc, rows):
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, body = cells[0], cells[2:]
    ncol = len(head)
    # 글자 수에 비례해 열 너비를 정함 (최소 1.4cm)
    weight = [max(len(re.sub(r"[*`]", "", r[i])) if i < len(r) else 0 for r in [head] + body) for i in range(ncol)]
    mins = [1.2 if w <= 4 else 2.2 for w in weight]  # 짧은 열(ID·건수)만 좁게, 한글 열은 2.2cm 이상
    weight = [min(max(w, 6), 45) for w in weight]
    widths = [max(m, TEXT_W * w / sum(weight)) for w, m in zip(weight, mins)]
    scale = TEXT_W / sum(widths)
    widths = [w * scale for w in widths]
    t = doc.add_table(rows=1 + len(body), cols=ncol)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for ri, row in enumerate([head] + body):
        for ci in range(ncol):
            cell = t.cell(ri, ci)
            cell.width = Cm(widths[ci])
            p = cell.paragraphs[0]
            spacing(p, 0, 0, 1.15)
            add_inline(p, row[ci] if ci < len(row) else "", size=9, bold=(ri == 0))
            if ri == 0:
                shade(cell, "EEF3FB")
                p.paragraph_format.keep_with_next = True   # 머리글 행이 쪽 끝에 혼자 남지 않게 첫 행과 붙임
    for row in t.rows:   # 한 행이 두 쪽에 걸쳐 갈라지지 않게
        cs = OxmlElement("w:cantSplit")
        cs.set(qn("w:val"), "true")
        row._tr.get_or_add_trPr().append(cs)
    # 머리글 행 반복
    trpr = t.rows[0]._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    trpr.append(h)
    spacing(doc.add_paragraph(), 0, 2)


def add_image(doc, path):
    w, h = Image.open(path).size
    width = min(16.0, TEXT_W)
    if h / w > 1.2:  # 세로로 긴 그림은 높이 기준으로 줄임
        width = min(width, 14.0 * w / h)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    spacing(p, 6, 2, 1.0)
    p.add_run().add_picture(str(path), width=Cm(width))


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(2))
    sec.top_margin, sec.bottom_margin = Cm(2), Cm(2)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = FONT, Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    lines = SRC.read_text(encoding="utf-8").split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s or s == "---":
            i += 1
            continue
        if s.startswith("```"):
            code = []
            i += 1
            while not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            t = doc.add_table(rows=1, cols=1)
            t.style = "Table Grid"
            cell = t.cell(0, 0)
            shade(cell, "F2F3F5")
            p = cell.paragraphs[0]
            spacing(p, 0, 0, 1.1)
            for k, c in enumerate(code):
                r = p.add_run(c)
                set_font(r, name=MONO, size=8.5)
                if k < len(code) - 1:
                    r.add_break()
            spacing(doc.add_paragraph(), 0, 2)
            continue
        if s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            add_table(doc, rows)
            continue
        m = re.match(r"!\[[^\]]*\]\(([^)]+)\)", s)
        if m:
            add_image(doc, REPORT / m.group(1))
            i += 1
            continue
        if s.startswith("# "):
            p = doc.add_paragraph()
            add_inline(p, s[2:], size=17, bold=True)
            spacing(p, 0, 4)
            bottom_border(p)
        elif s.startswith("## "):
            p = doc.add_paragraph()
            add_inline(p, s[3:], size=14, bold=True, color=BLUE)
            spacing(p, 16, 6)
            p.paragraph_format.keep_with_next = True
            bottom_border(p, "C9D6EE", 6)
        elif s.startswith("### "):
            p = doc.add_paragraph()
            add_inline(p, s[4:], size=11.5, bold=True)
            spacing(p, 10, 4)
            p.paragraph_format.keep_with_next = True
        elif s.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            add_inline(p, s[2:], size=9.5, color=RGBColor(0x55, 0x55, 0x55))
            spacing(p, 2, 6)
        elif re.fullmatch(r"\*[^*].*\*", s):  # 그림 설명
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_inline(p, s[1:-1], size=9, color=RGBColor(0x55, 0x55, 0x55))
            spacing(p, 0, 8)
        elif s.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            add_inline(p, s[2:])
            spacing(p, 0, 2)
        elif re.match(r"\d+\. ", s):
            p = doc.add_paragraph(style="List Number")
            add_inline(p, re.sub(r"^\d+\. ", "", s))
            spacing(p, 0, 2)
        else:
            p = doc.add_paragraph()
            add_inline(p, s)
            spacing(p, 0, 6)
        i += 1
    doc.save(OUT)
    print("저장:", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
