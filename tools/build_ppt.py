"""
기말 발표 PPT 초안 (서비스 소개·도입 제안) 만들기

  python tools/build_ppt.py
    → report/final/기말발표_영수증증빙점검.pptx
    → report/final/figs/  (화면 캡처를 잘라 쓴 그림, 서비스 주소 QR)

- 필요한 라이브러리: python-pptx, pillow  (pip install python-pptx)  ─ 배포용 requirements.txt에는 넣지 않는다.
  서비스 주소 QR을 만들려면 segno 또는 qrcode가 있어야 한다(없으면 회색 자리표시).
- 수치 출처
  · v2 / v2_mobile 수치: results/v2/metrics.json, results/v2_mobile/metrics.json 에서 읽는다.
  · v1 수치와 설명: report/과제6_보고서.md (아래 REPORT). metrics.json 값이 보고서와 다르면 멈춘다.
  · 2026-12-03 노트북 실측값: 기말 계획 문서 2절 (아래 LAPTOP_1203)
  · 웹 경로 회귀 확인: results/app_check_server.csv 가 있으면 일치 건수를 읽는다(없으면 TODO).
  · 문제 영수증(정답이 정상이 아닌 건) 수: results/v2/<세트>_results.csv
  · ROI: 맨 위 ASSUME의 가정값으로 계산한다(14주차 강의의 ROI 식). 회사 수치는 파일럿 뒤 같은 식으로.
  · 범용 AI(LLM) 비교: results/gemini/gemini-3.5-flash/run1.jsonl(사진), text_run1.jsonl(글자)을
    tools/gemini_compare.py의 집계 함수로 센다(summary.md와 같은 숫자). 발표 문장의 값과 다르면 멈춘다.
- 화면 캡처: report/final/screens/*.png 가 있으면 잘라서 넣고, 없으면 회색 자리표시 상자('TODO: 캡처 예정').
- 실제 영수증은 이미 가린 report/fig7_real_masked.png 만 쓴다. data_real/, cache/, results/*/real_* 는 읽지 않는다.
- 다시 실행하면 같은 내용의 PPT가 나온다(작성일·작성자 고정). 실행이 끝나면 슬라이드 목록과 TODO 목록을 출력한다.

나중에 바꿀 것은 맨 위 상수(SERVICE_URL, COMPANY, ASSUME, SCREENS, REFLECTION)뿐이다.
"""
import csv
import datetime as dt
import json
import os
import sys

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

# ====================================================================== 바꿔 쓸 값
SERVICE_URL = "https://ywh-8274--receipt-checker-web.us-east.modal.run"   # Modal 배포 (modal_app.py)
GITHUB = "github.com/ywh-8274/ai-receipt-checker"
PRESENTER = "2026116772 양우희"
TALK_DATE = "2026-12-17"

# ROI ─ 회사 실제 수치. 모르면 None (슬라이드에 빈칸 '____'로 나옴)
COMPANY = {"monthly_cases": None,      # 월 정산 건수
           "min_per_case": None,       # 건당 확인 시간(분)
           "saved_min": None}          # 자동 분류 건의 건당 절감 시간(분)
# ROI ─ 예시 가정값 (슬라이드에 '가정'으로 표시)
ASSUME = {"monthly_cases": 1000, "min_per_case": 3, "saved_min": 2,
          "wage": 30000,               # 시간당 인건비(원): 급여 + 4대보험 등
          "init_cost": 3_000_000,      # 초기 비용(원): 사내 서버 설치 · 정산 시스템 연동 · 규칙 보완
          "monthly_cost": 100_000}     # 월 운영비(원): 서버 · 유지보수

# 화면 캡처: 키 → (report/final/screens/ 안의 파일 이름, 자를 영역(왼, 위, 오른, 아래) 비율)
SCREENS = {
    "usage": ("02_정상_배달앱.png", (0.07, 0.13, 0.93, 0.505)),     # 입력 + 판정·근거·추출 항목
    "history": ("13_점검이력.png", (0.06, 0.0, 0.94, 0.60)),        # 점검 이력 탭 (아직 없음)
}

# 소감 (사용자가 직접 작성). 비어 있으면 TODO 상자
REFLECTION = ""

# ====================================================================== 경로
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "report", "final")
FIG_DIR = os.path.join(OUT_DIR, "figs")
SCREEN_DIR = os.path.join(OUT_DIR, "screens")
OUT = os.path.join(OUT_DIR, "기말발표_영수증증빙점검.pptx")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def rp(*parts):
    return os.path.join(ROOT, *parts)


# ====================================================================== 수치 (출처 표시)
def load_metrics(name):
    with open(rp("results", name, "metrics.json"), encoding="utf-8") as fp:
        return json.load(fp)


M2 = load_metrics("v2")
M2M = load_metrics("v2_mobile")
SETS = ["dev", "eval", "holdout", "stress"]

# report/과제6_보고서.md 0절·1-2절·3-2절·3-4절 (v1, 실제 영수증 수정 전 결과 등 metrics.json에 없는 값)
REPORT = {
    "v1_acc": {"dev": 1.00, "eval": 0.46, "holdout": 0.50, "stress": 0.33},
    "v1_false_ok": 5, "v2_false_ok": 1,
    "v1_eval_review_rate": 0.25, "v1_eval_review_f1": 0.17,
    "v1_eval_macro_f1": 0.41,
    "real_first": "0/5", "real_after": "5/5", "real_mobile": "3/5",
    "rule_errors_of_15": 12,             # v1 오답 15건 중 규칙 문제
    "orientcls_dev": "11/14",            # 내장 방향 분류를 켰을 때 기존 14건
    "real_first_auto_ratio": 0.0,        # 실제 영수증 첫 결과: 5건 모두 담당자 확인
}

# 기말 계획 문서 2절: 2026-12-03 이 노트북(i5-10210U, RAM 7.8GB)에서 가상 영수증 4장으로 잰 값
LAPTOP_1203 = {
    "server": {"one": "13~26초", "rot": "64초", "mem": "2.3GB", "load": "13.2초"},
    "mobile": {"one": "3~5초", "rot": "13초", "mem": "1.05GB", "load": "13.9초"},
}
MODEL_SIZE = {"server_det": "84MB", "korean_rec": "14MB", "mobile_det": "4.8MB"}


def weighted_sec(m):
    n = sum(m[s]["n"] for s in SETS)
    return sum(m[s]["avg_sec"] * m[s]["n"] for s in SETS) / n


def check_numbers():
    """metrics.json 값이 보고서 표와 같은지 확인한다(다르면 PPT를 만들지 않음)."""
    acc = {s: M2[s]["accuracy"] for s in SETS}
    assert acc == {"dev": 1.0, "eval": 1.0, "holdout": 1.0, "stress": 0.333}, acc
    assert {s: M2M[s]["accuracy"] for s in SETS} == acc, "mobile 정확도가 보고서와 다름"
    fo = sum(len(M2[s]["false_ok"]) for s in SETS)
    assert fo == REPORT["v2_false_ok"] and M2["stress"]["false_ok"] == ["X06"], fo
    assert round(M2["eval"]["review_rate"] * 100) == 18, M2["eval"]["review_rate"]
    assert round(weighted_sec(M2), 1) == 9.7 and round(weighted_sec(M2M), 1) == 2.7
    assert round(weighted_sec(M2) / weighted_sec(M2M), 1) == 3.6
    assert M2["real"]["n"] == 5 and M2["real"]["accuracy"] == 1.0
    assert M2M["real"]["accuracy"] == 0.6   # 3/5
    assert M2["eval"]["macro_f1"] == 1.0
    review = [k for k in M2["eval"]["per_class"] if "확인" in k][0]
    assert M2["eval"]["per_class"][review]["f1"] == 1.0


check_numbers()
SEC_SERVER = round(weighted_sec(M2), 1)
SEC_MOBILE = round(weighted_sec(M2M), 1)
SPEEDUP = round(weighted_sec(M2) / weighted_sec(M2M), 1)
AUTO_RATIO = round(1 - M2["eval"]["review_rate"], 2)     # 0.82 (평가셋 담당자 확인 18%)
N_VIRTUAL = sum(M2[s]["n"] for s in SETS)                  # 58


def problem_catch():
    """문제 영수증(정답이 '정상'이 아닌 건) 수와, v2가 그중 '정상'으로 통과시킨 수"""
    n = missed = 0
    for s in SETS:
        with open(rp("results", "v2", f"{s}_results.csv"), encoding="utf-8-sig") as fp:
            for r in csv.DictReader(fp):
                if r["expected"] != "정상":
                    n += 1
                    missed += r["verdict"] == "정상"
    return n, missed


N_PROBLEM, MISSED_V2 = problem_catch()
assert (N_PROBLEM, MISSED_V2) == (24, REPORT["v2_false_ok"]), (N_PROBLEM, MISSED_V2)
CAUGHT_V1 = N_PROBLEM - REPORT["v1_false_ok"]                # 19 (같은 24건에서 v1의 잘못된 정상 5건)
CAUGHT_V2 = N_PROBLEM - MISSED_V2                            # 23


def roi(ratio, a=ASSUME):
    """14주차 강의의 ROI 식: (총편익 - 총비용) ÷ 총비용. 회수 기간 = 초기 비용 ÷ (월 편익 - 월 운영비)"""
    save_h = a["monthly_cases"] * ratio * a["saved_min"] / 60
    benefit_m = save_h * a["wage"]
    year_cost = a["init_cost"] + a["monthly_cost"] * 12
    net_m = benefit_m - a["monthly_cost"]
    return {"save_h": save_h, "benefit_m": benefit_m, "year_benefit": benefit_m * 12, "year_cost": year_cost,
            "roi": (benefit_m * 12 - year_cost) / year_cost,
            "payback": a["init_cost"] / net_m if net_m > 0 else None}


ROI_EXP = roi(AUTO_RATIO)
ROI_CON = roi(REPORT["real_first_auto_ratio"])
# 첫해 총편익 = 첫해 총비용 이 되는 자동 분류 비율 (손익분기점)
BREAK_EVEN = ROI_EXP["year_cost"] / (12 * ASSUME["monthly_cases"] * ASSUME["saved_min"] / 60 * ASSUME["wage"])


def man(v):
    """원 → '82만원'"""
    return f"{v / 10000:,.0f}만원" if v else "0원"


def pct(v):
    return f"{v:.0%}".replace("-", "−")


def app_regression():
    """웹 화면 경로(app.py) 회귀 확인 결과: (판정 일치, 근거 일치, 전체) 또는 None"""
    path = rp("results", "app_check_server.csv")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    return (sum(r["same_verdict"] == "O" for r in rows), sum(r["same_reason"] == "O" for r in rows), len(rows))


APP_REG = app_regression()

# ====================================================================== LLM 비교 실험 (results/gemini, tools/gemini_compare.py)
sys.path.insert(0, rp("tools"))
import gemini_compare as gc   # noqa: E402  ─ 같은 집계 함수를 써서 summary.md와 숫자가 같게

LLM_MODEL, LLM_NAME = "gemini-3.5-flash", "Gemini 3.5 Flash"


def llm_numbers():
    """실험 A(사진 → Gemini)와 실험 B(OCR 글자 → Gemini, 경고만) 수치. 파일에 없는 건이 있으면 멈춘다."""
    cs = gc.cases()
    d = gc.folder(LLM_MODEL)
    img = gc.load_run(os.path.join(d, "run1.jsonl"))
    txt = gc.load_run(os.path.join(d, "text_run1.jsonl"))
    assert all(img.get(c["sample_id"], {}).get("verdict") for c in cs), "실험 A 결과가 58건이 아님"
    assert all(txt.get(c["sample_id"], {}).get("verdict") for c in cs), "실험 B 결과가 58건이 아님"
    ours = gc.metrics(cs, lambda c: c["ours"], lambda c: c["ours_total"])
    gem = gc.metrics(cs, lambda c: img[c["sample_id"]]["verdict"], lambda c: img[c["sample_id"]]["total"])
    rule = gc.ocr_lines()
    wrong = [c for c in cs if rule[c["sample_id"]]["verdict"] != c["expected"]]
    right = [c for c in cs if rule[c["sample_id"]]["verdict"] == c["expected"]]
    secs = [r["sec"] for r in img.values() if r.get("sec")]
    return {"ours": ours, "gem": gem, "img": img, "cases": {c["sample_id"]: c for c in cs},
            "caught": [c["sample_id"] for c in wrong if gc.flagged(rule[c["sample_id"]], txt[c["sample_id"]])],
            "wrong": len(wrong), "right": len(right),
            "noise": sum(gc.flagged(rule[c["sample_id"]], txt[c["sample_id"]]) for c in right),
            "text_correct": sum(txt[c["sample_id"]]["verdict"] == c["expected"] for c in cs),
            "sec": sum(secs) / len(secs)}


LLM = llm_numbers()
LO, LG = LLM["ours"], LLM["gem"]
# 발표 문장에 박아 둔 값과 같은지 확인 (결과 파일이 바뀌면 PPT를 만들지 않음)
assert (LO["correct"], LO["false_ok"], LO["caught"], LO["total_ok"]) == (54, ["X06"], 23, 50), LO
assert (LG["correct"], LG["false_ok"], LG["caught"], LG["total_ok"]) == (53, ["E24", "E27"], 22, 55), LG
assert (LLM["caught"], LLM["wrong"], LLM["noise"], LLM["right"], LLM["text_correct"]) == (["X02", "X03", "X06"], 4, 0, 54, 56)

# ====================================================================== 디자인
FONT = "맑은 고딕"
MONO = "Consolas"
INK = "22303A"
MUTED = "5F6B76"
INDIGO = "4F46E5"        # 웹 화면(Gradio) 버튼 색과 맞춤
INDIGO_L = "A5B4FC"      # 어두운 배경 위 강조
INDIGO_T = "ECEBFD"
CARD = "F3F5F7"
LINE = "D5DAE0"
WHITE = "FFFFFF"
OK, OK_T = "1A7F37", "E8F5EC"           # 판정 색은 app.py와 같다
MORE, MORE_T = "B35900", "FFF3E0"
REVIEW, REVIEW_T = "C62828", "FDECEA"
GRAY_V1 = "9AA3AD"
TODO_FILL, TODO_LINE, TODO_TEXT = "E4E7EB", "9AA3AD", "5F6B76"

SLIDE_W, SLIDE_H = 13.333, 7.5
ALIGN = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}
ANCHOR = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}
TODOS = []   # (슬라이드 번호, 내용)


def In(v):
    return Emu(int(round(v * 914400)))


def rgb(h):
    return RGBColor.from_string(h)


def R(text, **opts):
    return (text, opts)


def P(*runs, **popts):
    return {"runs": list(runs), **popts}


PARA_KEYS = ("bullet", "align", "space_after", "space_before", "ls", "level")


def norm_para(para):
    if isinstance(para, str):
        return {"runs": [(para, {})]}
    if isinstance(para, tuple):
        text, opts = para
        popts = {k: opts[k] for k in PARA_KEYS if k in opts}
        ropts = {k: v for k, v in opts.items() if k not in PARA_KEYS}
        return {"runs": [(text, ropts)], **popts}
    return {**para, "runs": [r if isinstance(r, tuple) else (r, {}) for r in para["runs"]]}


def style_run(r, size, color, bold, italic, font):
    f = r.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.color.rgb = rgb(color)
    f.name = font
    rPr = r._r.get_or_add_rPr()
    rPr.set("lang", "ko-KR")      # 한국어로 표시해야 PowerPoint가 한글을 단어 단위로 줄 바꿈
    rPr.set("altLang", "en-US")
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = etree.SubElement(rPr, qn("a:ea"))
    ea.set("typeface", FONT)     # 한글은 항상 맑은 고딕


def set_bullet(p, color, indent=0.24):
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(int(In(indent))))
    pPr.set("indent", str(-int(In(indent))))
    clr = etree.SubElement(pPr, qn("a:buClr"))
    etree.SubElement(clr, qn("a:srgbClr")).set("val", color)
    etree.SubElement(pPr, qn("a:buFont")).set("typeface", "Arial")
    etree.SubElement(pPr, qn("a:buChar")).set("char", "•")


def fill_tf(tf, paras, size=14, color=INK, bold=False, italic=False, align="l", anchor="t", margin=0.04,
            font=FONT, ls=None, space_after=0, bullet_color=None):
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    if margin is not None:
        m = margin if isinstance(margin, tuple) else (margin,) * 4
        tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = [In(v) for v in m]
    if anchor is not None:
        tf.vertical_anchor = ANCHOR[anchor]
    if not isinstance(paras, list):
        paras = [paras]
    for i, para in enumerate(paras):
        spec = norm_para(para)
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ALIGN[spec.get("align", align)]
        p._p.get_or_add_pPr().set("eaLnBrk", "0")     # 한글을 단어(띄어쓰기) 단위로 줄 바꿈
        if spec.get("ls", ls):
            p.line_spacing = spec.get("ls", ls)
        sa = spec.get("space_after", space_after)
        if sa:
            p.space_after = Pt(sa)
        if spec.get("space_before"):
            p.space_before = Pt(spec["space_before"])
        if spec.get("bullet"):
            set_bullet(p, bullet_color or color)
        for text, o in spec["runs"]:
            pieces = text.split("\n")
            for k, piece in enumerate(pieces):
                if k:
                    p.add_line_break()
                if piece == "":
                    continue
                r = p.add_run()
                r.text = piece
                style_run(r, o.get("size", size), o.get("color", color), o.get("bold", bold),
                          o.get("italic", italic), o.get("font", font))
    return tf


