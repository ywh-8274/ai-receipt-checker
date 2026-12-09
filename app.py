"""
영수증 증빙 점검 웹서비스 (기말 프로젝트) ─ Gradio 화면

main.py(v2, 과제6)의 OCR·판정 코드를 그대로 불러 쓴다. 규칙은 바꾸지 않았으므로
과제6 평가 결과(results/v2/)와 같은 판정이 나온다 (tools/check_app_regression.py로 확인).

실행 : python app.py   →  http://127.0.0.1:7860
배포 : modal deploy modal_app.py  →  Modal 웹 주소 (방법은 README의 배포 부분 참고)

점검 이력 (선택): SUPABASE_URL, SUPABASE_KEY 환경변수가 있으면 [점검하기] 결과를 Supabase에 저장하고
  '점검 이력' 탭에서 판정별 통계, 담당자 확인 대기 목록, 담당자 처리(승인·반려·추가 증빙 요청)를 다룬다 (db.py).

개인정보
  - 업로드한 이미지는 저장하지 않는다. 판독한 글자를 서버 로그에 찍지 않는다(main.process()를 쓰지 않는 이유).
  - DB에도 이미지·파일 이름·OCR 전체 글자는 넣지 않고, 승인번호는 끝 2자리만 남겨 가린다.
  - Gradio 임시 폴더의 업로드 파일은 1시간 뒤 지운다(delete_cache).
  - 예시는 직접 만든 가상 영수증만 쓴다.
"""
import hashlib
import html
import os
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if os.path.isdir(os.path.join(ROOT, ".runtime")):   # Windows 로컬: 모델 캐시 권한 문제 우회 (evaluate.py와 같음)
    os.environ["USERPROFILE"] = os.path.join(ROOT, ".runtime")
    os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")   # 모델이 이미 있으면 접속 확인 생략
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import gradio as gr          # noqa: E402
from PIL import Image, ImageOps   # noqa: E402

import db                    # noqa: E402  (점검 이력, Supabase)
import main as checker       # noqa: E402  (v2 판정 코드)

ON_SPACES = bool(os.environ.get("SPACE_ID"))

# 공개 시연은 담당자 처리 저장을 기본 차단한다. 인증·접근 통제가 있는 환경에서만 명시적으로 켠다.
ALLOW_REVIEW_WRITES = os.environ.get("RECEIPT_ALLOW_REVIEW_WRITES", "0") == "1"
REVIEW_READ_ONLY_MSG = "공개 시연에서는 처리 저장을 사용할 수 없습니다. 담당자 인증·권한 검사가 있는 환경에서만 허용하세요."

# ------------------------------------------------------------------ 1. OCR 엔진 (검출 모델별로 한 번만 로딩)
_ENGINES = {}
_OCR_LOCK = threading.Lock()   # 웹 화면과 CardCheck API(api.py)가 같은 엔진을 쓰므로 한 번에 한 장씩 읽는다


def get_engine(det):
    """det = 'server'(기본, 과제6 평가 설정) 또는 'mobile'(빠른 모드)."""
    if det not in _ENGINES:
        prev = checker.DET
        checker.DET = det   # main.load_engine()은 모듈 변수 DET로 검출 모델을 고름
        try:
            t0 = time.time()
            _ENGINES[det] = checker.load_engine("paddle")
            print(f"[app] OCR 모델 로딩 ({det}) {time.time() - t0:.1f}초", flush=True)
        finally:
            checker.DET = prev
    return _ENGINES[det]


def inspect_receipt(image_path, approved, det="server"):
    """영수증 1장 판정 (화면과 회귀 확인 스크립트가 함께 사용). 판정은 evaluate.py와 같은 analyze()로 한다."""
    with _OCR_LOCK:
        run = get_engine(det)
        t0 = time.time()
        items = run(image_path)                   # ← AI 모델 추론
        sec = time.time() - t0
        angle = run.last_angle                    # 엔진에 남는 값이라 잠금 안에서 읽는다
    verdict, reasons, fields, check = checker.analyze(items, approved, checker.CONF_THRESHOLD)
    return {"verdict": verdict, "reasons": reasons, "fields": fields, "check": check,
            "items": items, "lines": checker.group_lines(items), "angle": angle,
            "sec": sec, "det": det, "low_share": checker.ocr_quality(items)}


