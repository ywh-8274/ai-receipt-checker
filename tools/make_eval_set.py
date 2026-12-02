# 과제6 평가용 가상 영수증 생성기
#  - E 세트(평가·오류 분석용 28건): 기존 이미지 열화(흐림·저해상도·회전·압축·어두움·원근) + 새 양식 + 함정 사례
#  - H 세트(홀드아웃 10건): 개선(v2) 작업이 끝날 때까지 실행하지 않는 별도 검증용. 값·시드·양식을 E와 다르게 만듦
# 실제 영수증이 아니며 상호·번호·이름은 모두 가상 값이다.
# 실행: python tools/make_eval_set.py   (C:\ai_receipt 에서)
import csv
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data")
OUT_E = os.path.join(ROOT, "data_eval")
OUT_H = os.path.join(ROOT, "data_holdout")
FONT = "C:/Windows/Fonts/NanumGothic.ttf"
FONT_B = "C:/Windows/Fonts/NanumGothicBold.ttf"
APP = "C:/Windows/Fonts/malgun.ttf"
APP_B = "C:/Windows/Fonts/malgunbd.ttf"
WM = "※ 과제 시연용 가상 영수증입니다"
HEADER = ["sample_id", "image_file", "approved_amount", "expected_result", "expected_total",
          "category", "receipt_type", "description"]


def F(size, bold=False, app=False):
    if app:
        return ImageFont.truetype(APP_B if bold else APP, size)
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def tw(d, s, f):
    b = d.textbbox((0, 0), s, font=f)
    return b[2] - b[0]


def right(d, xr, y, s, f, fill):
    d.text((xr - tw(d, s, f), y), s, font=f, fill=fill)


def center(d, xc, y, s, f, fill):
    d.text((xc - tw(d, s, f) / 2, y), s, font=f, fill=fill)


# ------------------------------------------------------------------ 열화(사진 품질 저하)
def blur(im, r):
    return im.filter(ImageFilter.GaussianBlur(r))


def lowres(im, k):
    w, h = im.size
    return im.resize((max(1, int(w * k)), max(1, int(h * k))), Image.BILINEAR)


def rotate(im, deg):
    return im.convert("RGB").rotate(deg, expand=True, fillcolor=(118, 92, 70), resample=Image.BICUBIC)


def jpeg(im, q, path):
    im.convert("RGB").save(path, quality=q)


def dark(im, gain=0.45, contrast=0.55):
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    a = (a - 128) * contrast + 128
    return Image.fromarray(np.clip(a * gain, 0, 255).astype(np.uint8))


def perspective(im, s=0.08):
    a = np.asarray(im.convert("RGB"))
    h, w = a.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[w * s, h * s * 0.5], [w * (1 - s * 0.3), 0], [w, h], [0, h * (1 - s * 0.4)]])
    M = cv2.getPerspectiveTransform(src, dst)
    return Image.fromarray(cv2.warpPerspective(a, M, (w, h), borderValue=(118, 92, 70)))


def smudge(im, box, strength=0.85, seed=0):
    """box 영역의 글씨를 감열지가 바랜 것처럼 거의 지운다 (총액이 안 보이는 영수증)."""
    rng = np.random.default_rng(seed)
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    x1, y1, x2, y2 = box
    reg = a[y1:y2, x1:x2]
    reg = reg + (245 - reg) * strength
    reg += rng.normal(0, 6, reg.shape)
    a[y1:y2, x1:x2] = reg
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def photo_of_paper(rec, seed=0):
    """종이 영수증 사진 느낌 (기존 make_samples.py와 같은 방식)."""
    rng = np.random.default_rng(seed)
    r = np.array(rec).astype(np.float32)
    h, w = r.shape[:2]
    fade = np.clip(1 + rng.normal(0, 0.05, w).cumsum() * 0.01, 0.85, 1.15)
    ink = r < 200
    r[ink] = np.clip(r[ink] * fade[np.where(ink)[1]] + 25, 0, 255)
    r = cv2.GaussianBlur(r, (3, 3), 0.7)
    for fy in [int(h * 0.35), int(h * 0.7)]:
        band = np.exp(-((np.arange(h) - fy) ** 2) / (2 * 6.0 ** 2))[:, None, None]
        r = r * (1 - 0.10 * band)
    pad = 140
    Hb, Wb = h + 2 * pad, w + 2 * pad
    bg = np.zeros((Hb, Wb, 3), np.float32)
    bg[:] = (118, 92, 70)
    bg += cv2.GaussianBlur(rng.normal(0, 14, (Hb, Wb)).astype(np.float32), (1, 41), 0)[:, :, None]
    sh = np.zeros((Hb, Wb), np.float32)
    sh[pad + 14:pad + h + 14, pad + 12:pad + w + 12] = 1
    sh = cv2.GaussianBlur(sh, (0, 0), 14)
    bg *= (1 - 0.45 * sh)[:, :, None]
    bg[pad:pad + h, pad:pad + w] = r
    yy, xx = np.mgrid[0:Hb, 0:Wb]
    bg *= (1.05 - 0.30 * ((xx / Wb) * 0.4 + (yy / Hb) * 0.6))[:, :, None]
    bg += rng.normal(0, 5, bg.shape)
    return Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8)), pad