def text(slide, x, y, w, h, paras, name=None, **kw):
    tb = slide.shapes.add_textbox(In(x), In(y), In(w), In(h))
    fill_tf(tb.text_frame, paras, **kw)
    if name:
        tb.name = name
    return tb


def box(slide, x, y, w, h, fill=CARD, line=None, radius=0.1, shape=None, dash=False, line_w=1.0, name=None,
        paras=None, **kw):
    kind = shape or (MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE)
    s = slide.shapes.add_shape(kind, In(x), In(y), In(w), In(h))
    if kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = min(0.5, radius / min(w, h))
    if fill:
        s.fill.solid()
        s.fill.fore_color.rgb = rgb(fill)
    else:
        s.fill.background()
    if line:
        s.line.color.rgb = rgb(line)
        s.line.width = Pt(line_w)
        if dash:
            s.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    else:
        s.line.fill.background()
    s.shadow.inherit = False
    if name:
        s.name = name
    kw.setdefault("margin", 0.1)
    fill_tf(s.text_frame, paras if paras is not None else "", **kw)
    return s


def circle(slide, x, y, d, label, fill=INDIGO, color=WHITE, size=14, name=None):
    return box(slide, x, y, d, d, fill=fill, radius=None, shape=MSO_SHAPE.OVAL, name=name,
               paras=label, size=size, color=color, bold=True, align="c", anchor="m", margin=0)


def arrow(slide, x1, y1, x2, y2, color=MUTED, w=1.75, both=False):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, In(x1), In(y1), In(x2), In(y2))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(w)
    ln = c.line._get_or_add_ln()
    if both:
        etree.SubElement(ln, qn("a:headEnd")).set("type", "triangle")
    etree.SubElement(ln, qn("a:tailEnd")).set("type", "triangle")
    return c


def picture(slide, path, x, y, w, h, border=LINE, valign="t", name=None):
    with Image.open(path) as im:
        iw, ih = im.size
    sc = min(w / iw, h / ih)
    pw, ph = iw * sc, ih * sc
    px = x + (w - pw) / 2
    py = y if valign == "t" else y + (h - ph) / 2
    pic = slide.shapes.add_picture(path, In(px), In(py), In(pw), In(ph))
    if border:
        pic.line.color.rgb = rgb(border)
        pic.line.width = Pt(0.75)
    if name:
        pic.name = name
    return pic, (px, py, pw, ph)


def todo_box(slide, x, y, w, h, title, detail, size=16):
    TODOS.append((len(prs.slides), f"{title} ─ {detail}"))
    return box(slide, x, y, w, h, fill=TODO_FILL, line=TODO_LINE, dash=True, radius=0.08, name="TODO 자리표시",
               paras=[P(R("TODO: " + title, bold=True, size=size)), P(R(detail, size=12), space_before=6)],
               color=TODO_TEXT, align="c", anchor="m")


def todo(desc):
    TODOS.append((len(prs.slides), desc))