# ------------------------------------------------------------------ 2. 화면 출력 만들기
VERDICT_STYLE = {
    "정상": ("#1a7f37", "#e8f5ec", "승인 내역과 증빙이 일치합니다. 승인 처리할 수 있습니다."),
    "추가 증빙 필요": ("#b35900", "#fff3e0", "이 영수증만으로는 증빙이 부족합니다. 제출자에게 카드 매출전표 등 추가 증빙을 요청하세요."),
    "담당자 확인": ("#c62828", "#fdecea", "자동으로 판단하기 어렵습니다. 담당자가 원본을 직접 확인하세요."),
}


def verdict_html(verdict):
    fg, bg, msg = VERDICT_STYLE[verdict]
    return (f'<div style="border:2px solid {fg};background:{bg};border-radius:10px;padding:14px 18px">'
            f'<div style="font-size:0.9em;color:#555">판정</div>'
            f'<div style="font-size:1.8em;font-weight:700;color:{fg}">{html.escape(verdict)}</div>'
            f'<div style="margin-top:4px;color:#333">{html.escape(msg)}</div></div>')


def amount_cell(a):
    value, conf, raw, ok = a
    return (f"{value:,}원" if ok else f"'{raw}' (금액 형식 아님)"), f"{conf:.2f}"


def fields_rows(fields, approved):
    rows = [["카드 승인금액 (입력)", f"{approved:,}원", ""],
            ["승인번호", fields.get("승인번호") or "찾지 못함", ""]]
    for key, label in [("총액", "총액"), ("공급가액", "공급가액"), ("부가세", "부가세"),
                       ("기본금액", "주문금액·음식값"), ("배달비", "배달비")]:
        if fields.get(key):
            rows.append([label, *amount_cell(fields[key])])
    for a in fields.get("할인") or []:
        rows.append(["할인·포인트", *amount_cell(a)])
    if fields.get("할인요약"):
        rows.append(["할인 합계줄", *amount_cell(fields["할인요약"])])
    return rows


def box_image(image_path, items, angle):
    """글자 박스 그림 (신뢰도 기준 이상 초록, 미만 빨강). main.draw_boxes()가 파일로 저장하므로 임시 파일을 거친다."""
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        checker.draw_boxes(image_path, items, tmp, checker.CONF_THRESHOLD, angle)
        with Image.open(tmp) as im:
            return im.copy()
    finally:
        os.remove(tmp)