# ------------------------------------------------------------------ 종이 영수증 그리기
def paper(lines, width=620):
    """lines: (종류, 값...) 목록. 반환: (이미지, {표시이름: 해당 줄의 y})"""
    f, fb = F(26), F(30, True)
    H = 60 + sum(30 if t == "sep" else 52 for t, *_ in lines) + 60
    im = Image.new("RGB", (width, H), (250, 249, 244))
    d = ImageDraw.Draw(im)
    ink = (55, 55, 60)
    L, R = 34, width - 34
    y, marks = 50, {}
    for t, *v in lines:
        if t == "sep":
            d.text((L, y - 14), "-" * int((R - L) / tw(d, "-", F(22))), font=F(22), fill=ink)
            y += 30
            continue
        marks[v[0]] = y
        if t == "c":
            center(d, width / 2, y, v[0], fb if len(v) > 1 else f, ink)
        elif t == "l":
            d.text((L, y), v[0], font=f, fill=ink)
        elif t == "kv":
            d.text((L, y), v[0], font=f, fill=ink); right(d, R, y, v[1], f, ink)
        elif t == "kvb":
            d.text((L, y), v[0], font=fb, fill=ink); right(d, R, y, v[1], fb, ink)
        elif t == "item":
            d.text((L, y), v[0], font=f, fill=ink)
            right(d, R - 190, y, v[1], f, ink); right(d, R, y, v[2], f, ink)
        y += 52
    return im, marks


def head(shop, biz, date):
    return [("c", shop, "b"), ("l", f"사업자 {biz}"), ("l", "서울 가상구 시연로 12"), ("l", date), ("sep",)]


# ------------------------------------------------------------------ 앱 캡처형 영수증
def app_receipt(rows, summ, total, approval_line, title="영수증", shop="시연반점", extra=None):
    W = 1080
    H = 1500 + 85 * len(summ) + 100 * len(rows)
    im = Image.new("RGB", (W, H), (110, 110, 110))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 200], fill="white")
    center(d, W / 2, 95, "시연배달", F(60, True, True), (40, 150, 210))
    L, R = 72, 1008
    d.rounded_rectangle([L, 260, R, H - 120], 28, fill="white")
    center(d, W / 2, 290, title, F(56, True, True), (30, 30, 30))
    center(d, W / 2, 420, shop, F(64, True, True), (30, 30, 30))
    center(d, W / 2, 530, "주문번호: SIMB771", F(44, True, True), (30, 30, 30))
    center(d, W / 2, 600, "2026-11-27 19:02", F(40, app=True), (30, 30, 30))
    xl, xr, f = 145, 935, F(44, app=True)
    y = 710
    for n, p in rows:
        d.text((xl, y), n, font=f, fill=(40, 40, 40)); right(d, xr, y, p, f, (40, 40, 40)); y += 100
    d.line([xl, y, xr, y], fill=(220, 220, 220), width=3); y += 45
    for n, p in summ:
        d.text((xl, y), n, font=f, fill=(40, 40, 40)); right(d, xr, y, p, f, (40, 40, 40)); y += 85
    d.line([xl, y, xr, y], fill=(220, 220, 220), width=3); y += 50
    if approval_line:
        d.text((xl, y), approval_line, font=F(36, app=True), fill=(120, 120, 120))
    y += 70
    for line in extra or []:
        d.text((xl, y), line, font=F(36, app=True), fill=(120, 120, 120)); y += 60
    d.line([xl, y, xr, y], fill=(220, 220, 220), width=3); y += 60
    ft = F(50, True, True)
    d.text((xl, y), "총 결제금액", font=ft, fill=(20, 20, 20)); right(d, xr, y, total, ft, (20, 20, 20))
    y += 120
    center(d, W / 2, y, WM, F(30, app=True), (205, 40, 40))
    return im