def table(slide, x, y, col_w, rows, row_h=0.36, size=12, header_fill=INK, zebra=CARD, align=None,
          first_bold=True, name=None):
    nr, nc = len(rows), len(col_w)
    gs = slide.shapes.add_table(nr, nc, In(x), In(y), In(sum(col_w)), In(row_h * nr))
    if name:
        gs.name = name
    tbl = gs.table
    for j, w in enumerate(col_w):
        tbl.columns[j].width = In(w)
    for i in range(nr):
        tbl.rows[i].height = In(row_h)
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.margin_left = cell.margin_right = In(0.08)
            cell.margin_top = cell.margin_bottom = In(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            if i == 0:
                fill, color, bold = header_fill, WHITE, True
            else:
                fill, color, bold = (zebra if i % 2 == 0 else WHITE), INK, (first_bold and j == 0)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(fill)
            a = (align[j] if align else "l") if i else "l"
            fill_tf(cell.text_frame, val, size=size, color=color, bold=bold, align=a, margin=None, anchor=None)
    return gs


# ====================================================================== 프레젠테이션 준비
prs = Presentation()
prs.slide_width, prs.slide_height = In(SLIDE_W), In(SLIDE_H)
LAYOUT_TITLE_ONLY = prs.slide_layouts[5]


def patch_theme_fonts():
    """테마 글꼴(제목·본문, 라틴·동아시아)을 맑은 고딕으로: PowerPoint에서 새로 넣는 글자도 같은 글꼴이 되게."""
    part = prs.slide_master.part.part_related_by(RT.THEME)
    root = etree.fromstring(part.blob)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    for tag in ("majorFont", "minorFont"):
        f = root.find(f".//a:fontScheme/a:{tag}", ns)
        f.find("a:latin", ns).set("typeface", FONT)
        f.find("a:ea", ns).set("typeface", FONT)
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


patch_theme_fonts()
cp = prs.core_properties
cp.title = "영수증 증빙 점검 서비스 ─ 서비스 소개 및 도입 제안"
cp.author = cp.last_modified_by = "양우희"
cp.subject = "기말 프로젝트 발표"
cp.created = cp.modified = dt.datetime(2026, 12, 3, 9, 0, 0)
cp.revision = 1


def set_title(slide, x, y, w, h, title, size=26, color=INK, align="l", anchor="t"):
    t = slide.shapes.title
    t.left, t.top, t.width, t.height = In(x), In(y), In(w), In(h)
    fill_tf(t.text_frame, title, size=size, color=color, bold=True, align=align, anchor=anchor, margin=0)
    return t


def content_slide(sec, sec_name, title, notes):
    s = prs.slides.add_slide(LAYOUT_TITLE_ONLY)
    circle(s, 0.6, 0.42, 0.66, sec, size=16, name="장 번호")
    text(s, 1.45, 0.34, 8.0, 0.32, f"{sec}  {sec_name}", size=12, bold=True, color=INDIGO, margin=0, name="장 이름")
    set_title(s, 1.45, 0.64, 11.28, 0.62, title)
    s.notes_slide.notes_text_frame.text = notes
    return s


def dark_slide(notes):
    s = prs.slides.add_slide(LAYOUT_TITLE_ONLY)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(INK)
    s.notes_slide.notes_text_frame.text = notes
    return s


def label(slide, x, y, w, txt, color=INDIGO, size=14):
    return text(slide, x, y, w, 0.34, txt, size=size, bold=True, color=color, margin=0)


def screen_crop(key):
    """screens/의 캡처를 잘라 figs/에 저장하고 경로를 돌려준다. 캡처가 없으면 None."""
    fname, (l, t, r, b) = SCREENS[key]
    src = os.path.join(SCREEN_DIR, fname)
    if not os.path.exists(src):
        return None, fname
    os.makedirs(FIG_DIR, exist_ok=True)
    dst = os.path.join(FIG_DIR, f"screen_{key}.png")
    with Image.open(src) as im:
        W, H = im.size
        im.crop((int(W * l), int(H * t), int(W * r), int(H * b))).convert("RGB").save(dst, optimize=True)
    return dst, fname


def service_qr():
    """서비스 주소 QR (주소가 정해졌고 QR 라이브러리가 있을 때만)."""
    if not SERVICE_URL.startswith("http"):
        return None
    os.makedirs(FIG_DIR, exist_ok=True)
    dst = os.path.join(FIG_DIR, "qr_service.png")
    try:
        import segno
        segno.make(SERVICE_URL, error="m").save(dst, scale=12, border=2)
        return dst
    except ImportError:
        pass
    try:
        import qrcode
        qrcode.make(SERVICE_URL).save(dst)
        return dst
    except ImportError:
        return None


URL_READY = SERVICE_URL.startswith("http")
URL_TEXT = SERVICE_URL if URL_READY else "TODO (배포 후 입력)"


def fmt_n(v, unit, blank="____"):
    return f"{v:,}{unit}" if v is not None else f"{blank}{unit}"


# ====================================================================== 1. 표지
s = dark_slide(
    "안녕하세요. 2026116772 양우희입니다. 제가 소개할 서비스는 법인카드 영수증 증빙 점검 서비스입니다. "
    "직원이 낸 영수증 사진과 카드 승인금액을 넣으면, AI가 영수증 글자를 읽고 규칙이 승인번호와 금액을 확인해서 "
    "정상, 추가 증빙 필요, 담당자 확인 세 가지로 1차 분류합니다.\n"
    "발표는 고객 니즈, 서비스 소개와 장점, 개발한 서비스, AI 모델과 구현 구조, 서비스 평가, 개선 방향과 사내 적용 순서로 진행하겠습니다.")
text(s, 0.8, 1.35, 8.2, 0.4, "기말 프로젝트 · 서비스 소개 및 도입 제안", size=16, bold=True, color=INDIGO_L, margin=0)
set_title(s, 0.8, 1.85, 8.4, 1.0, "영수증 증빙 점검 서비스", size=44, color=WHITE)
text(s, 0.8, 3.0, 8.2, 1.0,
     [P(R("법인카드 영수증 사진과 카드 승인금액을 넣으면")),
      P(R("정상 · 추가 증빙 필요 · 담당자 확인"), R("으로 1차 분류합니다"))],
     size=20, color="D5DAE0", margin=0, ls=1.15)
px = 0.8
for name, fill, w in [("정상", OK, 1.25), ("추가 증빙 필요", MORE, 2.15), ("담당자 확인", REVIEW, 1.85)]:
    box(s, px, 4.35, w, 0.52, fill=fill, radius=0.26, paras=name, size=15, bold=True, color=WHITE,
        align="c", anchor="m", margin=0, name=f"판정 {name}")
    px += w + 0.2
text(s, 0.8, 5.15, 8.2, 0.45, "읽기는 AI(PaddleOCR), 판단은 규칙", size=18, italic=True, color=INDIGO_L, margin=0)
text(s, 0.8, 6.35, 8.6, 0.4,
     f"{PRESENTER}   ·   {TALK_DATE} 발표   ·   서비스 주소: {URL_TEXT}", size=13, color="AEB6BF", margin=0)
if not URL_READY:
    todo("서비스 주소(SERVICE_URL) ─ 표지·03장·마무리에 표시")
pic, _ = picture(s, rp("data", "S01_delivery_app.png"), 9.75, 0.55, 2.95, 6.4, border="3A4752",
                 name="가상 영수증 예시")
text(s, 9.75, 7.0, 2.95, 0.3, "직접 만든 가상 영수증", size=10, color="AEB6BF", align="c", margin=0)

# ====================================================================== 2. 01 고객 니즈 ─ 고객과 기존 업무
s = content_slide("01", "고객 니즈", "경비 정산 담당자는 영수증을 한 장씩 눈으로 대조합니다",
    "먼저 고객입니다. 1차 고객은 법인카드 경비 정산을 검토하는 재무·회계 담당자이고, 2차 고객은 영수증을 내는 직원과 "
    "승인하는 부서장입니다. 회사 안에서 쓰는 업무용 서비스입니다.\n"
    "지금은 직원이 영수증 사진을 올리면 담당자가 승인번호, 총액, 승인금액을 눈으로 대조하고, 결제 증빙인 매출전표가 맞는지 "
    "서류 종류도 확인합니다. 문제가 있으면 반려하고 다시 받습니다.\n"
    "여기에는 세 가지 문제가 있습니다. 단순 반복이라 시간이 들고, 정상처럼 보이는 서류를 놓칠 수 있고, 담당자마다 애매한 "
    "영수증을 처리하는 기준이 다를 수 있습니다. 회사의 실제 정산 건수와 건당 확인 시간은 ROI 장에서 다시 다루겠습니다.")
label(s, 0.6, 1.6, 4.0, "목표 고객")
for i, (tag, who, what) in enumerate([
        ("1차 고객", "재무·회계 담당자", "법인카드 경비 정산을 검토하고 승인·반려를 결정"),
        ("2차 고객", "제출 직원 · 승인 부서장", "반려 → 재제출 왕복을 줄이고, 빨리 처리되기를 원함")]):
    y = 2.05 + i * 2.05
    box(s, 0.6, y, 4.0, 1.8, fill=CARD, radius=0.12, name=f"고객 카드 {i + 1}")
    box(s, 0.85, y + 0.25, 1.1, 0.36, fill=INDIGO if i == 0 else MUTED, radius=0.18, paras=tag, size=12,
        bold=True, color=WHITE, align="c", anchor="m", margin=0)
    text(s, 0.85, y + 0.72, 3.55, 0.42, who, size=19, bold=True, margin=0)
    text(s, 0.85, y + 1.15, 3.55, 0.55, what, size=14, color=MUTED, margin=0)
text(s, 0.6, 6.2, 4.0, 0.35, "사내 업무용 서비스 (회사 안 경비 정산 절차)", size=12, color=MUTED, margin=0)

label(s, 5.0, 1.6, 7.7, "기존 업무 방식")
steps = [("직원", "영수증 사진\n제출"), ("담당자", "승인번호·총액·\n승인금액 대조"),
         ("담당자", "서류 종류 확인\n(매출전표인가)"), ("문제 있으면", "반려 →\n다시 제출")]
bw, gap = 1.7, 0.31
for i, (who, what) in enumerate(steps):
    x = 5.0 + i * (bw + gap)
    box(s, x, 2.05, bw, 1.2, fill=WHITE, line=LINE, radius=0.1, name=f"기존 업무 {i + 1}",
        paras=[P(R(who, size=12, bold=True, color=INDIGO)), P(R(what, size=13), space_before=2)],
        align="c", anchor="m", margin=0.06)
    if i < len(steps) - 1:
        arrow(s, x + bw + 0.04, 2.65, x + bw + gap - 0.04, 2.65)

label(s, 5.0, 3.6, 7.7, "문제점 (Pain Point)")
pains = [("시간이 든다", "승인번호·총액·승인금액을 한 장씩 대조하는 단순 반복 작업"),
         ("놓치기 쉽다", "주문확인서·승인취소 전표처럼 정상처럼 보이는 서류 (다음 장)"),
         ("기준이 다르다", "애매한 영수증을 처리하는 기준이 담당자마다 다를 수 있음")]
cw = (7.73 - 2 * 0.3) / 3
for i, (head, body) in enumerate(pains):
    x = 5.0 + i * (cw + 0.3)
    box(s, x, 4.05, cw, 2.1, fill=REVIEW_T if i == 1 else CARD, radius=0.12, name=f"문제점 {i + 1}")
    text(s, x + 0.2, 4.25, cw - 0.4, 0.4, head, size=17, bold=True, color=REVIEW if i == 1 else INK, margin=0)
    text(s, x + 0.2, 4.75, cw - 0.4, 1.3, body, size=14, color=MUTED, margin=0, ls=1.1)
text(s, 5.0, 6.3, 7.73, 0.35, "회사 수치(월 정산 건수·담당자 수·건당 확인 시간·반려율)는 02장 ROI에서 입력",
     size=12, color=MUTED, margin=0)

# ====================================================================== 3. 01 고객 니즈 ─ 놓치기 쉬운 서류
s = content_slide("01", "고객 니즈", "정상처럼 보이는 서류가 가장 위험합니다",
    "놓치기 쉬운 서류의 예입니다. 왼쪽은 키오스크 주문확인서입니다. '주문승인번호'와 합계가 있어서 금액과 승인번호만 보면 통과합니다. "
    "오른쪽은 카드 승인취소 전표인데, 승인번호와 공급가액, 부가세가 모두 있습니다.\n"
    "실제로 과제5에서 만든 첫 버전(v1)은 두 서류를 모두 '정상'으로 통과시켰습니다. 이렇게 정상이 아닌데 정상으로 판정하는 오류를 "
    "'잘못된 정상'이라고 부르고, 증빙 없이 비용이 처리되는 가장 위험한 오류라서 따로 셉니다.\n"
    "개선한 v2는 서류 종류부터 확인해서 두 서류를 모두 '추가 증빙 필요'로 판정합니다. 두 이미지는 직접 만든 가상 영수증입니다.")
docs = [(rp("data_eval", "E20_kiosk_order.png"), "E20 키오스크 주문확인서", "'주문승인번호 A1029'와 합계 18,000원이 있음"),
        (rp("data_eval", "E21_slip_cancel.png"), "E21 신용카드 승인취소 전표", "승인번호·공급가액·부가세가 모두 있음")]
for i, (path, head, body) in enumerate(docs):
    x = 0.6 + i * 4.2
    box(s, x, 1.6, 3.9, 3.75, fill=CARD, radius=0.08, name=f"서류 틀 {i + 1}")
    picture(s, path, x + 0.2, 1.75, 3.5, 3.45, valign="m", name=head)
    text(s, x, 5.5, 3.9, 0.38, head, size=16, bold=True, margin=0)
    text(s, x, 5.88, 3.9, 0.35, body, size=13, color=MUTED, margin=0)
    box(s, x, 6.3, 3.9, 0.45, fill=REVIEW_T, radius=0.08, paras=[P(R("v1(과제5) 판정: "), R("정상", bold=True),
        R(" → 잘못된 정상"))], size=13, color=REVIEW, align="c", anchor="m", margin=0.04)
rx = 9.15
box(s, rx, 1.6, 3.58, 1.25, fill=CARD, radius=0.12, paras=[
    P(R("금액과 승인번호만 보면", size=14, color=MUTED)), P(R("둘 다 통과", size=22, bold=True))],
    anchor="m", margin=0.22)
arrow(s, rx + 1.79, 2.95, rx + 1.79, 3.4, color=INDIGO, w=2.25)
box(s, rx, 3.5, 3.58, 1.25, fill=INDIGO, radius=0.12, paras=[
    P(R("그래서 v2는", size=14, color="D9DBFB")), P(R("서류 종류부터 확인", size=22, bold=True, color=WHITE))],
    anchor="m", margin=0.22)
text(s, rx, 4.95, 3.58, 1.8, [
    P(R("잘못된 정상", bold=True, color=REVIEW), R(" = 정상이 아닌데 정상으로 판정. 증빙 없이 비용이 처리되므로 가장 위험한 오류로 따로 셉니다.")),
    P(R("v2 판정: 두 서류 모두 "), R("추가 증빙 필요", bold=True, color=MORE), space_before=8)],
    size=14, margin=0, ls=1.1)

# ====================================================================== 4. 02 서비스 소개
s = content_slide("02", "서비스 소개 및 장점", "사진과 승인금액을 넣으면 판정과 근거가 나옵니다",
    "서비스를 한 줄로 말하면, 영수증 사진과 승인금액을 넣으면 판정과 근거가 나오는 서비스입니다.\n"
    "AI 모델인 PaddleOCR이 글자와 위치, 신뢰도를 읽고, 규칙 엔진이 승인번호, 검산, 승인금액, 서류 종류, 판독 품질을 확인합니다.\n"
    "판정은 세 가지입니다. 정상은 바로 승인하면 되고, 추가 증빙 필요는 제출자에게 매출전표 등을 요청하고, "
    "담당자 확인은 사람이 원본을 직접 봐야 하는 경우입니다.\n"
    "아래처럼 판정마다 검산식 같은 근거를 함께 보여 주기 때문에, 담당자가 왜 이런 판정이 나왔는지 바로 확인할 수 있습니다.")
flow = [(0.6, 3.3, WHITE, INK, "입력", "영수증 사진(PNG·JPG)\n+ 카드 승인금액(원)", LINE),
        (4.35, 3.55, INDIGO, WHITE, "AI가 읽기 · PaddleOCR", "글자 · 위치 · 신뢰도", None),
        (8.35, 4.38, INK, WHITE, "규칙이 판단", "승인번호 · 검산 · 승인금액\n서류 종류 · 판독 품질", None)]
for i, (x, w, fill, color, head, body, line) in enumerate(flow):
    box(s, x, 1.6, w, 1.3, fill=fill, line=line, radius=0.12, name=f"흐름 {i + 1}",
        paras=[P(R(head, bold=True, size=15)), P(R(body, size=14), space_before=3)], color=color,
        align="c", anchor="m")
    if i < 2:
        arrow(s, x + w + 0.06, 2.25, flow[i + 1][0] - 0.06, 2.25, color=INK)
verdicts = [("정상", OK, OK_T, "승인번호 있음 · 검산 일치 ·\n총액 = 승인금액", "승인 처리"),
            ("추가 증빙 필요", MORE, MORE_T, "승인번호 없음 · 주문확인서·견적서 ·\n취소 전표 · 금액 차이", "제출자에게 카드 매출전표 등 요청"),
            ("담당자 확인", REVIEW, REVIEW_T, "흐림·잘림 · 외화 · 총액 신뢰도 낮음 ·\n검산 불일치", "담당자가 원본을 직접 확인")]
vw = (12.13 - 2 * 0.3) / 3
for i, (name, fg, bg, cond, act) in enumerate(verdicts):
    x = 0.6 + i * (vw + 0.3)
    box(s, x, 3.2, vw, 2.55, fill=bg, radius=0.12, name=f"판정 카드 {name}")
    box(s, x + 0.25, 3.42, 2.3 if i == 1 else 1.9, 0.5, fill=fg, radius=0.25, paras=name, size=16, bold=True,
        color=WHITE, align="c", anchor="m", margin=0)
    text(s, x + 0.25, 4.08, vw - 0.5, 0.85, cond, size=14, margin=0, ls=1.1)
    text(s, x + 0.25, 4.95, vw - 0.5, 0.7, [P(R("담당자 할 일", size=12, color=MUTED)), P(R(act, bold=True, color=fg))],
         size=14, margin=0)
box(s, 0.6, 6.0, 12.13, 0.72, fill=CARD, radius=0.1, name="근거 예시", paras=[
    P(R("근거 예시 (배달앱 영수증)   ", bold=True, color=MUTED, size=13),
      R("승인번호 확인 · 검산 통과: 36,000 + 2,500 - 1,000 - 2,000 = 35,500 · 승인금액 35,500 = 증빙금액 35,500", size=14))],
    anchor="m", margin=(0.25, 0.04, 0.2, 0.04))

# ====================================================================== 5. 02 장점
s = content_slide("02", "서비스 소개 및 장점", "육안 대조보다 일관되고, 범용 AI보다 안전합니다",
    "장점을 두 가지 기준으로 비교했습니다.\n"
    "사람이 눈으로 대조하는 지금 방식과 비교하면, 1차 분류를 자동으로 하고, 근거를 남기고, 같은 기준을 적용합니다.\n"
    "요즘은 챗봇에 영수증 사진을 올려 물어볼 수도 있습니다. 이 서비스는 영수증 이미지를 외부 AI 서비스로 보내지 않고 OCR을 직접 실행합니다. "
    "회사 규정을 코드로 고정했기 때문에 같은 입력에는 항상 같은 결과가 나오고, 애매하면 정상으로 통과시키지 않고 담당자 확인으로 넘깁니다. "
    "건당 사용료도 없습니다.\n"
    f"범용 AI와는 같은 가상 {N_VIRTUAL}건으로 직접 비교해 봤습니다. {LLM_NAME}에 사진을 그대로 물었더니 정확도는 "
    f"{LG['correct']}/{N_VIRTUAL}로 우리 서비스 {LO['correct']}/{N_VIRTUAL}와 비슷했지만, 글자가 거의 안 보이는 영수증 2장을 '정상'으로 통과시켰습니다. "
    "자세한 결과는 서비스 평가에서 말씀드리겠습니다.")
cols = [("기존 육안 대조 대비", INK, [
            ("1차 분류 자동화", "분명한 건은 바로 처리하고 '담당자 확인' 건에 집중"),
            ("근거를 남김", "판정마다 검산식·판독값·신뢰도를 보여 주고 이력에 저장"),
            ("같은 기준", "판정 순서를 코드로 고정 → 사람마다, 날마다 같음"),
            ("이력으로 관리", "판정별 건수 · 확인 대기 · 중복 제출을 한 화면에서 확인")]),
        ("범용 AI(챗봇에 사진 올리기) 대비", INDIGO, [
            ("영수증을 외부 AI로 보내지 않음", "OCR을 서비스 안에서 직접 실행, 외부 AI API 키 없음"),
            ("같은 입력 → 같은 결과", "회사 규정(승인번호 필수·검산·서류 종류)을 코드로 고정"),
            ("애매하면 사람에게", "판독 품질이 낮거나 검산이 안 맞으면 '담당자 확인'"),
            ("건당 사용료 없음", "오픈소스 모델(Apache-2.0)을 CPU에서 실행")])]
for c, (head, color, items) in enumerate(cols):
    x = 0.6 + c * 6.23
    box(s, x, 1.6, 5.9, 0.62, fill=color, radius=0.1, paras=head, size=17, bold=True, color=WHITE, anchor="m",
        margin=(0.25, 0, 0.1, 0), name=f"비교 머리 {c + 1}")
    for i, (h, b) in enumerate(items):
        y = 2.42 + i * 1.03
        circle(s, x + 0.1, y + 0.05, 0.46, str(i + 1), fill=color, size=14)
        text(s, x + 0.75, y, 5.1, 0.38, h, size=16, bold=True, margin=0)
        text(s, x + 0.75, y + 0.4, 5.1, 0.55, b, size=14, color=MUTED, margin=0)
text(s, 0.6, 6.62, 12.13, 0.35,
     f"※ 가상 {N_VIRTUAL}건 비교 실험({LLM_NAME}, 사진): 정확도 {LG['correct']}/{N_VIRTUAL} vs 우리 {LO['correct']}/{N_VIRTUAL}, "
     f"잘못된 정상 {len(LG['false_ok'])}건 vs {len(LO['false_ok'])}건 ─ 못 읽는 영수증도 '정상' (05 서비스 평가)",
     size=12, color=MUTED, margin=0)

# ====================================================================== 6. 02 기대효과·ROI
co, asm = COMPANY, ASSUME
co_ready = all(co[k] is not None for k in co)
co_save = f"{co['monthly_cases'] * co['saved_min'] / 60:,.0f}시간 × 비율" if co_ready else "____시간"
PAYBACK = ROI_EXP["payback"]
s = content_slide("02", "서비스 소개 및 장점", f"기대효과·ROI: 자동 분류 {BREAK_EVEN:.0%} 이상이면 첫해에 이익입니다",
    "기대효과와 ROI입니다. 먼저 시간입니다. 월 절감 시간은 월 정산 건수 곱하기 자동 분류 비율 곱하기 건당 절감 시간입니다. "
    f"표의 {asm['monthly_cases']:,}건, {asm['min_per_case']}분, {asm['saved_min']}분은 예시로 둔 가정값입니다. "
    f"가상 평가셋에서는 담당자 확인 비율이 18%여서 {AUTO_RATIO:.0%}를 자동으로 분류했고, 이 경우 한 달에 약 {ROI_EXP['save_h']:.0f}시간을 줄입니다.\n"
    "이 시간을 돈으로 바꿔 수업에서 배운 ROI 식으로 계산했습니다. ROI는 총편익에서 총비용을 뺀 값을 총비용으로 나눈 것입니다. "
    f"인건비를 시간당 {man(asm['wage'])}으로 잡으면 월 편익은 {man(ROI_EXP['benefit_m'])}입니다. "
    f"비용은 사내 서버 설치와 정산 시스템 연동 같은 초기 비용 {man(asm['init_cost'])}, 서버와 유지보수에 월 {man(asm['monthly_cost'])}으로 가정했습니다. "
    f"그러면 첫해 ROI는 {pct(ROI_EXP['roi'])}이고, 약 {PAYBACK:.1f}개월이면 초기 비용을 회수합니다. 건당 API 요금이 없어서 비용은 고정비뿐입니다.\n"
    "하지만 실제 영수증 2장으로 처음 확인했을 때는 5건이 모두 담당자 확인으로 넘어갔습니다. 이 보수 시나리오에서는 절감이 없어서 "
    f"첫해 ROI가 {pct(ROI_CON['roi'])}입니다. 그래서 손익분기점을 계산해 두었습니다. 자동 분류 비율이 {BREAK_EVEN:.0%}를 넘으면 첫해에 이익이므로, "
    "파일럿 한 달 동안 이 비율을 재서 확대 여부를 정하겠습니다.\n"
    f"품질 면에서는 잘못된 정상이 가상 {N_VIRTUAL}건 기준 {REPORT['v1_false_ok']}건에서 {REPORT['v2_false_ok']}건으로 줄었습니다.\n"
    "[TODO: 회사 수치가 있으면 '우리 회사' 열을 채우고 설명]")
if not co_ready:
    todo("ROI 회사 수치(COMPANY: 월 정산 건수, 건당 확인 시간, 건당 절감 시간) ─ 인건비·비용은 ASSUME")
box(s, 0.6, 1.55, 12.13, 0.8, fill=INDIGO_T, radius=0.1, name="ROI 계산식", paras=[
    P(R("월 절감 시간  =  월 정산 건수  ×  자동 분류 비율  ×  건당 절감 시간", bold=True, size=15, color=INDIGO)),
    P(R("ROI  =  (총편익 − 총비용) ÷ 총비용 × 100%          회수 기간  =  초기 비용 ÷ (월 편익 − 월 운영비)",
        bold=True, size=15, color=INDIGO), space_before=3)],
    align="c", anchor="m")
B_OK, B_RV = {"bold": True, "color": OK}, {"bold": True, "color": REVIEW}
per_case = f"{asm['monthly_cases']:,}건 · {asm['min_per_case']}분"
costs = f"{man(asm['init_cost'])} · {man(asm['monthly_cost'])}"
rows = [["항목", "우리 회사 (입력)", "기대 시나리오 (가정)", "보수 시나리오 (가정)"],
        ["월 정산 건수 · 건당 확인 시간", f"{fmt_n(co['monthly_cases'], '건')} · {fmt_n(co['min_per_case'], '분')}",
         per_case, per_case],
        ["자동 분류 비율", "파일럿에서 측정", f"{AUTO_RATIO:.0%} ¹", f"{REPORT['real_first_auto_ratio']:.0%} ²"],
        ["자동 분류 건의 건당 절감", fmt_n(co["saved_min"], "분"), f"{asm['saved_min']}분", f"{asm['saved_min']}분"],
        ["월 절감 시간", co_save, (f"약 {ROI_EXP['save_h']:.0f}시간", B_OK), (f"{ROI_CON['save_h']:.0f}시간", B_RV)],
        ["시간당 인건비", "____원", man(asm["wage"]), man(asm["wage"])],
        ["월 편익 (시간 × 인건비)", "파일럿 후 계산", man(ROI_EXP["benefit_m"]), man(ROI_CON["benefit_m"])],
        ["초기 비용 · 월 운영비", "____ · ____", costs, costs],
        ["첫해 ROI", "파일럿 후 계산", (pct(ROI_EXP["roi"]), B_OK), (pct(ROI_CON["roi"]), B_RV)],
        ["회수 기간", "파일럿 후 계산", (f"약 {PAYBACK:.1f}개월", B_OK), ("회수 못 함", B_RV)]]
table(s, 0.6, 2.5, [2.7, 1.75, 1.95, 1.95], rows, row_h=0.355, size=12, align=["l", "c", "c", "c"], name="ROI 표")
text(s, 0.6, 6.12, 8.35, 0.85, [
    P(R(f"가정값은 예시입니다. 자동 분류 건도 담당자가 판정·근거를 훑어본다고 보고 {asm['min_per_case']}분 중 "
        f"{asm['saved_min']}분을 절감, 인건비는 급여와 4대보험 등을 합쳐 시간당 {man(asm['wage'])}으로 잡았습니다.")),
    P(R("초기 비용: 사내 서버 설치 · 정산 시스템 연동 · 규칙 보완   월 운영비: 서버 · 유지보수   건당 API 요금 없음")),
    P(R("¹ 1 − 담당자 확인 비율 18% (가상 평가셋 28건, v2)   ² 실제 영수증 5건의 첫 결과는 모두 담당자 확인"))],
    size=10.5, color=MUTED, margin=0, ls=1.05)
box(s, 9.2, 2.5, 3.53, 1.5, fill=OK_T, radius=0.12, name="ROI 기대", paras=[
    P(R("기대 시나리오 (가정)", size=12, bold=True, color=OK)),
    P(R(f"첫해 ROI {pct(ROI_EXP['roi'])}", size=26, bold=True, color=OK)),
    P(R(f"약 {PAYBACK:.1f}개월이면 초기 비용 회수", size=13, color=INK))], anchor="m", margin=0.22)
box(s, 9.2, 4.15, 3.53, 1.35, fill=INDIGO_T, radius=0.12, name="손익분기점", paras=[
    P(R("손익분기점", size=12, bold=True, color=INDIGO)),
    P(R(f"자동 분류 {BREAK_EVEN:.0%}", size=26, bold=True, color=INDIGO)),
    P(R("파일럿 1개월에서 넘는지 확인", size=13, color=INK))], anchor="m", margin=0.22)
box(s, 9.2, 5.65, 3.53, 1.3, fill=CARD, radius=0.12, name="품질 효과", paras=[
    P(R("품질 효과", size=12, bold=True, color=MUTED)),
    P(R(f"잘못된 정상 {REPORT['v1_false_ok']} → {REPORT['v2_false_ok']}건", size=18, bold=True)),
    P(R(f"문제 영수증 {N_PROBLEM}건 중 {CAUGHT_V2}건을 걸러냄", size=12, color=MUTED), space_before=2)],
    anchor="m", margin=0.22)

# ====================================================================== 7. 02 고객 가치 정리 (14주차 강의의 6항목)
s = content_slide("02", "서비스 소개 및 장점", "고객 가치 한눈에: 대상 고객부터 ROI까지",
    "지금까지 내용을 여섯 항목으로 정리하겠습니다.\n"
    "대상 고객은 법인카드 경비 정산 담당자이고, 영수증을 내는 직원과 승인 부서장도 함께 이익을 봅니다. "
    "고통 지점은 한 장씩 눈으로 대조하는 시간, 정상처럼 보이는 서류를 놓치는 위험, 담당자마다 다른 기준입니다.\n"
    "가치 제안은 사진과 승인금액만 넣으면 판정과 근거가 나와서, 담당자가 사람이 봐야 하는 건에만 집중할 수 있다는 것입니다. "
    "차별점은 근거를 검산식까지 보여 주고, 같은 입력에 같은 결과가 나오고, 영수증을 외부 AI로 보내지 않는다는 점입니다.\n"
    "접근성 면에서는 설치 없이 웹 주소로 접속하고, 입력은 사진과 승인금액 두 가지뿐이며, "
    "결과는 승인, 반려, 추가 증빙 요청처럼 지금 쓰는 처리 용어로 나옵니다.\n"
    f"ROI는 가정값 기준으로 첫해 {pct(ROI_EXP['roi'])}, 약 {PAYBACK:.1f}개월 회수이고, "
    f"자동 분류 비율이 {BREAK_EVEN:.0%}보다 낮으면 손해이므로 파일럿에서 확인하겠습니다.")
items6 = [("대상 고객", ["1차: 법인카드 경비 정산 담당자 (재무·회계)", "2차: 영수증을 내는 직원 · 승인 부서장"]),
          ("Pain Point", ["영수증을 한 장씩 눈으로 대조", "정상처럼 보이는 서류(주문확인서 · 취소 전표)를 놓침",
                          "애매한 건의 처리 기준이 담당자마다 다름"]),
          ("가치 제안", ["사진과 승인금액만 넣으면 판정과 근거", "분명한 건은 바로 처리하고, 담당자는 '담당자 확인' 건에 집중"]),
          ("차별점", ["검산식까지 근거로 보여 줌 · 같은 입력 → 같은 결과", "영수증을 외부 AI로 보내지 않음 · 애매하면 사람에게"]),
          ("접근성", ["설치 없이 웹 주소로 접속", "입력은 사진과 승인금액 2개",
                      "결과는 승인 · 반려 · 추가 증빙 요청 등 지금 쓰는 처리 용어"]),
          ("ROI (가정)", [f"월 약 {ROI_EXP['save_h']:.0f}시간 절감 · 첫해 ROI {pct(ROI_EXP['roi'])} · 약 {PAYBACK:.1f}개월 회수",
                          f"자동 분류 {BREAK_EVEN:.0%} 미만이면 손해 → 파일럿에서 확인"])]
cw6, ch6 = (12.13 - 2 * 0.3) / 3, 2.3
for i, (h, lines) in enumerate(items6):
    x = 0.6 + (i % 3) * (cw6 + 0.3)
    y = 1.6 + (i // 3) * (ch6 + 0.25)
    last = i == len(items6) - 1
    box(s, x, y, cw6, ch6, fill=INDIGO_T if last else CARD, radius=0.12, name=f"6항목 {h}")
    circle(s, x + 0.22, y + 0.22, 0.44, str(i + 1), fill=INDIGO, size=13)
    text(s, x + 0.8, y + 0.22, cw6 - 1.0, 0.44, h, size=17, bold=True, color=INDIGO if last else INK, anchor="m",
         margin=0)
    text(s, x + 0.25, y + 0.85, cw6 - 0.45, ch6 - 1.0, [(t, {"bullet": True}) for t in lines], size=13, margin=0,
         space_after=4, ls=1.05, bullet_color=INDIGO)
text(s, 0.6, 6.55, 12.13, 0.35,
     "※ 14주차 강의의 고객 니즈 정리 6항목(대상 고객 · Pain Point · 가치 제안 · 차별점 · 접근성 · ROI)에 맞춰 정리",
     size=11, color=MUTED, margin=0)

# ====================================================================== 7. 03 주요 기능과 사용법 + URL
s = content_slide("03", "개발 서비스 소개", "한 화면에서 올리고, 누르고, 근거까지 확인합니다",
    "실제 화면입니다. 사용법은 세 단계입니다.\n"
    "첫째, 영수증 이미지를 올리고 카드 승인금액을 입력합니다. 시연용으로 가상 영수증 예시 10건을 넣어 두었고, 누르면 미리 계산한 결과가 바로 나옵니다.\n"
    "둘째, 점검하기를 누릅니다. 기본은 정확도가 높은 server 검출 모델이고, 빠른 모드를 켜면 가벼운 mobile 모델을 씁니다.\n"
    "셋째, 결과로 판정, 근거, 읽은 항목과 신뢰도, AI가 찾은 글자 박스 그림이 나옵니다. 오른쪽은 배달앱 영수증이 검산을 통과해 정상으로 판정된 화면입니다.\n"
    f"서비스 주소는 {URL_TEXT}입니다. QR 코드로도 접속할 수 있습니다.")
usage_steps = [("올리기", "영수증 이미지 + 카드 승인금액 입력\n(또는 가상 예시 10건 중 하나 클릭)"),
               ("점검하기", "기본: 정확도 우선(server 검출)\n'빠른 모드' 선택 시 mobile 검출"),
               ("확인하기", "판정 · 근거(검산식) · 읽은 항목과 신뢰도\n· 글자 박스 그림 · OCR 판독 줄")]
for i, (h, b) in enumerate(usage_steps):
    y = 1.65 + i * 1.18
    circle(s, 0.6, y, 0.5, str(i + 1), size=15)
    text(s, 1.25, y - 0.02, 3.95, 0.36, h, size=16, bold=True, margin=0)
    text(s, 1.25, y + 0.36, 3.95, 0.75, b, size=13, color=MUTED, margin=0, ls=1.05)
box(s, 0.6, 5.3, 4.6, 1.5, fill=INDIGO_T, radius=0.12, name="서비스 주소 상자")
qr = service_qr()
if qr:
    picture(s, qr, 0.75, 5.42, 1.26, 1.26, border=None, name="서비스 주소 QR")
else:
    box(s, 0.75, 5.42, 1.26, 1.26, fill=TODO_FILL, line=TODO_LINE, dash=True, radius=0.05, name="QR 자리표시",
        paras=[P(R("QR", bold=True, size=14)), P(R("TODO", size=11))], color=TODO_TEXT, align="c", anchor="m", margin=0)
    todo("서비스 주소 QR (SERVICE_URL을 넣고 segno 또는 qrcode 설치 후 다시 실행)")
text(s, 2.15, 5.45, 2.95, 1.25, [
    P(R("서비스 주소", size=13, bold=True, color=INDIGO)),
    P(R(URL_TEXT, size=13, bold=True, font=MONO if URL_READY else FONT), space_before=2),
    P(R("Modal · CPU 2개 · 메모리 4GB\n20분 안 쓰면 꺼져 첫 접속은 수십 초", size=11, color=MUTED), space_before=4)],
    margin=0)
shot, fname = screen_crop("usage")
if shot:
    _, (sx, sy, sw, sh) = picture(s, shot, 5.55, 1.6, 7.18, 3.4, name="화면 캡처: 정상 판정")
    text(s, sx, sy + sh + 0.05, sw, 0.3,
         "배달앱 영수증 → 정상 (가상 영수증, 로컬 실행 화면 캡처)", size=11, color=MUTED, margin=0)
else:
    todo_box(s, 5.55, 1.6, 7.18, 3.4, "캡처 예정", f"report/final/screens/{fname}")
# 예시 영수증 10건 (app.py의 EXAMPLES와 같은 구성)
label(s, 5.55, 5.42, 7.18, "예시 영수증 10건 (가상) ─ 누르면 미리 계산한 결과가 바로 표시", size=12)
ex_rows = [("정상", OK, OK_T, "배달앱 · 카드 매출전표 · 7도 기울어진 종이 · 90도 돌아간 전표"),
           ("추가 증빙 필요", MORE, MORE_T, "금액 차이 · 승인번호 없음 · 주문확인서 · 승인취소 전표"),
           ("담당자 확인", REVIEW, REVIEW_T, "외화(USD) 결제 전표 · 심하게 흔들린 사진")]
for i, (name, fg, bg, items) in enumerate(ex_rows):
    y = 5.8 + i * 0.37
    box(s, 5.55, y, 1.6, 0.3, fill=bg, radius=0.15, paras=name, size=11, bold=True, color=fg, align="c",
        anchor="m", margin=0, name=f"예시 {name}")
    text(s, 7.3, y, 5.43, 0.3, items, size=12, anchor="m", margin=0)

# ====================================================================== 8. 03 점검 이력·담당자 처리
shot, fname = screen_crop("history")
s = content_slide("03", "개발 서비스 소개", "점검 이력을 쌓고, 담당자 확인 건을 처리합니다",
    "점검 이력 탭입니다. 점검하기를 누를 때마다 결과가 Supabase 데이터베이스의 receipt_checks 테이블에 저장됩니다.\n"
    "판정별 건수와 자동 분류 비율 같은 통계를 보여 주고, 담당자 확인 판정은 자동으로 '확인 대기'에 들어갑니다. "
    "담당자는 원본을 보고 승인, 반려, 추가 증빙 요청 중 하나로 처리하고 메모를 남깁니다.\n"
    "같은 이미지가 다시 제출되면 이전 점검 기록과 함께 중복 제출 경고를 띄웁니다.\n"
    "개인정보를 위해 영수증 이미지, 파일 이름, OCR 전체 글자는 저장하지 않고, 승인번호는 끝 두 자리만 남깁니다. "
    "보존 기간은 1년으로 하고 지난 이력은 지우는 것을 도입할 때의 정책으로 두겠습니다. 지금 시연 서버에는 자동 삭제가 아직 없습니다."
    + ("" if shot else "\n[TODO: 점검 이력 탭 캡처가 생기면 오른쪽 회색 상자 자리에 들어감]"))
feats = [("판정별 통계", "전체 건수 · 판정별 건수 · 자동 분류 비율 · 평균 처리 시간"),
         ("확인 대기 목록", "'담당자 확인' 판정은 자동으로 '확인 대기'에 들어감"),
         ("담당자 처리", "승인 · 반려 · 추가 증빙 요청 + 메모, 처리 시각 기록"),
         ("중복 제출 경고", "같은 이미지(픽셀 지문 sha1)를 이전에 점검했으면 경고")]
for i, (h, b) in enumerate(feats):
    y = 1.62 + i * 0.92
    box(s, 0.6, y + 0.04, 0.5, 0.5, fill=INDIGO_T, radius=0.1, paras=str(i + 1), size=15, bold=True,
        color=INDIGO, align="c", anchor="m", margin=0)
    text(s, 1.3, y, 4.9, 0.36, h, size=16, bold=True, margin=0)
    text(s, 1.3, y + 0.38, 4.9, 0.45, b, size=13, color=MUTED, margin=0)
box(s, 0.6, 5.3, 5.65, 1.55, fill=CARD, radius=0.12, name="저장 원칙", paras=[
    P(R("저장하지 않음  ", bold=True, color=REVIEW, size=13), R("영수증 이미지 · 파일 이름 · OCR 전체 글자", size=13)),
    P(R("승인번호는 끝 2자리만  ", bold=True, size=13), R("예: ******21", size=13, font=MONO), space_before=4),
    P(R("행 수준 보안(RLS)  ", bold=True, size=13), R("브라우저 키로는 접근 불가, 서버만 접근", size=13), space_before=4),
    P(R("보존 기간  ", bold=True, size=13), R("1년 지난 이력은 삭제 (도입 시 정책)", size=13), space_before=4)],
    anchor="m", margin=(0.22, 0.12, 0.2, 0.12))
if shot:
    picture(s, shot, 6.65, 1.6, 6.08, 3.4, name="화면 캡처: 점검 이력")
else:
    todo_box(s, 6.65, 1.6, 6.08, 3.4, "캡처 예정", f"점검 이력 탭 화면 (report/final/screens/{fname})")
label(s, 6.65, 5.17, 6.08, "처리 상태 흐름", color=MUTED, size=12)
box(s, 6.65, 5.55, 2.05, 0.5, fill=OK_T, radius=0.1, paras="정상 · 추가 증빙 필요", size=12, bold=True, color=OK,
    align="c", anchor="m", margin=0)
arrow(s, 8.75, 5.8, 9.15, 5.8)
box(s, 9.2, 5.55, 1.5, 0.5, fill=CARD, radius=0.1, paras="자동 분류", size=12, bold=True, align="c", anchor="m", margin=0)
box(s, 6.65, 6.25, 2.05, 0.5, fill=REVIEW_T, radius=0.1, paras="담당자 확인", size=12, bold=True, color=REVIEW,
    align="c", anchor="m", margin=0)
arrow(s, 8.75, 6.5, 9.15, 6.5)
box(s, 9.2, 6.25, 1.5, 0.5, fill=INDIGO_T, radius=0.1, paras="확인 대기", size=12, bold=True, color=INDIGO,
    align="c", anchor="m", margin=0)
arrow(s, 10.75, 6.5, 11.1, 6.5)
box(s, 11.15, 6.12, 1.58, 0.76, fill=INK, radius=0.1, paras=["승인 · 반려", "추가 증빙 요청"], size=11, bold=True,
    color=WHITE, align="c", anchor="m", margin=0)

# ====================================================================== 9. 03 데이터 종류와 구조
s = content_slide("03", "개발 서비스 소개", "데이터: 가상 영수증 58건으로 평가, 이력은 최소한만 저장",
    f"데이터입니다. 평가에는 직접 만든 가상 영수증 {N_VIRTUAL}건을 썼습니다. 과제5의 기존 14건, 오류 분석과 개선에 쓴 평가셋 28건, "
    "범주는 같지만 값과 양식을 바꾼 홀드아웃 10건, 개선이 끝난 뒤 새로 만든 스트레스 6건입니다. "
    "실제 법인카드 영수증 2장은 카드번호와 승인번호가 있어서 공개하지 않고, 가린 그림만 씁니다. "
    f"범용 AI 비교 실험에도 같은 가상 {N_VIRTUAL}건만 보냈고, 실제 영수증은 외부 AI로 보내지 않았습니다.\n"
    "오른쪽은 데이터 구조입니다. 입력은 이미지와 승인금액이고, OCR은 글자 조각마다 글자, 신뢰도, 위치 박스를 줍니다. "
    "평가 결과는 CSV로, 웹서비스 점검 이력은 DB 테이블로 저장합니다. 자세한 열 설명은 샘플 데이터 설명서(데이터_설명.md)에 있습니다.")
label(s, 0.6, 1.6, 5.6, f"평가 데이터 · 가상 영수증 {N_VIRTUAL}건 (이미지 57장)")
ds = [("기존", M2["dev"]["n"], "과제5 샘플 + 오류 사례 (회귀 확인)"),
      ("평가셋", M2["eval"]["n"], "오류 분석·개선용: 열화 12 · 새 양식 7 · 함정 4 · 담당자 확인 5"),
      ("홀드아웃", M2["holdout"]["n"], "범주는 같고 값·양식을 바꿈 (회귀 재평가 포함)"),
      ("스트레스", M2["stress"]["n"], "개선 후 제작, 결과를 보고 규칙을 고치지 않음")]
for i, (name, n, desc) in enumerate(ds):
    y = 2.05 + i * 0.95
    text(s, 0.6, y, 1.35, 0.36, name, size=15, bold=True, margin=0)
    bw = 3.6 * n / 28
    box(s, 1.95, y + 0.04, bw, 0.3, fill=INDIGO, radius=0.04, name=f"막대 {name}")
    text(s, 1.95 + bw + 0.1, y, 0.7, 0.36, f"{n}건", size=14, bold=True, color=INDIGO, margin=0)
    text(s, 0.6, y + 0.4, 5.6, 0.4, desc, size=12, color=MUTED, margin=0)
box(s, 0.6, 5.95, 5.6, 0.85, fill=REVIEW_T, radius=0.1, name="실제 영수증", paras=[
    P(R("실제 법인카드 영수증 2장 (변형 포함 5건)", bold=True, size=13, color=REVIEW)),
    P(R("카드번호·승인번호가 있어 비공개 (git·제출·외부 AI 전송 제외), 가린 그림만 사용", size=12), space_before=2)],
    anchor="m", margin=0.18)
structs = [("입력", "영수증 이미지(PNG·JPG) + 카드 승인금액(원)", FONT),
           ("정답표 CSV", "sample_id, image_file, approved_amount, expected_result, expected_total, category, receipt_type, description", MONO),
           ("OCR 출력 JSON", '{"text": "36,000원", "score": 0.9996, "box": [754, 1287, 935, 1339]}', MONO),
           ("결과 CSV", "sample_id, expected, verdict, match, total_read, total_conf, approval, sec, reason", MONO),
           ("DB receipt_checks", "verdict, reasons, approved_amount, total_amount, image_sha1, det, sec, angle, review_status, review_memo, reviewed_at", MONO)]
for i, (h, b, f) in enumerate(structs):
    y = 1.6 + i * 1.06
    box(s, 6.6, y, 6.13, 0.92, fill=INDIGO_T if i == 4 else CARD, radius=0.1, name=f"데이터 구조 {h}")
    text(s, 6.78, y, 1.75, 0.92, h, size=13, bold=True, color=INDIGO if i == 4 else INK, anchor="m", margin=0)
    text(s, 8.55, y, 4.0, 0.92, b, size=12 if f == FONT else 11, font=f, anchor="m", margin=0, ls=1.05)

# ====================================================================== 10. 04 AI 모델
s = content_slide("04", "AI 모델 및 구현 구조", "AI 모델: PaddleOCR PP-OCRv5 (검출 + 한국어 인식)",
    "AI 모델은 PaddleOCR 3.3.2의 PP-OCRv5입니다. 글자 위치를 찾는 검출 모델은 PP-OCRv5_server_det, 84MB이고, "
    "글자를 읽는 인식 모델은 한국어용 korean_PP-OCRv5_mobile_rec, 14MB입니다. 한국어 인식 모델은 mobile 버전만 있어서 "
    "'검출은 server, 인식은 한국어 mobile'로 씁니다.\n"
    "선정 이유는 한국어 모델이 있고, 오픈소스라 무료이며, CPU에서 직접 돌아가 영수증을 외부로 보내지 않고, "
    "글자마다 신뢰도와 위치를 줘서 규칙에 쓸 수 있기 때문입니다. 다른 OCR과는 직접 비교하지 않았고, "
    f"멀티모달 LLM은 {LLM_NAME}와 가상 {N_VIRTUAL}건으로 비교했습니다. 그 결과는 서비스 평가에서 말씀드리겠습니다.\n"
    f"검출 모델은 실험으로 정했습니다. mobile은 약 {SPEEDUP}배 빠르지만 실제 사진에서 승인번호를 놓쳐서 server를 기본으로 했습니다. "
    "내장 방향 분류 모델은 오히려 결과가 나빠져서 버렸습니다.\n"
    "핵심은 '읽기는 AI, 판단은 규칙'입니다. 첫 버전이 틀린 15건 중 12건은 OCR이 아니라 규칙 문제였습니다.")
text(s, 0.6, 1.5, 12.13, 0.4, [P(R("모델 = ", color=MUTED),
     R(f"PP-OCRv5_server_det(검출, {MODEL_SIZE['server_det']}) + korean_PP-OCRv5_mobile_rec(한국어 인식, {MODEL_SIZE['korean_rec']})", bold=True))],
     size=15, margin=0)
label(s, 0.6, 2.05, 3.9, "사용한 모델 (CPU 실행)")
models = [("① 글자 위치 검출 · 기본", "PP-OCRv5_server_det", MODEL_SIZE["server_det"], INDIGO, WHITE),
          ("② 한국어 글자 인식", "korean_PP-OCRv5_mobile_rec", MODEL_SIZE["korean_rec"], INDIGO, WHITE),
          ("빠른 모드 검출 (선택)", "PP-OCRv5_mobile_det", MODEL_SIZE["mobile_det"], CARD, INK)]
for i, (h, m, sz, fill, color) in enumerate(models):
    y = 2.48 + i * 1.08
    box(s, 0.6, y, 3.9, 0.92, fill=fill, radius=0.1, name=f"모델 {i + 1}", paras=[
        P(R(h, size=12, color=color)), P(R(m, size=13, bold=True, font=MONO, color=color), R(f"  {sz}", size=12, color=color))],
        anchor="m", margin=0.16)
text(s, 0.6, 5.72, 3.9, 0.35, "PaddleOCR 3.3.2 · lang=\"korean\"", size=11, color=MUTED, margin=0)
label(s, 4.85, 2.05, 3.85, "선정 이유")
text(s, 4.85, 2.48, 3.85, 2.55, [
    ("한국어 인식 모델이 있음", {"bullet": True}),
    ("오픈소스(Apache-2.0) · 무료", {"bullet": True}),
    ("CPU에서 직접 실행 → 영수증을 외부로 보내지 않음", {"bullet": True}),
    ("글자마다 신뢰도와 위치를 줌 → 신뢰도 기준·줄 묶기·판독 품질 검사에 활용", {"bullet": True})],
    size=14, margin=0, space_after=6, ls=1.05, bullet_color=INDIGO)
box(s, 4.85, 5.1, 3.85, 0.95, fill=CARD, radius=0.1, name="검토한 대안", paras=[
    P(R("검토한 대안", bold=True, size=12)),
    P(R("Tesseract · 클라우드 OCR ", size=12), R("(비교 안 함)", size=11, color=MUTED), space_before=2),
    P(R("멀티모달 LLM ", size=12), R("(비교 실험함 → 05 평가)", size=11, color=INDIGO), space_before=1)],
    anchor="m", margin=0.16)
label(s, 9.05, 2.05, 3.68, "실험으로 정한 것")
box(s, 9.05, 2.48, 3.68, 1.78, fill=WHITE, line=LINE, radius=0.1, name="실험 server vs mobile", paras=[
    P(R("검출 모델: server vs mobile", bold=True, size=14)),
    P(R(f"mobile이 약 {SPEEDUP}배 빠름 ({SEC_SERVER}초 → {SEC_MOBILE}초, 가상 58건 판정 같음)", size=12, color=MUTED), space_before=3),
    P(R(f"실제 사진 {REPORT['real_mobile']} → ", size=12, color=MUTED), R("server 기본, mobile은 빠른 모드", size=12, bold=True, color=INDIGO), space_before=3)],
    margin=0.16, anchor="m", ls=1.05)
box(s, 9.05, 4.4, 3.68, 1.65, fill=WHITE, line=LINE, radius=0.1, name="실험 방향 분류", paras=[
    P(R("내장 문서 방향 분류", bold=True, size=14)),
    P(R(f"켜 보니 기존 14건 중 {REPORT['orientcls_dev'].split('/')[0]}건만 정답 (악화)", size=12, color=MUTED), space_before=3),
    P(R("폐기 → 품질이 낮을 때만 회전 재판독", size=12, bold=True, color=INDIGO), space_before=3)],
    margin=0.16, anchor="m", ls=1.05)
box(s, 0.6, 6.22, 12.13, 0.6, fill=INK, radius=0.1, name="핵심 메시지", paras=[
    P(R("읽기는 AI, 판단은 규칙", bold=True, size=16, color=WHITE),
      R(f"   ─  v1 오답 15건 중 {REPORT['rule_errors_of_15']}건은 OCR이 아니라 규칙(후처리) 문제였다", size=14, color="D5DAE0"))],
    anchor="m", margin=(0.3, 0, 0.2, 0))

# ====================================================================== 11. 04 구현 구조·처리 흐름
s = content_slide("04", "AI 모델 및 구현 구조", "구현 구조: 웹 화면 · 판정 엔진 · OCR 모델 · 이력 DB",
    "구현 구조입니다. 사용자는 브라우저로 Gradio 웹 화면에 접속합니다. 웹 화면(app.py)은 과제6의 판정 엔진(main.py)을 그대로 불러 쓰고, "
    "판정 엔진이 PaddleOCR 모델로 글자를 읽습니다. 점검 결과는 Supabase의 이력 테이블에 저장합니다. 배포는 Modal의 CPU 서버(CPU 2개, 메모리 4GB)를 씁니다. Hugging Face Spaces는 올해 7월부터 무료 계정에서 Gradio 앱을 새로 올릴 수 없게 되어 옮겼습니다.\n"
    "아래는 영수증 한 장의 처리 흐름입니다. 이미지를 받아 방향 정보를 반영하고, OCR로 글자를 검출하고 인식합니다. "
    "판독 품질이 낮으면 이미지를 돌려서 다시 읽고, 기울기를 보정한 뒤 같은 줄끼리 묶습니다. "
    "그다음 총액, 승인번호 같은 항목을 뽑고, 일곱 단계 규칙으로 판정해서 화면에 보여 주고 이력에 저장합니다. "
    "규칙은 처음 걸리는 단계에서 멈춥니다.")
label(s, 0.6, 1.55, 6.0, "시스템 구조")
box(s, 0.6, 2.2, 2.0, 1.0, fill=WHITE, line=LINE, radius=0.1, name="브라우저", paras=[
    P(R("브라우저", bold=True, size=14)), P(R("담당자 · 제출자", size=12, color=MUTED))], align="c", anchor="m")
box(s, 3.05, 1.9, 9.68, 1.62, fill=None, line=GRAY_V1, dash=True, radius=0.12, name="배포 경계")
text(s, 3.2, 1.93, 9.4, 0.3, "Modal · CPU 2개 · 메모리 4GB · 컨테이너 최대 1개" + ("" if URL_READY else "  ─  배포 확인 TODO"),
     size=11, color=MUTED, margin=0)
sysboxes = [(3.3, 2.75, INDIGO_T, INDIGO, "Gradio 웹 화면", "app.py"),
            (6.5, 2.75, INK, WHITE, "판정 엔진 (v2)", "main.py · analyze()"),
            (9.7, 2.8, INDIGO, WHITE, "PaddleOCR 모델 파일", "server_det · mobile_det · korean_rec")]
for i, (x, w, fill, color, h, sub) in enumerate(sysboxes):
    box(s, x, 2.3, w, 1.0, fill=fill, radius=0.1, name=f"구조 {h}", paras=[
        P(R(h, bold=True, size=14)), P(R(sub, size=11, font=MONO if i < 2 else FONT))], color=color, align="c", anchor="m",
        margin=0.06)
arrow(s, 2.65, 2.8, 3.25, 2.8, both=True)
arrow(s, 6.1, 2.8, 6.45, 2.8, both=True)
arrow(s, 9.3, 2.8, 9.65, 2.8, both=True)
box(s, 3.3, 3.78, 2.75, 0.72, fill=CARD, line=LINE, radius=0.1, name="구조 Supabase", paras=[
    P(R("Supabase 점검 이력", bold=True, size=13)), P(R("receipt_checks (db.py)", size=11, font=MONO))], align="c", anchor="m",
    margin=0.04)
arrow(s, 4.675, 3.33, 4.675, 3.75, both=True)
text(s, 6.25, 3.85, 6.4, 0.6, "판정·금액·근거만 저장 (이미지·OCR 글자 저장 안 함)", size=12, color=MUTED, anchor="m", margin=0)
label(s, 0.6, 4.65, 8.0, "영수증 1장 처리 흐름")
text(s, 8.9, 4.68, 3.83, 0.3, [P(R("■ ", color=INDIGO), R("AI 모델   "), R("■ ", color=INK), R("규칙·후처리"))],
     size=11, color=MUTED, align="r", margin=0)
fl = [("① 입력", "이미지 + 승인금액\nEXIF 방향 반영"), ("② OCR (AI)", "글자 검출 →\n한국어 인식"),
      ("③ 판독 품질", "낮으면 90·270·180도\n돌려 다시 읽기"), ("④ 줄 묶기", "기울기 보정 후\n같은 높이끼리"),
      ("⑤ 항목·규칙", "총액·승인번호 추출\n→ 7단계 규칙 판정"), ("⑥ 결과", "판정·근거 화면\n+ 이력 저장")]
fw, fg = (12.13 - 5 * 0.28) / 6, 0.28
for i, (h, b) in enumerate(fl):
    x = 0.6 + i * (fw + fg)
    ai = i == 1
    box(s, x, 5.05, fw, 1.08, fill=INDIGO if ai else CARD, radius=0.1, name=f"흐름 {h}", paras=[
        P(R(h, bold=True, size=13)), P(R(b, size=11), space_before=2)], color=WHITE if ai else INK, align="c",
        anchor="m", margin=0.05)
    if i < len(fl) - 1:
        arrow(s, x + fw + 0.03, 5.59, x + fw + fg - 0.03, 5.59, w=1.5)
text(s, 0.6, 6.3, 12.13, 0.5, [P(R("판정 순서 ", bold=True), R("(처음 걸리는 규칙에서 멈춤)  ", color=MUTED),
     R("판독 품질 → 서류 종류·취소 → 외화 → 승인번호 → 총액·신뢰도(0.85) → 검산 → 승인금액 비교"))],
     size=13, margin=0, anchor="m")

# ====================================================================== 04 다른 시스템 연동: CardCheck ↔ OCR API (12/7)
s = content_slide("04", "AI 모델 및 구현 구조", "다른 업무 시스템도 같은 OCR을 씁니다: CardCheck 연동",
    "같은 OCR 서버를 다른 업무 시스템에서도 부를 수 있게 했습니다. CardCheck는 법인카드 추가 증빙을 보완하는 웹 프로토타입인데, "
    "배달 영수증 사진을 올리면 금액을 읽어 카드 승인금액과 맞춰 봅니다. 원래는 브라우저 안의 Tesseract.js로 읽어서 한 장에 15.9초가 걸렸습니다.\n"
    "이제 CardCheck가 사진을 이 서비스의 /api/read로 보내면, 같은 서버의 PaddleOCR이 글자와 총액을 돌려줍니다. 웹 화면과 API가 OCR 엔진 하나를 같이 쓰므로, 동시에 쓰지 않게 잠금을 걸었습니다. "
    "서버가 25초 안에 답하지 않으면 예전처럼 브라우저에서 읽고, 글자가 든 PDF는 서버로 보내지 않고 브라우저에서 바로 읽습니다.\n"
    "안전장치로, CardCheck 주소에서 온 요청만 받고, IP마다 1분에 20번, 10MB 이하 PNG와 JPEG만 받습니다. 보내기 전에 사진의 위치 정보(EXIF)를 지우고, "
    "서버는 사진을 처리한 뒤 바로 지우며 DB에도 넣지 않습니다. API는 금액만 읽고, 판정은 CardCheck의 규칙과 담당자가 합니다.\n"
    "실제 CardCheck 주소에서 가상 배달 영수증을 올려 보니 26,800원을 정확히 읽었고, 1~1.5초 만에 끝났습니다. "
    "사내 도입 단계에서 말씀드릴 정산 시스템 연동도 이렇게 API로 붙이면 됩니다.")
label(s, 0.6, 1.55, 12.13, "연동 구조")
box(s, 0.6, 2.05, 2.7, 1.2, fill=WHITE, line=LINE, radius=0.1, name="CardCheck", paras=[
    P(R("CardCheck", bold=True, size=15)), P(R("법인카드 증빙 보완 (Vercel)", size=11, color=MUTED), space_before=2),
    P(R("배달 영수증 사진 첨부", size=11, color=MUTED))], align="c", anchor="m")
box(s, 4.35, 1.85, 8.38, 1.62, fill=None, line=GRAY_V1, dash=True, radius=0.12, name="Modal 경계")
text(s, 4.5, 1.88, 8.1, 0.3, "Modal 서버 하나 · 같은 컨테이너", size=11, color=MUTED, margin=0)
api_boxes = [(4.6, 2.55, INDIGO_T, INDIGO, "OCR API", "/api/read (api.py)"),
             (7.55, 2.55, INDIGO, WHITE, "PaddleOCR", "엔진 1개 · 잠금"),
             (10.5, 2.0, CARD, INK, "Gradio 화면", "app.py")]
for x, w, fill, color, h, sub in api_boxes:
    box(s, x, 2.25, w, 1.0, fill=fill, radius=0.1, name=f"연동 {h}", paras=[
        P(R(h, bold=True, size=14)), P(R(sub, size=11, font=MONO if "." in sub else FONT))],
        color=color, align="c", anchor="m", margin=0.05)
arrow(s, 3.35, 2.5, 4.55, 2.5, color=INDIGO)
arrow(s, 4.55, 3.0, 3.35, 3.0, color=OK)
text(s, 3.35, 2.15, 0.95, 0.3, "사진", size=10, color=INDIGO, align="c", margin=0)
text(s, 3.35, 3.05, 0.95, 0.3, "글자·총액", size=10, color=OK, align="c", margin=0)
arrow(s, 7.2, 2.75, 7.5, 2.75, both=True)
arrow(s, 10.15, 2.75, 10.45, 2.75, both=True)
arrow(s, 1.95, 3.3, 1.95, 3.62, color=GRAY_V1)
box(s, 0.6, 3.65, 2.7, 0.72, fill=CARD, radius=0.1, name="브라우저 대체 경로", paras=[
    P(R("25초 안에 답이 없으면", size=11, color=MUTED)), P(R("브라우저 Tesseract.js로 읽기", size=12, bold=True))],
    align="c", anchor="m", margin=0.04)
text(s, 4.35, 3.62, 8.38, 0.8, [P(R("API는 금액만 읽고, 판정은 CardCheck 규칙과 담당자가 합니다", bold=True)),
     P(R("글자가 든 PDF는 서버로 보내지 않고 브라우저에서 바로 읽음", color=MUTED), space_before=3)], size=12, anchor="m", margin=0)
label(s, 0.6, 4.6, 6.6, "안전장치")
table(s, 0.6, 5.0, [1.3, 5.45], [
    ["구분", "내용"],
    ["받는 곳", "CardCheck 주소에서 온 요청만 (CORS)"],
    ["남용 방지", "IP마다 1분 20번 · 10MB 이하 PNG·JPEG만"],
    ["개인정보", "위치 정보(EXIF) 지우고 전송 · 처리 뒤 삭제 · DB 저장 안 함"]],
    row_h=0.44, size=12, name="연동 안전장치 표")
label(s, 7.55, 4.6, 5.18, "측정 (가상 배달 영수증 T04 · 26,800원)")
for i, (big, head, sub, fg, bg) in enumerate([
        ("15.9초 → 1~1.5초", "사진 한 장 금액 판독", "브라우저 OCR → OCR 서버", INDIGO, INDIGO_T),
        ("26,800원 일치", "실제 CardCheck 주소에서", "첨부 목록에 '(OCR 서버)'로 표시", OK, OK_T)]):
    box(s, 7.55, 5.0 + i * 0.92, 5.18, 0.82, fill=bg, radius=0.1, name=f"연동 측정 {head}", paras=[
        P(R(big, size=18, bold=True, color=fg), R("   " + head, size=12, bold=True)),
        P(R(sub, size=11, color=MUTED), space_before=1)], anchor="m", margin=(0.2, 0.04, 0.1, 0.04))

# ====================================================================== 04 역할 분담·안전장치 (13·14주차 강의)
s = content_slide("04", "AI 모델 및 구현 구조", "AI는 읽고, 코드는 판정하고, 사람이 책임집니다",
    "설계 원칙입니다. 역할을 셋으로 나눴습니다. AI인 PaddleOCR은 글자와 위치, 신뢰도를 읽기만 하고 판단하지 않습니다. "
    "규칙 엔진은 검산, 금액 비교, 서류 종류를 확인해 판정과 근거를 제안합니다. 최종 승인과 반려는 담당자가 하고 책임도 담당자에게 있습니다.\n"
    "판정을 LLM에 맡기지 않은 이유는, 회사 규정이 정해진 계산이라 일반 프로그램으로 충분하기 때문입니다. "
    "수업에서도 일반 프로그램으로 풀 수 있으면 AI를 쓰지 않는 것이 좋은 설계일 수 있다고 배웠습니다. "
    "규칙은 근거를 설명할 수 있고, 같은 입력에 같은 결과를 내고, 영수증을 외부로 보내지 않습니다. "
    "실험에서도 사진을 통째로 받은 LLM은 글자가 안 보이는 영수증 2장을 '정상'으로 판정했습니다.\n"
    "오른쪽은 정확도만으로는 부족하다는 수업의 평가 관점에 맞춰 정리한 것입니다. 오류의 영향, 검증 가능성, 복구 가능성, 책임 주체를 "
    "각각 기능으로 대응했습니다.\n"
    "아래는 수업에서 배운 자율성 단계입니다. 지금 서비스는 판정을 제안하고 사람이 처리하는 '업무 제안' 단계입니다. "
    "정산 시스템과 연동하면, 정상 건은 승인 처리를 준비하고 담당자가 확인하면 실행하는 '승인 기반 실행'까지 갈 수 있습니다. "
    "이 단계 구분은 업계 표준이 아니라 수업에서 쓴 분류입니다.")
label(s, 0.6, 1.55, 6.9, "역할 분담")
roles = [("AI · PaddleOCR", "글자 · 위치 · 신뢰도\n읽기", "판단하지 않음", INDIGO, WHITE),
         ("코드 · 규칙 엔진", "검산 · 금액 · 서류 종류\n→ 판정과 근거 제안", "같은 입력 → 같은 결과", INK, WHITE),
         ("사람 · 담당자", "'담당자 확인' 건 처리\n최종 승인 · 반려", "책임", CARD, INK)]
rw = (6.9 - 2 * 0.3) / 3
for i, (h, b, tag, fill, color) in enumerate(roles):
    x = 0.6 + i * (rw + 0.3)
    box(s, x, 1.95, rw, 1.55, fill=fill, radius=0.12, name=f"역할 {h}", paras=[
        P(R(h, bold=True, size=14)), P(R(b, size=12), space_before=4),
        P(R(tag, bold=True, size=12, color=INDIGO_L if fill != CARD else INDIGO), space_before=4)],
        color=color, align="c", anchor="m", margin=0.08)
    if i < 2:
        arrow(s, x + rw + 0.04, 2.72, x + rw + 0.26, 2.72, color=INK)
box(s, 0.6, 3.68, 6.9, 1.32, fill=CARD, radius=0.12, name="LLM에 맡기지 않은 이유", paras=[
    P(R("판정을 LLM에 맡기지 않은 이유", bold=True, size=14)),
    P(R("회사 규정(승인번호 필수 · 검산 · 금액 비교)은 정해진 계산이라 일반 프로그램으로 충분합니다. "
        "규칙은 근거를 설명할 수 있고, 같은 입력에 같은 결과를 내고, 영수증을 외부로 보내지 않습니다.", size=12, color=INK),
      space_before=4),
    P(R("실험: 사진을 받은 LLM은 글자가 안 보이는 영수증 2장도 '정상'", size=12, bold=True, color=REVIEW), space_before=3)],
    anchor="m", margin=0.2, ls=1.05)
label(s, 7.85, 1.55, 4.88, "오류가 나도 감당할 수 있게")
table(s, 7.85, 1.95, [1.4, 3.48], [
    ["평가 관점", "이 서비스의 대응"],
    ["오류의 영향", "가장 위험한 '잘못된 정상'을 따로 세고, 애매하면 담당자 확인으로"],
    ["검증 가능성", "판정마다 근거 · 검산식 · 신뢰도를 보여 줌"],
    ["복구 가능성", "점검 이력을 남기고, 담당자가 승인 · 반려로 바로잡음"],
    ["책임 주체", "최종 승인 · 반려는 담당자, 서비스는 1차 분류만"]],
    row_h=0.59, size=12, name="평가 관점 표")
label(s, 0.6, 5.12, 12.13, "자율성 단계 ─ 지금은 '업무 제안' (13주차 강의의 분류)")
levels = ["정보 제공", "업무 제안", "실행 준비", "승인 기반 실행", "제한된 자율 실행"]
lw5, lg = (12.13 - 4 * 0.35) / 5, 0.35
for i, name in enumerate(levels):
    x = 0.6 + i * (lw5 + lg)
    now, goal = i == 1, i == 3
    tag = "지금" if now else ("연동 후 목표" if goal else "")
    box(s, x, 5.47, lw5, 0.62, fill=INDIGO if now else (WHITE if goal else CARD), line=INDIGO if goal else None,
        dash=goal, radius=0.1, paras=[P(R(name, size=13))] + ([P(R(tag, size=10))] if tag else []),
        bold=now or goal, color=WHITE if now else (INDIGO if goal else MUTED), align="c", anchor="m", margin=0,
        name=f"자율성 {name}")
    if i < len(levels) - 1:
        arrow(s, x + lw5 + 0.04, 5.78, x + lw5 + lg - 0.04, 5.78, color=GRAY_V1, w=1.25)
text(s, 0.6, 6.2, 12.13, 0.7, [
    P(R("지금  ", bold=True, color=INDIGO), R("판정을 제안하고 담당자가 처리      "),
      R("연동 후  ", bold=True, color=INDIGO), R("정상 건은 승인 처리를 준비하고, 담당자가 확인하면 실행")),
    P(R("이미 있는 안전장치  ", bold=True, color=MUTED),
      R("사람 승인(담당자 처리 탭) · 같은 이미지 재제출 경고 · 점검 이력(실행 기록)", color=MUTED), space_before=4)],
    size=12, margin=0)

# ====================================================================== 12. 05 판정 정확도
s = content_slide("05", "서비스 평가", f"문제 영수증 {N_PROBLEM}건 중 {CAUGHT_V2}건을 걸러냅니다 (v1은 {CAUGHT_V1}건)",
    "평가 결과입니다. 정확도보다 먼저 볼 숫자는 문제 영수증을 놓치지 않는 비율입니다. "
    f"정답이 정상이 아닌 영수증 {N_PROBLEM}건 중에서 개선 전에는 {CAUGHT_V1}건, 개선 후에는 {CAUGHT_V2}건을 걸러냈습니다. "
    f"재현율로 {CAUGHT_V1 / N_PROBLEM:.0%}에서 {CAUGHT_V2 / N_PROBLEM:.0%}입니다. 놓친 1건은 X06 현금영수증입니다. "
    "수업에서 정확도가 높아도 놓친 위험이 무엇인지 봐야 한다고 배웠는데, 이 서비스에서 놓친 건은 증빙 없이 비용이 처리되기 때문에 따로 봅니다.\n"
    "왼쪽은 세트별 정확도입니다. 기존 14건은 개선 전후 모두 100%를 유지했고, 오류 분석에 쓴 평가셋은 46%에서 100%, "
    "홀드아웃은 50%에서 100%가 되었습니다. 개선이 끝난 뒤 만든 스트레스셋은 33% 그대로입니다.\n"
    "가장 위험한 잘못된 정상은 가상 58건에서 5건이 1건으로 줄었습니다. 평가셋의 담당자 확인 F1은 0.17에서 1.00이 되었는데, "
    "사람이 봐야 하는 이미지만 담당자 확인으로 넘기게 되었다는 뜻입니다. 실제 영수증 5건은 처음 0/5였고 규칙 두 개를 고친 뒤 5/5입니다.\n"
    "다만 평가셋은 보면서 고쳤기 때문에 100%는 과대평가이고, 이 부분은 한계에서 다시 말씀드리겠습니다.")
cd = CategoryChartData()
cd.categories = [f"기존 {M2['dev']['n']}건", f"평가셋 {M2['eval']['n']}건", f"홀드아웃 {M2['holdout']['n']}건",
                 f"스트레스 {M2['stress']['n']}건"]
cd.add_series("v1 (과제5)", [REPORT["v1_acc"][k] for k in SETS], number_format="0%")
cd.add_series("v2 (개선)", [M2[k]["accuracy"] for k in SETS], number_format="0%")
label(s, 0.6, 1.55, 7.4, f"세트별 정확도 (가상 영수증 {N_VIRTUAL}건, server 검출)")
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, In(0.6), In(1.95), In(7.5), In(4.5), cd)
gf.name = "정확도 차트"
ch = gf.chart
ch.font.size = Pt(12)
ch.font.name = FONT
ch.font.color.rgb = rgb(MUTED)
ch.has_legend = True
ch.legend.position = XL_LEGEND_POSITION.TOP
ch.legend.include_in_layout = False
ch.legend.font.size = Pt(12)
plot = ch.plots[0]
plot.gap_width = 70
plot.overlap = -5
plot.has_data_labels = True
dl = plot.data_labels
dl.number_format = "0%"
dl.number_format_is_linked = False
dl.position = XL_LABEL_POSITION.OUTSIDE_END
dl.font.size = Pt(12)
dl.font.color.rgb = rgb(INK)
for ser, color in zip(plot.series, [GRAY_V1, INDIGO]):
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = rgb(color)
va = ch.value_axis
va.maximum_scale = 1.15
va.minimum_scale = 0
va.major_unit = 0.25
va.has_major_gridlines = True
va.major_gridlines.format.line.color.rgb = rgb("E3E6EA")
va.tick_labels.number_format = "0%"
va.tick_labels.number_format_is_linked = False
va.tick_labels.font.size = Pt(11)
va.format.line.fill.background()
ca = ch.category_axis
ca.tick_labels.font.size = Pt(12)
ca.format.line.color.rgb = rgb(LINE)
stats = [(f"{CAUGHT_V1} → {CAUGHT_V2}건", f"문제 영수증 {N_PROBLEM}건 중 걸러낸 수",
          f"재현율 {CAUGHT_V1 / N_PROBLEM:.0%} → {CAUGHT_V2 / N_PROBLEM:.0%} · 놓친 1건: X06 현금영수증", OK, OK_T),
         (f"{REPORT['v1_eval_review_f1']:.2f} → 1.00", "평가셋 '담당자 확인' F1",
          f"담당자 확인 비율 {REPORT['v1_eval_review_rate']:.0%} → {M2['eval']['review_rate']:.0%}", INDIGO, INDIGO_T),
         (f"{REPORT['real_first']} → {REPORT['real_after']}", "실제 영수증 5건 (실물 2장)",
          "규칙 2개를 고치기 전 → 후", MORE, MORE_T)]
for i, (big, head, sub, fg, bg) in enumerate(stats):
    y = 1.6 + i * 1.6
    box(s, 8.45, y, 4.28, 1.45, fill=bg, radius=0.12, name=f"수치 {head}", paras=[
        P(R(big, size=28, bold=True, color=fg)), P(R(head, size=14, bold=True), space_before=2),
        P(R(sub, size=12, color=MUTED))], anchor="m", margin=0.22)
text(s, 0.6, 6.5, 12.13, 0.35,
     "※ 평가셋은 오류를 보면서 규칙을 고친 세트라 100%는 과대평가입니다(05 한계). 출처: 과제6 보고서, results/v2/metrics.json",
     size=11, color=MUTED, margin=0)

# ====================================================================== 05 범용 AI(LLM) 비교 실험 (12/8)
nv = N_VIRTUAL
s = content_slide("05", "서비스 평가", "범용 AI 비교: 판정은 맡기지 않고, 경고에만 씁니다",
    f"범용 AI와 직접 비교한 실험입니다. 같은 가상 {nv}건을 구글의 {LLM_NAME}에 물었습니다. "
    "담당자가 챗봇에 영수증 사진을 올리고, 회사 판정 기준과 카드 승인금액을 붙여서 묻는 상황을 가정했습니다.\n"
    f"왼쪽은 사진을 그대로 물은 실험 A입니다. 정확도는 {LG['correct']}/{nv}로 우리 서비스 {LO['correct']}/{nv}와 비슷했고, "
    f"총액은 {LG['total_ok']}/{nv}로 오히려 더 잘 읽었습니다. 우리 서비스가 틀린 X02, X03, X06도 맞혔습니다. "
    f"그런데 가장 위험한 잘못된 정상이 {len(LG['false_ok'])}건 나왔습니다. 아래 두 영수증은 색이 바랜 감열지와 썸네일 크기 사진이라 "
    "글자가 거의 보이지 않는데, 총액을 승인금액과 똑같이 대고 '정상'이라고 답했습니다. 승인금액을 같이 주니 거기에 맞춰 버린 것으로 보입니다. "
    "우리 서비스는 두 건 모두 담당자 확인으로 넘겼습니다.\n"
    "오른쪽은 실험 B입니다. 사진 대신 PaddleOCR이 읽은 글자만 보내고, 판정은 규칙이 그대로 하되 "
    "LLM과 판정이나 총액이 다르면 '담당자 확인 권장' 경고만 띄우는 보조 검토를 가정했습니다. "
    f"규칙이 틀린 {LLM['wrong']}건 중 {len(LLM['caught'])}건에 경고가 떴고, 규칙의 유일한 잘못된 정상인 X06 현금영수증도 잡았습니다. "
    f"규칙이 맞은 {LLM['right']}건에는 괜한 경고가 한 건도 없었습니다.\n"
    "그래서 결론은 판정은 규칙이 하고, LLM은 경고에만 쓰는 것입니다. 다만 지금 배포한 서비스에는 넣지 않았습니다. "
    "무료 등급은 보낸 내용이 구글 제품 개선에 쓰일 수 있고 하루 요청이 20번 안팎이라, 입력을 학습에 쓰지 않는 API로 파일럿에서 붙이겠습니다.\n"
    f"한계도 있습니다. 가상 {nv}건을 6건씩 묶어 한 번씩만 물었기 때문에, 같은 질문을 반복했을 때 같은 답이 나오는지는 확인하지 않았습니다. "
    "더 큰 모델인 Gemini 4 Hydrogen은 서버가 붐벼 11장만 받았고, 11장은 모두 맞혔습니다.")
label(s, 0.6, 1.55, 6.9, f"실험 A · 영수증 사진을 그대로 물음 ({LLM_NAME})")
bad = lambda t: [P(R(t, bold=True, color=REVIEW))]
table(s, 0.6, 1.95, [2.9, 2.0, 2.0], [
    ["", "우리 서비스", LLM_NAME],
    ["판정 정확도", f"{LO['correct']}/{nv}", f"{LG['correct']}/{nv}"],
    ["잘못된 정상 (가장 위험)", f"{len(LO['false_ok'])}건 ({', '.join(LO['false_ok'])})",
     bad(f"{len(LG['false_ok'])}건 ({' · '.join(LG['false_ok'])})")],
    ["문제 영수증을 걸러냄", f"{LO['caught']}/{LO['problems']}", f"{LG['caught']}/{LG['problems']}"],
    ["총액을 정확히 읽음", f"{LO['total_ok']}/{LO['with_total']}", f"{LG['total_ok']}/{LG['with_total']}"]],
    row_h=0.4, size=13, align=["l", "c", "c"], name="실험 A 표")
label(s, 0.6, 4.12, 6.9, "글자가 거의 안 보이는데 '정상' ─ 총액은 승인금액과 똑같이", color=REVIEW, size=13)
for i, (sid, what) in enumerate([("E24", "색이 바랜 감열지"), ("E27", "썸네일 크기 사진")]):
    c, g = LLM["cases"][sid], LLM["img"][sid]
    x = 0.6 + i * 3.5
    picture(s, rp(c["image"]), x, 4.5, 1.25, 1.62, name=f"{sid} 영수증")
    text(s, x + 1.38, 4.5, 2.0, 1.62, [
        P(R(sid, bold=True, size=13), R("  " + what, size=11, color=MUTED)),
        P(R("정답 ", size=11, color=MUTED), R(c["expected"], size=12), space_before=4),
        P(R("LLM ", size=11, color=MUTED), R(f"{g['verdict']} · {g['total']:,}원", size=12, bold=True, color=REVIEW), space_before=2),
        P(R("승인금액 ", size=11, color=MUTED), R(f"{c['approved']:,}원", size=12), space_before=2),
        P(R("우리 ", size=11, color=MUTED), R(c["ours"], size=12, bold=True, color=OK), space_before=2)],
        anchor="m", margin=0)
label(s, 7.85, 1.55, 4.88, "실험 B · OCR 글자만 보내고, 다르면 경고만")
text(s, 7.85, 1.92, 4.88, 0.56, "판정은 규칙이 그대로. 규칙이 자동 처리한 건에서 LLM의 판정이나 총액이 다르면 '담당자 확인 권장'",
     size=12, color=MUTED, margin=0, ls=1.05)
for i, (big, head, sub, fg, bg) in enumerate([
        (f"{len(LLM['caught'])}/{LLM['wrong']}건", "규칙이 틀린 건에 경고",
         f"{' · '.join(LLM['caught'])} ─ 규칙의 잘못된 정상 X06도 잡음", OK, OK_T),
        (f"{LLM['noise']}/{LLM['right']}건", "규칙이 맞은 건에 괜한 경고", "담당자 일을 늘리지 않음", INDIGO, INDIGO_T)]):
    box(s, 7.85, 2.55 + i * 1.25, 4.88, 1.13, fill=bg, radius=0.12, name=f"실험 B {head}", paras=[
        P(R(big, size=26, bold=True, color=fg), R("   " + head, size=14, bold=True)),
        P(R(sub, size=12, color=MUTED), space_before=2)], anchor="m", margin=0.22)
box(s, 7.85, 5.05, 4.88, 1.07, fill=CARD, radius=0.12, name="지금 넣지 않은 이유", paras=[
    P(R("지금 배포한 서비스에는 넣지 않음", bold=True, size=13)),
    P(R("무료 등급은 보낸 내용이 제품 개선에 쓰일 수 있고, 하루 20번 안팎 한도 → 학습에 쓰지 않는 API로 파일럿에서",
        size=11, color=MUTED), space_before=3)], anchor="m", margin=0.2, ls=1.05)
box(s, 0.6, 6.24, 12.13, 0.48, fill=INK, radius=0.1, name="LLM 결론", paras=[
    P(R("판정은 규칙, LLM은 경고만", bold=True, size=15, color=WHITE),
      R("   ─  사진을 통째로 맡기면 못 읽는 영수증도 '정상'이 나올 수 있다", size=13, color="D5DAE0"))],
    anchor="m", margin=(0.3, 0, 0.2, 0))
text(s, 0.6, 6.76, 12.13, 0.26,
     f"조건: 가상 {nv}건 · 회사 판정 기준과 승인금액을 함께 주고 6건씩 묶어 1회 질문 · 무료 등급 · 1장 평균 {LLM['sec']:.1f}초 · "
     "Gemini 4 Hydrogen은 서버 혼잡으로 11장만(모두 정답) · results/gemini/",
     size=10, color=MUTED, margin=0)

# ====================================================================== 13. 05 처리 시간·웹 기능 테스트
reg_txt = (f"{APP_REG[0]}/{APP_REG[2]}" if APP_REG else "TODO")
if not APP_REG:
    todo("웹 경로 회귀 확인 결과 (results/app_check_server.csv)")
s = content_slide("05", "서비스 평가", "처리 시간과 웹 기능 테스트",
    f"처리 시간입니다. 과제6 평가에서 가상 58건 평균은 server 검출 {SEC_SERVER}초, mobile 검출 {SEC_MOBILE}초였습니다.\n"
    "12월 3일에 노트북에서 다시 재 보니 server는 1장에 13~26초, 90도 돌아간 영수증을 다시 읽으면 64초, 메모리는 최대 2.3GB가 들었습니다. "
    "mobile은 3~5초, 13초, 1.05GB였습니다. 첫 장 워밍업 등 측정 조건이 달라서 두 값은 구분해서 봐야 합니다. "
    "배포 서버(Modal)에서 같은 배달앱 영수증(S01)은 server 3.3초, mobile 1.3초였고, 90도 돌아간 영수증(E12)은 9.5초와 3.7초였습니다. "
    "다만 20분 동안 아무도 안 쓰면 서버가 꺼져서, 첫 접속은 수십 초가 더 걸립니다.\n"
    f"오른쪽은 웹 기능 테스트입니다. 웹 화면 경로로 가상 58건을 다시 판정했더니 판정과 근거가 과제6 결과와 모두 같았습니다({reg_txt}). "
    "아래 표는 배포 서버에서 시나리오 10개를 직접 돌린 결과입니다. 판정 6건은 모두 기대대로 나왔고, 서버 처리 시간은 1.3초에서 9.5초였습니다. "
    "다만 한국에서 미국 동부 서버까지 오가는 시간을 더하면 8초에서 16초가 걸립니다. "
    "이미지가 아닌 파일과 승인금액 빈칸·음수는 한국어 안내가, 같은 이미지를 다시 내면 중복 제출 경고가 떴습니다. "
    "처음 재었을 때는 이미지가 아닌 파일에 영어 기본 오류가 그대로 보여서, 안내 문구로 바꾸고 다시 배포했습니다.")
label(s, 0.6, 1.55, 5.7, "처리 시간 (1장)")
L = LAPTOP_1203
trows = [["구분", "server (기본)", "mobile (빠른 모드)"],
         [f"과제6 평가 · 가상 {N_VIRTUAL}건 평균", f"{SEC_SERVER}초", f"{SEC_MOBILE}초"],
         ["12/3 노트북 · 1장", L["server"]["one"], L["mobile"]["one"]],
         ["12/3 노트북 · 회전 재판독(E12)", L["server"]["rot"], L["mobile"]["rot"]],
         ["12/3 노트북 · 최대 메모리", L["server"]["mem"], L["mobile"]["mem"]],
         ["12/3 노트북 · 모델 로딩", L["server"]["load"], L["mobile"]["load"]],
         ["Modal 서버 · 1장 (S01)", "3.3초", "1.3초"],
         ["Modal 서버 · 회전 재판독(E12)", "9.5초", "3.7초"]]
# Modal 값: 12/7 새벽 배포 서버에서 [점검하기] 경로로 잰 서버 처리 시간 (results/app_scenarios_modal.csv, mobile은 같은 날 따로 측정)
table(s, 0.6, 1.95, [2.75, 1.35, 1.8], trows, row_h=0.42, size=12, align=["l", "c", "c"], name="처리 시간 표")
text(s, 0.6, 5.4, 5.9, 1.45, [
    ("12/3 실측: 노트북(i5-10210U), 가상 영수증 4장. 첫 장 워밍업·노트북 상태 때문에 보고서 평균보다 느림 → 발표에서 둘을 구분", {"bullet": True}),
    (f"mobile은 가상 {N_VIRTUAL}건 판정이 같았지만 실제 사진에서 승인번호를 놓침({REPORT['real_mobile']})", {"bullet": True}),
    ("화면 예시 10건은 결과를 미리 계산해 두어 바로 표시", {"bullet": True})],
    size=12, color=MUTED, margin=0, space_after=4, bullet_color=MUTED)
box(s, 6.75, 1.55, 5.98, 0.62, fill=INDIGO_T, radius=0.1, name="웹 회귀 확인", paras=[
    P(R("웹 경로 회귀 확인  ", bold=True, color=INDIGO), R(f"가상 {N_VIRTUAL}건 판정·근거가 과제6 결과와 일치 "),
      R(reg_txt, bold=True, color=INDIGO))], size=13, anchor="m", margin=(0.2, 0, 0.1, 0))
# 실제 · 시간: 배포 서버(Modal)에서 tools/check_deploy_scenarios.py로 잰 값 (results/app_scenarios_modal.csv, 12/7 새벽)
# 시간은 화면에 찍힌 서버 처리 시간. ✓ 기대대로
# (이미지가 아닌 파일·음수 금액은 처음엔 Gradio 기본 영어 오류가 보여 app.py를 고치고 다시 배포한 뒤 다시 쟀다)
PASS = lambda v: ("✓ " + v, {"color": OK, "bold": True})
wrows = [["시나리오", "기대 결과", "실제 · 시간"],
         ["정상 배달앱 (S01)", ("정상", {"color": OK}), PASS("3.3초")],
         ["금액 차이 (S05, 34,500원)", ("추가 증빙 필요", {"color": MORE}), PASS("3.2초")],
         ["승인번호 없음 (S11)", ("추가 증빙 필요", {"color": MORE}), PASS("1.3초")],
         ["주문확인서 (E20)", ("추가 증빙 필요", {"color": MORE}), PASS("1.4초")],
         ["90도 회전 (E12)", ("정상 (회전 재판독)", {"color": OK}), PASS("9.5초")],
         ["흐린 사진 (E28)", ("담당자 확인", {"color": REVIEW}), PASS("7.0초")],
         ["이미지가 아닌 파일", "오류 안내", PASS("안내")],
         ["승인금액 빈칸·음수", "입력 안내", PASS("안내")],
         ["12MB 큰 사진", "처리 또는 안내", PASS("6.5초")],
         ["같은 이미지 다시 제출", "중복 제출 경고", PASS("경고")]]
table(s, 6.75, 2.35, [2.75, 1.95, 1.28], wrows, row_h=0.395, size=12, align=["l", "l", "c"], name="웹 기능 테스트 표")
text(s, 6.75, 6.74, 5.98, 0.3,
     "시간은 서버 처리 시간 · 한국↔미국 동부 왕복 8~16초(12MB 사진 39초) · Modal 서버에서 측정",
     size=10, color=MUTED, margin=0)

# ====================================================================== 14. 05 한계
s = content_slide("05", "서비스 평가", "한계: 100%는 과대평가, 실제 영수증 검증은 아직 부족",
    "한계를 솔직하게 말씀드리겠습니다.\n"
    "첫째, 평가셋 100%는 과대평가입니다. 평가셋을 보면서 규칙을 고쳤고, 홀드아웃도 코드를 고칠 때 회귀 확인에 써서 완전히 독립적이지 않습니다.\n"
    "둘째, 실제 영수증은 2장뿐이고 처음 결과는 0/5였습니다. 5/5는 그 영수증을 보고 고친 뒤의 결과입니다.\n"
    "셋째, 개선 후에 만든 스트레스셋은 2/6입니다. 특히 X06 현금영수증은 현금영수증 승인번호를 카드 승인번호로 읽어서 '정상'으로 통과시켰습니다.\n"
    "넷째, 코드 검토에서 찾았지만 고치지 않은 규칙 오류가 4건 남아 있습니다.\n"
    "마지막으로 속도입니다. 배포 서버에서는 1장에 1~10초지만, 20분 동안 쓰지 않아 서버가 꺼지면 첫 접속에 수십 초가 더 걸리고, 노트북에서는 13~26초였습니다. "
    "빠른 모드는 실제 사진에서 승인번호를 놓친 적이 있습니다. "
    "그래서 지금 단계에서는 최종 판단이 아니라 담당자의 보조 도구로 써야 합니다.")
_, (fx, fy, fw_, fh) = picture(s, rp("report", "fig7_real_masked.png"), 0.6, 1.6, 3.55, 4.55, name="실제 영수증(가림)")
text(s, 0.6, fy + fh + 0.08, 3.55, 0.6, "실제 법인카드 영수증 2장\n(카드번호·승인번호·대표자 이름·전화번호 가림)",
     size=11, color=MUTED, margin=0, align="c")
lims = [("평가셋 100%는 과대평가", "평가셋을 보면서 규칙을 고침. 홀드아웃도 회귀 재평가에 써서 완전히 독립적이지 않음", INK, CARD),
        ("실제 영수증은 2장뿐", f"첫 결과 {REPORT['real_first']} (모두 담당자 확인). {REPORT['real_after']}는 그 2장을 보고 규칙 2개를 고친 뒤", INK, CARD),
        (f"스트레스셋 {round(M2['stress']['accuracy'] * 6)}/6", "개선 후 제작, 규칙 수정 안 함. X02 처음 보는 표기 · X03 안내문의 '승인취소' · X04 가려진 승인번호", INK, CARD),
        ("X06 현금영수증 → 잘못된 정상", "현금영수증 승인번호를 카드 승인번호로 인식 (v1·v2 모두 통과)", REVIEW, REVIEW_T),
        ("미수정 규칙 오류 4건", "부가세 검산 누락 · 할인 요약 중복 차감 · 음수 금액 부호 소실 · 날짜를 승인번호로 오인", REVIEW, REVIEW_T),
        ("속도 · 빠른 모드", f"서버가 꺼져 있으면 첫 접속 수십 초. 빠른 모드(mobile)는 실제 사진 {REPORT['real_mobile']} (승인번호 놓침)", INK, CARD)]
lw = (12.73 - 4.5 - 0.3) / 2
for i, (h, b, fg, bg) in enumerate(lims):
    x = 4.5 + (i % 2) * (lw + 0.3)
    y = 1.6 + (i // 2) * 1.65
    box(s, x, y, lw, 1.5, fill=bg, radius=0.12, name=f"한계 {i + 1}", paras=[
        P(R(h, size=15, bold=True, color=fg)), P(R(b, size=13, color=INK), space_before=5)],
        margin=0.2, anchor="m", ls=1.05)
text(s, 4.5, 6.55, 8.23, 0.32, "→ 지금 단계에서는 최종 판단이 아니라 담당자의 보조 도구로 사용", size=13, bold=True,
     color=INDIGO, margin=0)

# ====================================================================== 15. 06 개선 방향·사내 적용
s = content_slide("06", "개선 방향 · 사내 적용", "개선 방향과 단계적 사내 도입",
    "개선 방향입니다. 보고서에서 정한 우선순위대로, 먼저 검산과 금액 해석의 빈틈을 막고, 현금 결제를 걸러 X06 같은 잘못된 정상을 없애겠습니다. "
    "서류 종류는 문서 상단에서만 확인해 안내문에 걸리는 문제를 줄입니다. "
    f"LLM은 판정이 아니라 보조 검토로 붙입니다. OCR 글자를 보내 규칙과 다르면 경고만 띄우는 방식으로, 실험에서 규칙이 틀린 {LLM['wrong']}건 중 {len(LLM['caught'])}건을 잡았습니다. "
    "그리고 실제 영수증을 더 모아 독립적으로 검증하고, 카드사 승인 내역과 대조하는 기능을 붙이고 싶습니다. "
    "큰 사진을 줄여서 속도를 높이는 것도 재평가를 거쳐 적용합니다.\n"
    "사내 도입은 단계적으로 합니다. 한 부서에서 한 달 동안 판정을 보조로만 쓰면서 담당자 확인 비율, 처리 시간, 잘못된 정상을 재고, "
    "실제 영수증으로 독립 평가를 한 뒤 규칙을 보완하고, 경비 정산 시스템과 연동해 사내 서버에 설치한 다음 전사로 넓히겠습니다.")
label(s, 0.6, 1.55, 6.3, "AI · 서비스 개선 (보고서 4-3절 우선순위)")
imps = [("검산·금액 해석 보완", "부가세 문구 · 할인 중복 · 음수 부호"),
        ("결제수단 확인", "현금·현금영수증 → 추가 증빙 (X06)"),
        ("서류 종류는 문서 상단에서만", "안내문의 '승인취소'에 걸림 (X03)"),
        ("LLM 보조 검토 (경고만)", f"규칙과 다르면 경고 · 실험에서 오류 {LLM['wrong']}건 중 {len(LLM['caught'])}건"),
        ("가려진 승인번호·날짜 구분", "X04, 날짜를 승인번호로 읽는 오류"),
        ("검출 모델 재선정", "실제 영수증을 더 모아 속도·정확도 비교"),
        ("실제 영수증 독립 검증", "규칙을 고치기 전에 한 번만 평가"),
        ("카드사 승인 내역 대조", "승인번호가 '있는지'만 보는 한계")]
for i, (h, b) in enumerate(imps):
    y = 1.98 + i * 0.52
    circle(s, 0.6, y + 0.04, 0.36, str(i + 1), fill=INDIGO if i < 2 else MUTED, size=12)
    text(s, 1.1, y, 5.8, 0.44, [P(R(h, bold=True), R("  " + b, color=MUTED, size=12))], size=14, anchor="m", margin=0)
text(s, 1.1, 1.98 + 8 * 0.52 + 0.02, 5.8, 0.44, [P(R("+ 속도: ", bold=True, color=INDIGO),
     R("큰 사진을 줄여 처리 (OCR 결과가 바뀌므로 재평가 후)", color=MUTED, size=12))], size=14, anchor="m", margin=0)
label(s, 7.3, 1.55, 5.43, "사내 적용 (단계적 도입)")
road = [("① 파일럿", "1개 부서 · 1개월", "판정은 보조, 최종 판단은 담당자\n측정: 담당자 확인 비율 · 처리 시간 · 잘못된 정상"),
        ("② 독립 평가", "실제 영수증", "규칙을 고치기 전에 평가 → 규칙 보완"),
        ("③ 시스템 연동", "사내 서버 설치", "경비 정산 시스템 · 카드사 승인 내역과 연동"),
        ("④ 전사 확대", "", "파일럿 지표가 기준을 넘으면 확대")]
hs = [1.2, 0.85, 0.85, 0.85]
ys = [1.98]
for hh in hs[:-1]:
    ys.append(ys[-1] + hh + 0.3)
for i, ((h, tag, b), y, hh) in enumerate(zip(road, ys, hs)):
    box(s, 7.3, y, 5.43, hh, fill=INDIGO_T if i == 0 else CARD, radius=0.1, name=f"도입 단계 {i + 1}")
    head = [P(R(h, bold=True, size=15, color=INDIGO if i == 0 else INK))] + ([P(R(tag, size=11, color=MUTED))] if tag else [])
    text(s, 7.5, y, 1.5, hh, head, anchor="m", margin=0)
    text(s, 9.05, y, 3.55, hh, b, size=12, anchor="m", margin=0, ls=1.05)
    if i < 3:
        arrow(s, 8.2, y + hh + 0.02, 8.2, ys[i + 1] - 0.02, color=GRAY_V1, w=1.5)

# ====================================================================== 06 수업에서 배운 AI 기술의 적용 검토
s = content_slide("06", "개선 방향 · 사내 적용", "수업에서 배운 AI 기술: 어디에, 언제 쓸 것인가",
    "수업에서 배운 AI 기술을 이 서비스에 어떻게 쓸 수 있는지 검토했습니다. 지금 버전에는 넣지 않았고, 이유와 도입 시점을 정리했습니다.\n"
    f"LLM은 직접 실험해 봤습니다. 사진을 통째로 맡기면 못 읽는 영수증도 '정상'이 나왔지만, OCR 글자만 보내 규칙과 다를 때 경고하게 하면 "
    f"규칙이 틀린 {LLM['wrong']}건 중 {len(LLM['caught'])}건을 괜한 경고 없이 잡았습니다. 다만 무료 등급은 보낸 내용이 제품 개선에 쓰일 수 있고 하루 한도가 작아서, "
    "지금 버전에는 넣지 않고 입력을 학습에 쓰지 않는 API로 파일럿에서 붙이겠습니다.\n"
    "BAAI의 bge-m3 임베딩 모델은 '결제액'이나 '받을금액' 같은 처음 보는 항목 이름을 '총액'에 연결하는 데 쓸 수 있습니다. "
    "모델 파일이 약 2.3GB로 커서 무료 CPU 서버에 OCR과 함께 올리기는 부담이라, 먼저 개발 단계에서 표기 사전을 넓히는 데 쓰겠습니다.\n"
    "RandomForest는 담당자 확인으로 보낼지 정하는 위험 점수에 쓸 수 있지만, 가상 58건으로 배우면 지금 규칙을 따라 할 뿐이라 "
    "파일럿에서 담당자 처리 결과가 쌓인 뒤에 시도하겠습니다.\n"
    "NetworkX 그래프 분석은 제출자, 가맹점, 카드, 영수증을 이어서 중복 제출이나 분할 결제를 찾는 데 쓸 수 있습니다. "
    "지금 이력에는 제출자와 가맹점 정보가 없어서 정산 시스템과 연동한 뒤에 가능합니다.\n"
    "원칙은 하나입니다. 검산과 금액 비교처럼 일반 프로그램으로 충분한 곳은 규칙으로 두고, AI는 규칙이 못 하는 곳에만 씁니다.")

def tech(name, sub):
    return [P(R(name, bold=True, size=13)), P(R(sub, size=11, color=MUTED, bold=False))]


tg = table(s, 0.6, 1.6, [2.2, 3.6, 3.55, 2.78], [
    ["기술", "이 서비스에서 쓸 곳", "지금 넣지 않은 이유", "도입 시점"],
    [tech("LLM", f"실험함 · {LLM_NAME}"),
     f"OCR 글자를 보고 규칙과 다르면 경고 (실험: 규칙 오류 {LLM['wrong']}건 중 {len(LLM['caught'])}건, 괜한 경고 {LLM['noise']}건)",
     f"사진째 맡기면 못 읽어도 '정상'({len(LG['false_ok'])}건) · 무료 등급은 입력이 제품 개선에 쓰임 · 하루 20번 안팎",
     "파일럿에서, 입력을 학습에 쓰지 않는 API로 경고에만"],
    [tech("BAAI/bge-m3", "문장 임베딩 모델"),
     "'결제액 · 받을금액' 같은 처음 보는 항목 이름을 '총액'에 연결, 서류 종류 구분",
     "모델 파일 약 2.3GB(파라미터 약 5.7억 개) → 무료 CPU 서버에 OCR과 함께 올리기 부담",
     "먼저 개발 단계에서 표기 사전을 넓히는 데 사용"],
    [tech("RandomForest", "결정 트리 앙상블"),
     "'담당자 확인'으로 보낼지 정하는 위험 점수 (총액 신뢰도 · 저신뢰 글자 비율 · 회전 · 금액 차이)",
     f"가상 {N_VIRTUAL}건으로 배우면 지금 규칙을 따라 할 뿐, 판정 근거 설명도 약해짐",
     "파일럿에서 담당자 처리 결과(승인 · 반려)가 쌓인 뒤"],
    [tech("NetworkX", "그래프 분석"),
     "제출자 – 가맹점 – 카드 – 영수증을 이어 중복 제출 · 분할 결제 찾기",
     "지금 이력에는 이미지 지문만 있고 제출자 · 가맹점 정보가 없음",
     "정산 시스템과 연동한 뒤"]],
    row_h=0.95, size=12, align=["l", "l", "l", "l"], name="수업 기술 검토 표")
tg.table.rows[0].height = In(0.42)          # 머리 줄만 낮게
tg.height = In(0.42 + 4 * 0.95)
box(s, 0.6, 6.05, 12.13, 0.5, fill=INK, radius=0.1, name="기술 선택 원칙", paras=[
    P(R("원칙  ", bold=True, size=14, color=WHITE),
      R("일반 프로그램으로 충분한 곳(검산 · 금액 비교)은 규칙으로, AI는 규칙이 못 하는 곳에만 쓴다", size=13, color="D5DAE0"))],
    anchor="m", margin=(0.3, 0, 0.2, 0))

# ====================================================================== 06 개발 과정: AI 코딩 도구와 검증 (12/7)
s = content_slide("06", "개선 방향 · 사내 적용", "AI 코딩 도구로 만들고, 시험과 교차 검토로 확인했습니다",
    "개발 과정에서 AI 코딩 도구를 어떻게 썼는지 정리했습니다. 12주차에 배운 AI 코딩과 웹서비스 배포를 실제로 해 본 셈입니다.\n"
    "기말 프로젝트의 웹 화면, 이력 DB, OCR API, 배포는 Claude Code로 만들고 시험했고, 중요한 변경은 Codex에게 다시 검토를 받았습니다. Codex 검토에서 부가세 규칙 범위와 macro-F1 계산 오류를 찾아 고쳤습니다.\n"
    "대신 정해야 하는 것은 제가 정했습니다. 실제 영수증은 저장소와 제출물에서 빼고 카드번호와 승인번호를 가리기, 커밋과 배포와 push는 매번 확인하고 하기, API 키는 코드에 넣지 않기 같은 원칙입니다.\n"
    "가장 크게 배운 점은 AI가 만든 코드도 실제 화면에서 다시 확인해야 한다는 것입니다. 시험을 모두 통과한 CardCheck 연동이 실제 사이트에서는 'OCR 서버'를 '브라우저 OCR'로 잘못 표시했고, "
    "배포 서버 시험에서는 이미지가 아닌 파일에 영어 기본 오류가 그대로 보였습니다. 둘 다 고쳐서 다시 배포했습니다.")
label(s, 0.6, 1.55, 12.13, "누가 무엇을 했나")
roles2 = [("Claude Code", "코드 작성 · 시험 · 배포", ["Gradio 화면 · Supabase 이력 · OCR API", "Modal · Vercel 배포, 배포 서버 시험"], INDIGO, WHITE),
          ("Codex", "교차 검토", ["부가세 규칙 범위 축소", "macro-F1 계산 수정 · 보고서 검토"], INK, WHITE),
          ("나 (사람)", "기준 · 승인 · 확인", ["실제 영수증 비공개 · 개인정보 가리기", "커밋 · 배포 · push는 매번 승인", "API 키는 코드에 넣지 않음"], CARD, INK)]
rw2 = (12.13 - 2 * 0.3) / 3
for i, (h, sub, items, fill, color) in enumerate(roles2):
    x = 0.6 + i * (rw2 + 0.3)
    box(s, x, 1.95, rw2, 1.75, fill=fill, radius=0.12, name=f"도구 {h}", paras=[
        P(R(h, bold=True, size=16)), P(R(sub, bold=True, size=12, color=INDIGO_L if fill != CARD else INDIGO), space_before=2)]
        + [P(R("· " + it, size=12), space_before=3) for it in items],
        color=color, anchor="m", margin=0.22)
label(s, 0.6, 3.95, 12.13, "시험이 통과해도 실제 화면에서 다시 확인")
table(s, 0.6, 4.35, [2.3, 5.33, 4.5], [
    ["확인 방법", "찾은 문제", "조치"],
    ["실제 사이트에서 사진 올리기", "서버가 읽었는데 첨부 목록에 '브라우저 OCR'로 표시 (저장 때 'server' 값이 버려짐)", "고치고 시험 추가 → 다시 배포"],
    ["배포 서버 시나리오 10개", "이미지가 아닌 파일에 영어 기본 오류와 임시 경로가 그대로 보임", "한국어 안내로 바꿔 다시 배포"],
    ["Codex 교차 검토", "부가세 규칙이 너무 넓게 걸림 · macro-F1 계산 오류", "규칙 범위 축소 · 계산 수정"]],
    row_h=0.5, size=12, name="검증 표")
text(s, 0.6, 6.45, 12.13, 0.35,
     "그 밖의 확인: 웹 경로 회귀 확인(가상 58건 판정·근거가 과제6과 일치 58/58), CardCheck 자동 시험(node tests.js) 통과",
     size=11, color=MUTED, margin=0)

# ====================================================================== 16. 마무리·소감
s = dark_slide(
    "정리하겠습니다. 이 서비스는 담당자의 1차 대조를 자동화하고 근거를 남깁니다. 읽기는 AI가, 판단은 규칙이 하고, 애매하면 사람에게 넘깁니다. "
    "아직 실제 영수증 검증이 부족하기 때문에, 파일럿으로 실제 효과를 재면서 넓혀 가겠습니다.\n"
    + (REFLECTION if REFLECTION else "[TODO: 소감 ─ 직접 작성]") + "\n"
    "서비스 주소와 소스 코드는 화면에 있습니다. 감사합니다. 질문 받겠습니다.")
circle(s, 0.8, 0.55, 0.66, "06", fill=INDIGO, size=16, name="장 번호")
text(s, 1.65, 0.48, 6.0, 0.32, "06  소감 · 마무리", size=12, bold=True, color=INDIGO_L, margin=0)
set_title(s, 1.65, 0.76, 6.0, 0.6, "정리", size=28, color=WHITE)
keys = [("1차 대조를 자동화하고 근거를 남깁니다", "정상 · 추가 증빙 필요 · 담당자 확인 + 검산식 · 이력 · 담당자 처리"),
        ("읽기는 AI, 판단은 규칙", "애매하면 정상으로 통과시키지 않고 사람에게 넘깁니다"),
        ("다음은 실제 영수증 검증", "파일럿에서 자동 분류 비율 · 잘못된 정상을 재고 넓혀 갑니다")]
for i, (h, b) in enumerate(keys):
    y = 1.85 + i * 1.12
    circle(s, 0.8, y + 0.05, 0.52, str(i + 1), fill=INDIGO, size=15)
    text(s, 1.55, y, 5.9, 0.42, h, size=19, bold=True, color=WHITE, margin=0)
    text(s, 1.55, y + 0.45, 5.9, 0.5, b, size=14, color="C3CAD2", margin=0)
if REFLECTION:
    box(s, 7.9, 1.85, 4.83, 3.2, fill="2E3D49", radius=0.12, name="소감", paras=[
        P(R("소감", bold=True, size=15, color=INDIGO_L)), P(R(REFLECTION, size=14, color=WHITE), space_before=6)],
        margin=0.25)
else:
    TODOS.append((len(prs.slides), "소감 (REFLECTION) ─ 직접 작성"))
    box(s, 7.9, 1.85, 4.83, 3.2, fill="2E3D49", line="7C8792", dash=True, radius=0.12, name="소감 자리표시", paras=[
        P(R("TODO: 소감 (직접 작성)", bold=True, size=16, color="E3E6EA")),
        P(R("소재 예", size=12, color="AEB6BF"), space_before=10),
        P(R("과제5의 12/12가 새 평가셋에서는 46%", size=13, color="C3CAD2"), bullet=True, space_before=4),
        P(R("실제 영수증 첫 결과 0/5", size=13, color="C3CAD2"), bullet=True, space_before=2),
        P(R("다른 AI 도구로 교차 검토한 경험", size=13, color="C3CAD2"), bullet=True, space_before=2)],
        margin=0.28, bullet_color="AEB6BF")
box(s, 0.8, 5.45, 11.93, 1.3, fill="2E3D49", radius=0.12, name="주소 상자")
text(s, 1.1, 5.55, 7.6, 1.1, [
    P(R("서비스  ", size=13, color="AEB6BF"), R(URL_TEXT, size=15, bold=True, color=WHITE, font=MONO if URL_READY else FONT)),
    P(R("소스 코드  ", size=13, color="AEB6BF"), R(GITHUB, size=15, bold=True, color=WHITE, font=MONO), space_before=6)],
    anchor="m", margin=0)
text(s, 8.8, 5.55, 3.7, 1.1, [P(R("감사합니다", size=24, bold=True, color=WHITE)),
                               P(R("질문 받겠습니다", size=14, color=INDIGO_L))], align="r", anchor="m", margin=0)

# ====================================================================== 쪽 번호·바닥글 (내용 슬라이드)
N = len(prs.slides)
for i, sl in enumerate(prs.slides, start=1):
    if i in (1, N):
        continue
    text(sl, 0.6, 7.03, 6.0, 0.3, "영수증 증빙 점검 서비스 · 기말 발표", size=10, color="8A949E", margin=0, name="바닥글")
    text(sl, 11.73, 7.03, 1.0, 0.3, f"{i} / {N}", size=10, color="8A949E", align="r", margin=0, name="쪽 번호")

os.makedirs(OUT_DIR, exist_ok=True)
prs.save(OUT)

# ====================================================================== 요약 출력
print(f"저장: {os.path.relpath(OUT, ROOT)}  ({N}장)")
for i, sl in enumerate(prs.slides, start=1):
    print(f"  {i:2d}. {sl.shapes.title.text_frame.text}")
print("TODO:")
for n, d in TODOS:
    print(f"  - [{n}장] {d}")