def image_sha1(path):
    """이미지 지문: 파일 바이트가 아니라 픽셀로 계산한다. 화면에 올린 이미지는 Gradio가 PNG로 다시 저장하므로,
    같은 영수증을 다시 올렸을 때(중복 제출) 같은 지문이 나오게 하기 위함."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        h = hashlib.sha1(f"{im.width}x{im.height}".encode())
        h.update(im.tobytes())
    return h.hexdigest()


def save_history(image_path, approved, r, source=None):
    """점검 결과를 DB에 저장하고 화면에 붙일 한 줄을 돌려준다. DB가 없거나 실패해도 점검 결과는 그대로 보여 준다.
    source: 웹 화면은 비워 두면 예시/직접 올림으로 정하고, CardCheck API(api.py)는 "cardcheck"를 넘긴다."""
    if not db.enabled():
        return ""
    tot = r["fields"].get("총액")
    sha = image_sha1(image_path)
    rec = {"source": source or ("example" if sha in EXAMPLE_SHA1 else "upload"), "image_sha1": sha,
           "approved_amount": approved, "total_amount": tot[0] if tot and tot[3] else None,
           "total_conf": round(tot[1], 4) if tot else None, "approval_found": bool(r["fields"].get("승인번호")),
           "verdict": r["verdict"], "reasons": r["reasons"], "det": r["det"], "sec": round(r["sec"], 2),
           "angle": r["angle"], "low_conf_share": round(r["low_share"], 4)}
    try:
        new_id, prev = db.save_check(rec)
    except Exception as e:
        print(f"[app] 이력 저장 실패: {type(e).__name__}", flush=True)
        return "\n\n이력 저장 실패 (DB 연결 확인 필요)"
    msg = f"\n\n점검 이력 **#{new_id}**로 저장"
    if prev:
        p = prev[0]
        msg += (f"\n\n⚠️ **같은 이미지가 이전에 {len(prev)}번 점검됨** (최근 #{p['id']}, {db.kst(p['created_at'])}, "
                f"{p['verdict']}, 승인금액 {p['approved_amount']:,}원) → 중복 제출인지 확인하세요.")
    return msg


def check_ui(image_path, approved, fast, save=False):
    if not image_path:
        raise gr.Error("영수증 이미지를 올려 주세요.")
    if approved is None or approved <= 0:
        raise gr.Error(BAD_AMOUNT_MSG)
    approved = int(approved)
    try:
        r = inspect_receipt(image_path, approved, "mobile" if fast else "server")
    except Exception as e:   # 손상된 파일 등
        print(f"[app] 판독 실패: {type(e).__name__}", flush=True)   # 내용은 로그에 남기지 않음
        raise gr.Error(BAD_IMAGE_MSG)

    reasons_md = "**판정 근거**\n\n" + "\n".join(f"- {html.escape(x)}" for x in r["reasons"])
    meta_md = (f"처리 시간 **{r['sec']:.1f}초** · 검출 모델 `{r['det']}` · 방향 보정 {r['angle']}도 · "
               f"글자 조각 {len(r['items'])}개 · 신뢰도 {checker.LOW_CONF} 미만 조각 {r['low_share']:.0%}"
               f" (30% 넘으면 담당자 확인)")
    if save:
        meta_md += save_history(image_path, approved, r)
    lines = [[i + 1, "   ".join(f"{t} ({s:.2f})" for t, s, _ in line)] for i, line in enumerate(r["lines"])]
    return (verdict_html(r["verdict"]), reasons_md, meta_md, fields_rows(r["fields"], approved),
            box_image(image_path, r["items"], r["angle"]), lines)


def check_and_save(image_path, approved, fast):
    """[점검하기] 버튼: 점검 후 이력 저장. (예시 결과 미리 계산에는 check_ui를 써서 DB에 넣지 않음)"""
    return check_ui(image_path, approved, fast, save=True)


# ------------------------------------------------------------------ 2-1. 점검 이력 탭 (Supabase)
HIST_HEADERS = ["번호", "시각", "경로", "판정", "승인금액", "판독 총액", "처리 상태", "근거", "담당자 메모"]
SOURCE_LABEL = {"upload": "웹 업로드", "example": "웹 예시", "cardcheck": "CardCheck"}
DB_OFF_MSG = ("DB가 연결되지 않았습니다. `SUPABASE_URL`, `SUPABASE_KEY` 환경변수를 설정하면 점검 이력이 저장됩니다 "
              "(테이블: `tools/supabase_schema.sql`).")


def load_history(filter_name):
    if not db.enabled():
        return DB_OFF_MSG, []
    try:
        s = db.stats()
        rows = db.recent(filter_name)
    except Exception as e:
        print(f"[app] 이력 조회 실패: {type(e).__name__}", flush=True)
        return "이력을 불러오지 못했습니다 (DB 연결 확인 필요).", []
    n = s["n"]
    bv = s["by_verdict"]
    auto = (bv.get("정상", 0) + bv.get("추가 증빙 필요", 0)) / n if n else 0
    stats_md = (f"전체 **{n}건** · 정상 {bv.get('정상', 0)} · 추가 증빙 필요 {bv.get('추가 증빙 필요', 0)} · "
                f"담당자 확인 {bv.get('담당자 확인', 0)} · 자동 분류 비율 **{auto:.0%}** · "
                f"확인 대기 **{s['waiting']}건** · 평균 처리 시간 {s['avg_sec']:.1f}초")
    table = [[x["id"], db.kst(x["created_at"]), SOURCE_LABEL.get(x["source"], x["source"]), x["verdict"], f"{x['approved_amount']:,}",
              f"{x['total_amount']:,}" if x["total_amount"] is not None else "-", x["review_status"],
              x["reasons"], x["review_memo"] or ""] for x in rows]
    return stats_md, table


def pick_row(evt: gr.SelectData):
    """이력 표에서 줄을 누르면 담당자 처리 칸에 번호를 채운다."""
    try:
        return int(evt.row_value[0])
    except (TypeError, ValueError, IndexError):
        return None


def save_review(row_id, status, memo, filter_name):
    # 버튼 비활성화만으로는 API 직접 호출을 막지 못하므로 서버에서도 검사한다.
    if not ALLOW_REVIEW_WRITES:
        raise gr.Error(REVIEW_READ_ONLY_MSG)
    if not db.enabled():
        return DB_OFF_MSG, *load_history(filter_name)
    if not row_id or not status:
        raise gr.Error("이력 번호와 처리 결과를 고르세요.")
    try:
        done = db.update_status(int(row_id), status, memo)
    except Exception as e:
        print(f"[app] 처리 저장 실패: {type(e).__name__}", flush=True)
        raise gr.Error("처리 결과를 저장하지 못했습니다.")
    msg = f"#{int(row_id)} → **{status}** 저장" if done else f"#{int(row_id)} 이력을 찾지 못했습니다."
    return msg, *load_history(filter_name)


# ------------------------------------------------------------------ 3. 화면 구성
EXAMPLES = [   # 모두 직접 만든 가상 영수증 (정답은 samples*.csv)
    ("data/S01_delivery_app.png", 35500, "배달앱 영수증 · 음식값+배달비−할인 검산 → 정상"),
    ("data/S05_card_slip_app.png", 33000, "카드 매출전표 · 공급가액+부가세 검산 → 정상"),
    ("data/S05_card_slip_app.png", 34500, "같은 전표, 승인금액 34,500원 → 추가 증빙 필요(차액)"),
    ("data/S11_paper_simple_no_approval.jpg", 12000, "승인번호 없는 간이영수증 → 추가 증빙 필요"),
    ("data_eval/E20_kiosk_order.png", 18000, "주문확인서('주문승인번호' 있음) → 추가 증빙 필요"),
    ("data_eval/E21_slip_cancel.png", 33000, "승인취소 전표 → 추가 증빙 필요"),
    ("data_eval/E03_paper_rot7.jpg", 27000, "7도 기울어진 종이 영수증 → 정상(기울기 보정)"),
    ("data_eval/E12_slip_rot90.png", 33000, "90도 돌아간 매출전표 → 정상(회전 재판독, 오래 걸림)"),
    ("data_eval/E25_slip_usd.png", 61200, "외화(USD) 결제 전표 → 담당자 확인"),
    ("data_eval/E28_paper_blur_heavy.jpg", 27000, "심하게 흔들린 사진 → 담당자 확인"),
]


EXAMPLE_SHA1 = {image_sha1(p) for p, _, _ in EXAMPLES}   # 이력의 source를 'example'로 표시하는 데 사용

INTRO = """
# 영수증 증빙 점검
법인카드 영수증 사진과 **카드 승인금액**을 넣으면, AI 모델(PaddleOCR)이 영수증 글자를 읽고
규칙 엔진이 승인번호·검산·금액을 확인해 **정상 / 추가 증빙 필요 / 담당자 확인**으로 나눕니다.
"""

NOTICE = """
> **시연용 서비스입니다.** 아래 예시(직접 만든 가상 영수증)를 눌러 보세요.
> 카드번호·승인번호가 있는 **실제 영수증은 올리지 마세요.** 올린 이미지는 저장하지 않으며 서버 임시 폴더에서 1시간 안에 지워집니다.
> 무료 CPU 서버라 1장에 수십 초 걸릴 수 있습니다(예시는 결과를 미리 계산해 두어 바로 나옵니다).
"""

RULES_MD = """
판정은 아래 순서로 확인하고, 처음 걸리는 규칙에서 멈춥니다. 애매하면 **정상으로 통과시키지 않고** 사람에게 넘기는 쪽으로 설계했습니다.