# ------------------------------------------------------------------ 카드 매출전표(문서형)
def slip(title, rows, width=900, note=None):
    H = 330 + 64 * len(rows) + (70 if note else 0) + 90
    im = Image.new("RGB", (width, H), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width, 120], fill=(35, 60, 120))
    center(d, width / 2, 36, title, F(46, True), "white")
    y = 170
    f = F(32)
    for k, v in rows:
        d.text((60, y), k, font=f, fill=(90, 90, 90)); right(d, width - 60, y, v, f, (20, 20, 20))
        d.line([60, y + 52, width - 60, y + 52], fill=(230, 230, 230), width=2)
        y += 64
    if note:
        center(d, width / 2, y + 20, note, F(30, True), (200, 30, 30)); y += 70
    center(d, width / 2, y + 40, WM, F(26), (205, 40, 40))
    return im


def save(im, folder, name, q=None):
    path = os.path.join(folder, name)
    if name.endswith(".jpg"):
        im.convert("RGB").save(path, quality=q or 85)
    else:
        im.save(path)
    return path


def src(name):
    return Image.open(os.path.join(SRC, name)).convert("RGB")


# ================================================================== E 세트
def make_E():
    os.makedirs(OUT_E, exist_ok=True)
    rows = []

    def add(sid, name, img, approved, ans, total, cat, kind, desc, q=None):
        if img is not None:
            save(img, OUT_E, name, q)
        rows.append([sid, f"data_eval/{name}", approved, ans, total, cat, kind, desc])

    # --- 열화: 정답은 원본과 같음
    add("E01", "E01_slip_blur.png", blur(src("S05_card_slip_app.png"), 2.2), 33000, "정상", 33000,
        "열화", "카드 매출전표(앱 캡처)", "S05를 흐리게(가우시안 2.2px). 초점 안 맞은 캡처/사진")
    add("E02", "E02_slip_lowres.png", lowres(src("S05_card_slip_app.png"), 0.33), 33000, "정상", 33000,
        "열화", "카드 매출전표(앱 캡처)", "S05를 1/3 해상도로. 메신저로 받아 압축된 캡처")
    add("E03", "E03_paper_rot7.jpg", rotate(src("S09_paper_restaurant.jpg"), 7), 27000, "정상", 27000,
        "열화", "종이 영수증 사진(식당)", "S09를 7도 기울여 촬영")
    add("E04", "E04_paper_rot15.jpg", rotate(src("S10_paper_cafe.jpg"), -15), 20500, "정상", 20500,
        "열화", "종이 영수증 사진(카페)", "S10을 15도 기울여 촬영")
    add("E05", "E05_app_jpeg.jpg", lowres(src("S01_delivery_app.png"), 0.5), 35500, "정상", 35500,
        "열화", "배달 영수증(앱 캡처)", "S01을 절반 크기 + JPEG 품질 12로 강하게 압축", q=12)
    add("E06", "E06_mail_lowres.png", lowres(src("S06_card_slip_mail.png"), 0.5), 51700, "정상", 51700,
        "열화", "카드 매출전표(메일 A4)", "원래 글씨가 작은 S06을 절반 해상도로")
    add("E07", "E07_pg_dark.png", dark(src("S07_card_slip_pg.png")), 3500, "정상", 3500,
        "열화", "카드 매출전표(PG사 표)", "S07을 어둡고 대비 낮게 (어두운 곳 촬영)")
    add("E08", "E08_paper_persp.jpg", perspective(src("S09_paper_restaurant.jpg"), 0.12), 27000, "정상", 27000,
        "열화", "종이 영수증 사진(식당)", "S09를 비스듬히(원근 왜곡) 촬영")
    add("E09", "E09_simple_blur.jpg", blur(src("S11_paper_simple_no_approval.jpg"), 1.8), 12000,
        "추가 증빙 필요", 12000, "열화", "간이 영수증 사진", "S11을 흐리게. 승인번호 없음은 그대로")
    add("E10", "E10_noappr_rot.png", rotate(src("S12_delivery_app_no_approval.png"), 4), 35500,
        "추가 증빙 필요", 35500, "열화", "배달 주문내역(앱 캡처)", "S12를 4도 회전. 승인번호 없음")
    add("E11", "E11_tip_blur.png", blur(lowres(src("S03_food_plus_tip.png"), 0.8), 1.0), 26800, "정상", 26800,
        "열화", "음식값+배달팁 영수증", "원래 작은 S03을 더 작고 흐리게")
    add("E12", "E12_slip_rot90.png", src("S05_card_slip_app.png").rotate(90, expand=True), 33000, "정상", 33000,
        "열화", "카드 매출전표(앱 캡처)", "가로로 돌아간 채 업로드된 캡처(90도)")

    # --- 새 양식: 키워드·라벨 변형
    p, _ = paper(head("시연국수", "000-00-00031", "2026-11-25 12:20  POS:02") + [
        ("item", "잔치국수", "2", "14,000"), ("item", "김밥", "2", "8,000"), ("sep",),
        ("kv", "과세물품", "20,000"), ("kv", "부가세", "2,000"), ("sep",),
        ("kvb", "받을금액", "22,000"), ("kv", "받은금액", "22,000"), ("sep",),
        ("l", "카드: 시연카드  일시불"), ("l", "승인번호: 71820455"), ("sep",), ("c", WM)])
    add("E13", "E13_paper_receive.jpg", photo_of_paper(p, 11)[0], 22000, "정상", 22000,
        "새 양식", "종이 영수증 사진(분식)", "총액 표기가 '받을금액'뿐 ('합계' 없음). 공급가 라벨도 '과세물품'")
    p, _ = paper(head("가온마트 시연점", "000-00-00032", "2026-11-25 18:02  POS:05") + [
        ("item", "생수 2L", "2", "2,400"), ("item", "컵라면", "4", "5,600"), ("item", "휴지", "1", "6,900"),
        ("sep",), ("kv", "합계수량", "7"), ("kv", "공급가액", "13,546"), ("kv", "부가세", "1,354"),
        ("kvb", "합계금액", "14,900"), ("sep",),
        ("l", "[신용승인] 시연카드"), ("l", "승인번호: 30019922"), ("sep",), ("c", WM)])
    add("E14", "E14_paper_qty.jpg", photo_of_paper(p, 12)[0], 14900, "정상", 14900,
        "새 양식", "종이 영수증 사진(마트)", "'합계수량 7' 줄이 '합계금액'보다 위에 있음")
    p, _ = paper(head("시연커피", "000-00-00033", "2026-11-26 09:10") + [
        ("item", "아메리카노", "3", "12,000"), ("sep",),
        ("kvb", "합계", "12,000"), ("sep",),
        ("l", "카드종류: 시연카드"), ("l", "승인No: 55102938"), ("sep",), ("c", WM)])
    add("E15", "E15_paper_apprno.jpg", photo_of_paper(p, 13)[0], 12000, "정상", 12000,
        "새 양식", "종이 영수증 사진(카페)", "승인번호 라벨이 '승인No'로 표기됨")
    add("E16", "E16_slip_english.png", slip("카드 매출전표 / SALES SLIP", [
        ("가맹점 / Merchant", "시연호텔 라운지"), ("거래일시 / Date", "2026-11-26 20:41"),
        ("카드번호 / Card No.", "1234-56**-****-1111"), ("Approval No.", "88231907"),
        ("공급가액 / Amount", "40,000"), ("부가세 / VAT", "4,000"), ("합계 / TOTAL", "44,000")]),
        44000, "정상", 44000, "새 양식", "카드 매출전표(한영 병기)", "승인번호가 영문 'Approval No.'로만 표기")
    add("E17", "E17_app_points.png", app_receipt(
        [("모둠 초밥", "28,000원"), ("우동", "7,000원")],
        [("주문금액", "35,000원"), ("배달팁", "+3,000원"), ("포인트 사용", "-5,000원")],
        "33,000원", "승인번호 SIM-4471 · 카드 결제 33,000원"), 33000, "정상", 33000,
        "새 양식", "배달 영수증(앱 캡처)", "할인 대신 '포인트 사용'으로 차감. 35,000+3,000-5,000")
    add("E18", "E18_app_double_disc.png", app_receipt(
        [("치킨 반반", "21,000원"), ("콜라 1.25L", "2,500원")],
        [("주문금액", "23,500원"), ("배달비", "+2,000원"), ("즉시할인", "-1,000원"),
         ("쿠폰할인", "-2,000원"), ("할인금액", "-3,000원")],
        "22,500원", "승인번호 SIM-5520 · 일시불"), 22500, "정상", 22500,
        "새 양식", "배달 영수증(앱 캡처)", "할인 내역 2줄 + '할인금액' 요약줄이 함께 있음 (할인 중복 표기)")
    p, _ = paper(head("시연청과", "000-00-00034", "2026-11-26 16:30") + [
        ("item", "사과(1봉)", "1", "9,900"), ("item", "양파(망)", "1", "4,600"), ("sep",),
        ("kv", "면세물품", "14,500"), ("kvb", "합계", "14,500"), ("sep",),
        ("l", "[카드승인] 시연카드 일시불"), ("l", "승인번호: 66019201"), ("sep",), ("c", WM)])
    add("E19", "E19_paper_taxfree.jpg", photo_of_paper(p, 14)[0], 14500, "정상", 14500,
        "새 양식", "종이 영수증 사진(청과, 면세)", "부가세 없는 면세 품목. 검산 항목 없이 총액만")

    # --- 함정: 규칙 허점 / 서류 종류
    add("E20", "E20_kiosk_order.png", slip("주문확인서", [
        ("매장", "시연버거 가상점"), ("주문일시", "2026-11-26 12:05"), ("주문승인번호", "A1029"),
        ("불고기버거 세트 x2", "15,800"), ("치즈스틱", "2,200"), ("합계", "18,000")],
        note="본 주문확인서는 카드 매출전표가 아닙니다"), 18000, "추가 증빙 필요", 18000,
        "함정", "키오스크 주문확인서", "'주문승인번호'를 승인번호로 착각할 수 있음. 결제 증빙 아님")
    add("E21", "E21_slip_cancel.png", slip("신용카드 승인취소", [
        ("가맹점", "시연문구"), ("거래구분", "승인취소"), ("취소일시", "2026-11-26 17:44"),
        ("승인번호", "40917733"), ("공급가액", "30,000"), ("부가세", "3,000"), ("합계", "33,000")],
        note="취소 거래"), 33000, "추가 증빙 필요", 33000,
        "함정", "카드 승인취소 전표", "취소 전표를 결제 증빙으로 잘못 제출. 금액·승인번호는 있음")
    add("E22", "E22_estimate.png", slip("견 적 서", [
        ("공급자", "시연사무기기"), ("견적일", "2026-11-20"), ("품목", "복합기 토너 x2"),
        ("공급가액", "36,364"), ("부가세", "3,636"), ("합계금액", "40,000"), ("승인번호", "해당없음")]),
        40000, "추가 증빙 필요", 40000, "함정", "견적서", "결제 전 견적서. 승인번호 칸은 있으나 값 없음")
    add("E23", "E23_order_no_as_appr.png", app_receipt(
        [("떡볶이", "14,000원"), ("튀김", "5,000원")],
        [("주문금액", "19,000원"), ("배달팁", "+2,000원")], "21,000원", None,
        title="주문내역", extra=["주문 승인번호 대신 주문번호 SIMB771", "결제 영수증은 앱에서 별도 발급"]),
        21000, "추가 증빙 필요", 21000, "함정", "배달 주문내역(앱 캡처)",
        "'승인번호' 단어가 안내 문구에만 있고 실제 번호는 없음")

    # --- 사람이 봐야 하는 사례(담당자 확인 정답)
    lines = head("시연분식", "000-00-00035", "2026-11-27 13:15") + [
        ("item", "라볶이", "2", "13,000"), ("item", "김밥", "1", "4,000"), ("sep",),
        ("kv", "공급가액", "15,455"), ("kv", "부가세", "1,545"), ("sep",),
        ("kvb", "합계금액", "17,000"), ("sep",),
        ("l", "[카드승인] 시연카드 일시불"), ("l", "승인번호: 90127711"), ("sep",), ("c", WM)]
    p, marks = paper(lines)
    p = smudge(p, (330, marks["합계금액"] - 6, 600, marks["합계금액"] + 40), 0.93, 1)
    p = smudge(p, (330, marks["부가세"] - 6, 600, marks["부가세"] + 40), 0.93, 2)
    add("E24", "E24_paper_faded_total.jpg", photo_of_paper(p, 15)[0], 17000, "담당자 확인", 17000,
        "담당자 확인", "종이 영수증 사진(바램)", "감열지가 바래 합계·부가세 금액이 거의 안 보임")
    add("E25", "E25_slip_usd.png", slip("SALES RECEIPT", [
        ("Merchant", "SIM DEMO BOOKS (US)"), ("Date", "2026-11-20 10:12"), ("Approval Code", "7781QX"),
        ("Subtotal", "USD 41.50"), ("Tax", "USD 3.50"), ("TOTAL", "USD 45.00")]),
        61200, "담당자 확인", 45, "담당자 확인", "해외 결제 영수증(USD)",
        "외화 결제. 원화 승인금액(61,200)과 단순 비교 불가 → 환율 확인 필요")
    add("E26", "E26_app_crop.png", src("S01_delivery_app.png").crop((0, 0, 1080, 1500)), 35500,
        "담당자 확인", 35500, "담당자 확인", "배달 영수증(앱 캡처, 잘림)",
        "캡처가 중간에서 잘려 결제·총액 부분이 없음 (주문금액·할인만 보임)")
    add("E27", "E27_slip_tiny.png", lowres(src("S06_card_slip_mail.png"), 0.22), 51700, "담당자 확인", 51700,
        "담당자 확인", "카드 매출전표(메일, 썸네일)", "썸네일 크기로 저장돼 글자를 읽을 수 없음")
    add("E28", "E28_paper_blur_heavy.jpg", blur(src("S09_paper_restaurant.jpg"), 3.5), 27000,
        "담당자 확인", 27000, "담당자 확인", "종이 영수증 사진(심한 흔들림)", "심하게 흔들려 금액 판독이 불확실")

    with open(os.path.join(ROOT, "samples_eval.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp); w.writerow(HEADER); w.writerows(rows)
    return len(rows)


# ================================================================== H 세트 (홀드아웃)
def make_H():
    os.makedirs(OUT_H, exist_ok=True)
    rows = []

    def add(sid, name, img, approved, ans, total, cat, kind, desc, q=None):
        save(img, OUT_H, name, q)
        rows.append([sid, f"data_holdout/{name}", approved, ans, total, cat, kind, desc])

    add("H01", "H01_pg_rot.png", rotate(src("S07_card_slip_pg.png"), -6), 3500, "정상", 3500,
        "열화", "카드 매출전표(PG사 표)", "S07을 6도 회전")
    add("H02", "H02_fee_blur.png", blur(lowres(src("S04_delivery_fee.png"), 0.5), 1.2), 3500, "정상", 3500,
        "열화", "배달비 영수증", "S04를 절반 크기 + 흐림")
    p, _ = paper(head("시연돈까스", "000-00-00041", "2026-11-28 12:40  POS:01") + [
        ("item", "등심돈까스", "2", "22,000"), ("item", "냉모밀", "1", "8,000"), ("sep",),
        ("kv", "합계수량", "3"), ("kv", "과세물품가액", "27,273"), ("kv", "부가세", "2,727"),
        ("kvb", "결제금액", "30,000"), ("sep",), ("l", "카드: 시연카드"), ("l", "승인 NO. 22019384"),
        ("sep",), ("c", WM)])
    add("H03", "H03_paper_qty_no.jpg", rotate(photo_of_paper(p, 21)[0], 5), 30000, "정상", 30000,
        "새 양식", "종이 영수증 사진(식당)", "'합계수량' 줄 + 승인 라벨 'NO.' + 5도 기울기")
    add("H04", "H04_app_points.png", app_receipt(
        [("마라탕", "16,000원"), ("꿔바로우", "14,000원")],
        [("주문금액", "30,000원"), ("배달팁", "+1,500원"), ("쿠폰할인", "-3,000원"), ("포인트 사용", "-2,500원")],
        "26,000원", "승인번호 SIM-8803 · 일시불"), 26000, "정상", 26000,
        "새 양식", "배달 영수증(앱 캡처)", "쿠폰할인 + 포인트 사용 차감")
    p, _ = paper(head("시연베이커리", "000-00-00042", "2026-11-28 08:55") + [
        ("item", "식빵", "1", "4,800"), ("item", "크루아상", "2", "7,000"), ("sep",),
        ("kvb", "받을금액", "11,800"), ("sep",), ("l", "카드승인 시연카드"), ("l", "승인번호 10293847"),
        ("sep",), ("c", WM)])
    add("H05", "H05_paper_receive.jpg", photo_of_paper(p, 22)[0], 11800, "정상", 11800,
        "새 양식", "종이 영수증 사진(베이커리)", "총액 표기가 '받을금액'뿐")
    add("H06", "H06_order_confirm.png", slip("주문 확인증", [
        ("매장", "시연카페 가상점"), ("대기번호", "117"), ("주문승인번호", "K7730"),
        ("카페라떼 x2", "10,000"), ("합계", "10,000")], note="결제 영수증 아님"),
        10000, "추가 증빙 필요", 10000, "함정", "카페 주문확인증", "'주문승인번호' 있음. 결제 영수증 아님")
    add("H07", "H07_slip_cancel.png", slip("매출취소 전표", [
        ("가맹점", "시연서점"), ("거래구분", "취소"), ("승인번호", "51920031"),
        ("공급가액", "20,000"), ("부가세", "2,000"), ("합계금액", "22,000")]),
        22000, "추가 증빙 필요", 22000, "함정", "카드 취소 전표", "취소 전표 제출")
    add("H08", "H08_slip_diff.png", slip("카드 매출전표", [
        ("가맹점", "시연주유소"), ("승인번호", "77120934"), ("공급가액", "45,455"),
        ("부가세", "4,545"), ("합계", "50,000")]), 55000, "추가 증빙 필요", 50000,
        "기본", "카드 매출전표(문서형)", "승인금액 55,000과 증빙 50,000 차액 5,000")
    lines = head("시연칼국수", "000-00-00043", "2026-11-28 13:30") + [
        ("item", "칼국수", "2", "18,000"), ("sep",), ("kvb", "합계금액", "18,000"), ("sep",),
        ("l", "[카드승인] 시연카드"), ("l", "승인번호: 33019477"), ("sep",), ("c", WM)]
    p, marks = paper(lines)
    p = smudge(p, (330, marks["합계금액"] - 6, 600, marks["합계금액"] + 40), 0.95, 3)
    p = smudge(p, (300, marks["칼국수"] - 6, 600, marks["칼국수"] + 40), 0.95, 4)
    add("H09", "H09_paper_faded.jpg", photo_of_paper(p, 23)[0], 18000, "담당자 확인", 18000,
        "담당자 확인", "종이 영수증 사진(바램)", "합계·품목 금액이 바래 안 보임")
    add("H10", "H10_app_crop.png", src("S05_card_slip_app.png").crop((0, 0, 1050, 900)), 33000,
        "담당자 확인", 33000, "담당자 확인", "카드 매출전표(앱 캡처, 잘림)", "윗부분만 캡처되어 금액이 없음")

    with open(os.path.join(ROOT, "samples_holdout.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp); w.writerow(HEADER); w.writerows(rows)
    return len(rows)


# ================================================================== X 세트 (스트레스 테스트)
# v2 개선이 끝난 뒤 만든 6건. 규칙을 이 세트에 맞춰 고치지 않고, 남은 한계를 확인하는 용도로만 사용한다.
OUT_X = os.path.join(ROOT, "data_stress")


def make_X():
    os.makedirs(OUT_X, exist_ok=True)
    rows = []

    def add(sid, name, img, approved, ans, total, cat, kind, desc, q=None):
        save(img, OUT_X, name, q)
        rows.append([sid, f"data_stress/{name}", approved, ans, total, cat, kind, desc])

    add("X01", "X01_paper_rot30.jpg", rotate(src("S10_paper_cafe.jpg"), 30), 20500, "정상", 20500,
        "열화", "종이 영수증 사진(카페)", "30도로 크게 기울어짐 (평가셋은 최대 15도)")
    p, _ = paper(head("시연김밥", "000-00-00051", "2026-11-29 12:00") + [
        ("item", "참치김밥", "2", "9,000"), ("sep",), ("kvb", "결제액", "9,000"), ("sep",),
        ("l", "시연카드 일시불"), ("l", "승인 48120933"), ("sep",), ("c", WM)])
    add("X02", "X02_paper_newlabel.jpg", photo_of_paper(p, 31)[0], 9000, "정상", 9000,
        "새 양식", "종이 영수증 사진(김밥)", "총액 라벨 '결제액', 승인번호 라벨 '승인'만 있음 (사전에 없는 표기)")
    p, _ = paper(head("시연식당", "000-00-00052", "2026-11-29 19:20") + [
        ("item", "제육볶음", "2", "20,000"), ("sep",), ("kv", "공급가액", "18,182"), ("kv", "부가세", "1,818"),
        ("kvb", "합계금액", "20,000"), ("sep",), ("l", "[카드승인] 시연카드"), ("l", "승인번호: 81920044"),
        ("sep",), ("l", "승인취소 시 영수증을 지참해 주세요"), ("c", WM)])
    add("X03", "X03_paper_cancel_notice.jpg", photo_of_paper(p, 32)[0], 20000, "정상", 20000,
        "함정", "종이 영수증 사진(식당)", "정상 영수증인데 하단 안내문에 '승인취소' 단어가 있음")
    add("X04", "X04_slip_masked_appr.png", slip("카드 매출전표", [
        ("가맹점", "시연약국"), ("승인번호", "********"), ("공급가액", "10,000"), ("부가세", "1,000"),
        ("합계", "11,000")]), 11000, "담당자 확인", 11000, "담당자 확인", "카드 매출전표(승인번호 가림)",
        "승인번호가 별표로 가려져 있음 → 카드사 내역으로 확인 필요")
    add("X05", "X05_slip_dark_blur.png", blur(dark(src("S05_card_slip_app.png"), 0.35, 0.45), 1.5), 33000,
        "정상", 33000, "열화", "카드 매출전표(앱 캡처)", "어둡고 흐림을 함께 적용")
    p, _ = paper(head("시연편의점", "000-00-00053", "2026-11-29 22:10") + [
        ("item", "도시락", "1", "5,500"), ("item", "음료", "1", "2,000"), ("sep",),
        ("kvb", "합계", "7,500"), ("kv", "현금", "10,000"), ("kv", "거스름돈", "2,500"), ("sep",),
        ("l", "현금영수증 승인번호 15920031"), ("sep",), ("c", WM)])
    add("X06", "X06_paper_cash.jpg", photo_of_paper(p, 33)[0], 7500, "추가 증빙 필요", 7500,
        "함정", "현금 결제 영수증", "카드가 아닌 현금 결제(현금영수증 승인번호) → 법인카드 증빙 아님")

    with open(os.path.join(ROOT, "samples_stress.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp); w.writerow(HEADER); w.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    print("E 세트:", make_E(), "건 →", OUT_E)
    print("H 세트:", make_H(), "건 →", OUT_H)
    print("X 세트:", make_X(), "건 →", OUT_X)