| 순서 | 확인 내용 | 판정 |
|---|---|---|
| 1 | 판독 품질: 신뢰도 0.80 미만 글자 조각이 30% 초과 (흐림·저해상도) | 담당자 확인 |
| 2 | 결제 증빙이 아닌 서류 (주문확인서·견적서 등) / 취소 전표 | 추가 증빙 필요 |
| 3 | 외화 표기 (USD 등) | 담당자 확인 |
| 4 | 승인번호 없음 (총액·승인번호가 모두 없고 금액 일부만 보이면 잘린 이미지로 보고 담당자 확인) | 추가 증빙 필요 |
| 5 | 총액 없음 / 금액 형식 오류 / 총액 신뢰도 0.85 미만 | 담당자 확인 |
| 6 | 검산 불일치 (공급가액+부가세, 또는 주문금액+배달비−할인 ≠ 총액) | 담당자 확인 |
| 7 | 총액 = 승인금액이면 정상, 다르면 차액과 함께 | 정상 / 추가 증빙 필요 |

검산에 필요한 항목이 갖춰지면 검산합니다. 필요한 항목이 갖춰지지 않으면 검산을 생략하고 승인번호·총액으로 판단하므로, 정상 판정이 항상 검산 완료를 뜻하지는 않습니다.
"""

EVAL_MD = """
과제6 평가 결과 (직접 만든 가상 영수증 58건, 검출 모델 server). 자세한 내용은 저장소의 `report/과제6_보고서.md`.

| 세트 | 건수 | 개선 전(v1) | 현재(v2) |
|---|---|---|---|
| 기존 샘플 | 14 | 100% | 100% |
| 평가셋 (오류 분석·개선용) | 28 | 46% | 100% |
| 홀드아웃 (회귀 재평가 포함) | 10 | 50% | 100% |
| 스트레스 (개선 후 제작, 규칙 수정 안 함) | 6 | 33% | 33% |
| **잘못된 정상** (정상이 아닌데 정상으로 판정) | 58 | 5건 | 1건 |

- 평가셋은 보면서 규칙을 고쳤으므로 100%는 과대평가입니다. 실제 법인카드 영수증 2장(변형 포함 5건)은 처음 0/5였고(모두 담당자 확인으로 넘김), 원인 2가지를 고친 뒤 5/5입니다.
- 알려진 한계: 현금영수증을 정상으로 통과(X06), 안내문의 '승인취소'에 걸림(X03), 처음 보는 표기('결제액', '승인'), 가려진 승인번호.
"""

CSS = """
#verdict {min-height: 120px}
"""


def build_ui():
    with gr.Blocks(title="영수증 증빙 점검", delete_cache=(1800, 3600)) as demo:
        gr.Markdown(INTRO)
        with gr.Tab("영수증 점검", elem_id="tab-check"):
            check_tab()
        with gr.Tab("점검 이력", elem_id="tab-history") as hist_tab:
            flt, stats_md, hist = history_tab()
        hist_tab.select(load_history, flt, [stats_md, hist])
    return demo


HISTORY_INTRO = """
[점검하기]와 CardCheck(API)에서 점검한 결과가 DB(Supabase)에 쌓입니다(경로 칸으로 구분). **담당자 확인**으로 판정된 건은 '확인 대기'로 들어오고,
담당자 처리 저장은 기본적으로 차단되어 있습니다. **현재는 로그인·역할 구분이 없어 이력 조회는 공개됩니다.**
가상 데이터 시연에만 사용하고, 실제 업무에서는 조회·저장 모두 인증·권한 검사를 먼저 적용해야 합니다.
이미지와 OCR 전체 글자는 DB에 저장하지 않고, 승인번호는 끝 2자리만 남깁니다.
"""


def history_tab():
    gr.Markdown(HISTORY_INTRO)
    with gr.Row():
        flt = gr.Dropdown(["전체", "확인 대기", "정상", "추가 증빙 필요", "담당자 확인"], value="전체", label="보기",
                          scale=2, elem_id="hist-filter")
        refresh = gr.Button("새로고침", scale=1, elem_id="hist-refresh")
    stats_md = gr.Markdown(elem_id="hist-stats")
    hist = gr.Dataframe(headers=HIST_HEADERS, interactive=False, wrap=True, max_height=480, elem_id="hist-table")
    gr.Markdown("#### 담당자 처리 — 표에서 줄을 누르면 번호가 채워집니다")
    if not ALLOW_REVIEW_WRITES:
        gr.Markdown("**담당자 처리 저장 차단:** 공개 시연에서는 처리 결과를 저장할 수 없습니다.")
    with gr.Row():
        rid = gr.Number(label="이력 번호", precision=0, scale=1, elem_id="review-id")
        status = gr.Radio(["승인", "반려", "추가 증빙 요청"], label="처리 결과", scale=2, elem_id="review-status")
        memo = gr.Textbox(label="메모", placeholder="예: 원본 확인, 총액 33,000원 맞음", scale=3, elem_id="review-memo")
    save = gr.Button("처리 저장", variant="primary", elem_id="review-save", interactive=ALLOW_REVIEW_WRITES)
    done = gr.Markdown(elem_id="review-result")
    refresh.click(load_history, flt, [stats_md, hist])
    flt.change(load_history, flt, [stats_md, hist])
    hist.select(pick_row, None, rid)
    save.click(save_review, [rid, status, memo, flt], [done, stats_md, hist])
    return flt, stats_md, hist


BAD_IMAGE_MSG = "이미지를 읽지 못했습니다. PNG·JPG 영수증 이미지인지 확인해 주세요."
BAD_AMOUNT_MSG = "카드 승인금액을 1원 이상으로 입력해 주세요."


class ReceiptImage(gr.Image):
    """이미지가 아닌 파일이면 Gradio 기본 오류(임시 경로가 보이는 영어 문구) 대신 안내 문구를 띄운다.
    Gradio는 입력 전처리에서 gr.Error가 나면 그 문구를 그대로 보여 준다."""

    # 이 표시가 없으면 Gradio가 화면 부품 이름을 'receiptimage'로 보내서, 브라우저가 없는 사용자 정의 부품을
    # 찾다가 404가 나고 사진 칸이 '로딩 중'에 멈춘다. 표시가 있으면 부모(gr.Image) 화면을 그대로 쓴다.
    is_template = True

    def preprocess(self, payload):
        try:
            return super().preprocess(payload)
        except gr.Error:
            raise
        except Exception as e:
            print(f"[app] 이미지 전처리 실패: {type(e).__name__}", flush=True)   # 파일 내용·경로는 로그에 남기지 않음
            raise gr.Error(BAD_IMAGE_MSG) from None


class AmountNumber(gr.Number):
    """음수처럼 최솟값을 어긴 금액도 빈칸과 같은 한국어 안내를 띄운다 (Gradio 기본은 영어 문구)."""

    is_template = True   # 부모(gr.Number) 화면을 그대로 쓰게 한다 (ReceiptImage 설명 참고)

    def preprocess(self, payload):
        try:
            return super().preprocess(payload)
        except gr.Error:
            raise gr.Error(BAD_AMOUNT_MSG) from None


def check_tab():
    gr.Markdown(NOTICE)
    with gr.Row():
        with gr.Column(scale=5):
            img = ReceiptImage(label="영수증 이미지 (PNG·JPG)", type="filepath", format="png", image_mode="RGB",
                               sources=["upload", "clipboard"], height=420, elem_id="receipt-image")
            amount = AmountNumber(label="카드 승인금액 (원)", precision=0, minimum=0, elem_id="approved")
            fast = gr.Checkbox(label="빠른 모드: 가벼운 검출 모델 (약 3.6배 빠름, 실제 사진에서 승인번호를 놓친 사례 있음)",
                               value=False, elem_id="fast-mode")
            btn = gr.Button("점검하기", variant="primary", elem_id="run-btn")
        with gr.Column(scale=6):
            verdict = gr.HTML(elem_id="verdict")
            reasons = gr.Markdown(label="판정 근거", elem_id="reasons")
            meta = gr.Markdown(elem_id="meta")
            table = gr.Dataframe(headers=["항목", "판독값", "신뢰도"], label="영수증에서 읽은 항목",
                                 interactive=False, wrap=True, elem_id="fields")
    with gr.Row():
        boxes = gr.Image(label="AI가 찾은 글자 위치 (초록: 신뢰도 0.85 이상, 빨강: 미만)", type="pil", format="png",
                         interactive=False, height=520, elem_id="boxes")
        ocr = gr.Dataframe(headers=["줄", "판독한 글자 (신뢰도)"], label="OCR 판독 결과 (줄 단위)",
                           interactive=False, wrap=True, max_height=520, elem_id="ocr-lines")
    outputs = [verdict, reasons, meta, table, boxes, ocr]
    gr.Examples(
        examples=[[p, a, False] for p, a, _ in EXAMPLES],
        example_labels=[lab for _, _, lab in EXAMPLES],
        inputs=[img, amount, fast], outputs=outputs, fn=check_ui,
        cache_examples=True,
        # 배포 서버에서는 시작할 때 미리 계산(발표 중 바로 표시), 로컬 개발에서는 처음 누를 때 계산
        cache_mode=os.environ.get("CACHE_MODE", "eager" if ON_SPACES else "lazy"),
        label="예시 영수증 (가상) — 누르면 바로 점검합니다", examples_per_page=10)
    with gr.Accordion("판정 기준", open=False):
        gr.Markdown(RULES_MD)
    with gr.Accordion("평가 결과와 한계", open=False):
        gr.Markdown(EVAL_MD)
    btn.click(check_and_save, [img, amount, fast], outputs, api_name="check")


if __name__ == "__main__":
    get_engine("server")   # 첫 요청 전에 모델을 불러 둠
    build_ui().queue(default_concurrency_limit=1, max_size=20).launch(
        max_file_size="15mb", css=CSS, theme=gr.themes.Soft(), footer_links=["gradio"])
