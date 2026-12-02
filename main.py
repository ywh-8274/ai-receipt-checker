"""
영수증 증빙 점검 프로그램 v2 (과제6 개선판)  ─ v1(과제5 원본)은 v1/main_v1.py

입력 : 영수증 이미지 + 카드 승인금액
처리 : ① PaddleOCR(AI 모델)로 이미지 속 글자·신뢰도·위치 판독 (추론)
       ② 판독 결과에서 금액 항목 추출 → 검산 → 승인금액과 비교 (규칙 엔진)
출력 : 정상 / 추가 증빙 필요 / 담당자 확인 + 근거, 글자 박스 이미지

v2에서 바뀐 점 (과제6 오류 분석 결과 반영, 코드에서 [v2]로 표시)
  1. 방향 보정: 판독 품질이 낮으면 90·270·180도로 돌려 다시 읽고 가장 잘 읽힌 방향 선택
     (PaddleOCR 내장 방향 분류를 먼저 시도했으나 세로로 긴 매출전표를 180도로 뒤집어 오히려 악화 → 폐기)
     + 기울어진 글줄 보정(deskew) 후 줄 묶기
  2. 판독 품질 검사: 신뢰도 0.80 미만 조각이 30%를 넘으면 담당자 확인
  3. 서류 종류 검사: 주문확인서·견적서·취소 전표 등은 추가 증빙 필요
  4. 외화 결제(USD 등) 감지 → 담당자 확인
  5. 승인번호 라벨 확장(승인No, Approval No 등) + '주문승인번호'는 제외 + 번호에 숫자 필수
  6. 총액 키워드 확장(받을금액 등) + 우선순위로 선택 + '합계수량'·'할인합계' 줄 제외
  7. 검산: '포인트 사용' 차감 인식, '할인금액' 요약줄이 할인 내역의 합이면 중복으로 보고 제외
     (Claude Code 검토 후 수정: 처음에는 '적립 포인트'처럼 '포인트'가 들어간 줄을 모두 뺐고,
      요약줄을 내역 합과 비교하지 않고 항상 무시했음. 지금은 합과 다르면 별도 할인으로 함께 차감)
  8. 승인번호·총액이 모두 없고 금액 일부만 보이면 '잘린 문서'로 보고 담당자 확인
  9. 결과 폴더를 실행 조건별로 분리 (과제5에서 결과가 덮어써진 문제)
 [v2-실사] 실제 영수증 2장 검증에서 나온 오류 반영
 10. '부가세 과세물품가액'처럼 '부가세' 바로 뒤에 공급가액 키워드가 붙은 라벨은 부가세 줄로 보지 않음
     (Codex 교차 검토 후 범위를 좁힘: 처음에는 두 키워드가 한 줄에 있기만 하면 건너뛰어,
      '공급가액 10,000 부가세 1,000'처럼 한 줄에 쓰는 양식에서 검산이 빠졌음)
 11. 부가세만 잘못 읽힌 경우(3,300→3,306): 공급가액의 10%로 계산하면 총액과 맞고, 판독값과 10% 계산값의
     차이가 작으면(계산값의 1% 또는 9원 이내) 검산 통과로 보고 근거에 표시
     (Codex 교차 검토 후 허용 범위를 '총액의 1%'에서 좁힘: 9,000 vs 10,000도 통과되던 문제)
 [검토] Claude Code 코드 검토에서 나온 문제 반영 (가상 58건 결과는 바뀌지 않음)
 12. 총액 키워드 'TOTAL'이 'SUBTOTAL' 줄에 걸려 소계를 총액으로 읽던 문제
 13. '부가가치세' 표기도 부가세로 인식. '부가세 포함' 같은 안내 문구가 있는 줄은 부가세 줄로 보지 않음
 14. 휴대폰 사진의 EXIF 회전 정보 반영: PaddleOCR(OpenCV)은 EXIF대로 세워서 읽는데 PIL은 그대로 열어,
     방향 재판독과 박스 그림이 첫 판독과 다른 방향의 이미지를 쓰던 문제

사용법
  한 장 : python main.py data/S01_delivery_app.png 35500
  여러건: python main.py --csv samples.csv            → output/samples_thr0.85/
  평가  : python evaluate.py --version v2 --sets dev,eval
"""
import argparse
import csv
import json
import math
import os
import re
import statistics
import sys
import time

from PIL import Image, ImageDraw, ImageOps

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CONF_THRESHOLD = 0.85   # 총액 글자의 신뢰도가 이보다 낮으면 담당자 확인
LOW_CONF = 0.80         # [v2] 판독 품질 검사: 이 값 미만인 글자 조각을
LOW_SHARE = 0.30        # [v2]                 30% 넘게 포함하면 '판독 품질 낮음'
DET = os.environ.get("RECEIPT_DET", "server")   # [v2] 검출 모델 선택 실험용 (server / mobile)
OCR_KEY = f"v2_rotfallback2_{DET}"                    # evaluate.py가 OCR 캐시 폴더 이름으로 사용

# 금액 항목 키워드 (띄어쓰기를 없앤 뒤 비교). [v2] 총액은 앞쪽 키워드를 우선한다.
TOTAL_KEYS = ["총결제금액", "결제금액", "합계금액", "총금액", "받을금액", "받은금액", "청구금액",
              "합계", "TOTAL"]
TOTAL_SKIP = ["수량", "할인", "포인트", "SUBTOTAL", "SUB-TOTAL"]   # [v2] '합계수량 7', '할인합계' 줄은 총액이 아님
                                                                 # [검토] 'SUBTOTAL'(소계)도 총액이 아님
SUPPLY_KEYS = ["공급가액", "과세물품가액", "과세금액", "과세물품", "물품가액"]
VAT_KEYS = ["부가세", "부가가치세"]   # [검토] '부가가치세' 표기 추가
VAT_SUPPLY_LABEL = re.compile("(부가세|부가가치세)(" + "|".join(SUPPLY_KEYS) + ")")   # [v2-실사] '부가세과세물품가액' 라벨
BASE_KEYS = ["주문금액", "음식값"]
DELIVERY_KEYS = ["배달팁", "배달비"]
DISCOUNT_KEYS = ["할인", "포인트사용", "사용포인트", "적립금사용"]   # [v2] 포인트는 '사용'한 줄만 차감
                                                                  # ('적립 포인트 300', '잔여포인트'는 빼지 않음)
DISCOUNT_SUMMARY = ["할인금액", "총할인", "할인합계"]               # [v2] 할인 내역의 합계 줄

# [v2] 승인번호 라벨: '주문승인번호'는 제외. 값은 4자 이상이고 숫자를 포함해야 함
APPROVAL_LABEL = re.compile(r"(?<!주문)(승인번호|승인No\.?|승인코드|ApprovalNo\.?|ApprovalCode)", re.I)
APPROVAL_VALUE = re.compile(r"[:：]?([A-Za-z0-9][A-Za-z0-9\-]{3,})")

# [v2] 결제 증빙이 아닌 서류 / 취소 거래 / 외화
NOT_RECEIPT_KEYS = ["주문확인", "매출전표가아닙니다", "영수증아님", "영수증이아닙니다", "견적서", "거래명세"]
CANCEL_KEYS = ["승인취소", "매출취소", "취소전표", "취소거래"]
FOREIGN = re.compile(r"(USD|EUR|JPY|CNY|US\$|\$\s?\d|€|¥)")


# ------------------------------------------------------------------ 1. AI 모델 (OCR)
def load_engine(name="paddle"):
    """OCR 모델을 불러와서 '이미지 경로 → [(글자, 신뢰도, 박스, 다각형), ...]' 함수를 돌려준다."""
    import numpy as np
    from paddleocr import PaddleOCR

    opts = dict(
        lang="korean",
        use_doc_orientation_classify=False,  # [v2] 내장 방향 분류는 긴 세로 영수증을 180도로 잘못 돌려서 끔
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    if DET == "mobile":
        opts["text_detection_model_name"] = "PP-OCRv5_mobile_det"   # [v2] 속도 실험용 가벼운 검출 모델
        # 모델 이름을 지정하면 lang="korean"이 무시되므로 한국어 인식 모델도 직접 지정해야 함
        opts["text_recognition_model_name"] = "korean_PP-OCRv5_mobile_rec"
    ocr = PaddleOCR(**opts)

    def ocr_once(img):
        items = []
        for res in ocr.predict(img):
            data = res.json
            data = data.get("res", data)
            polys = data.get("rec_polys") or []
            boxes = data.get("rec_boxes")
            if boxes is None or len(boxes) == 0:
                boxes = [[min(p[0] for p in poly), min(p[1] for p in poly),
                          max(p[0] for p in poly), max(p[1] for p in poly)] for poly in polys]
            for i, (t, s, b) in enumerate(zip(data["rec_texts"], data["rec_scores"], boxes)):
                poly = [[int(x), int(y)] for x, y in polys[i]] if i < len(polys) else None
                items.append((t, float(s), [int(v) for v in b], poly))
        return items

    def run(path):
        """[v2] 먼저 그대로 읽고, 판독 품질이 낮을 때만 90·270·180도로 돌려 다시 읽어 가장 잘 읽힌 방향을 고른다.
        점수 = 평균 신뢰도 × 가로로 긴 글자 박스 비율. (옆으로 누운 문서도 PaddleOCR이 세로 조각을 돌려 읽어
        신뢰도는 높게 나오므로, 신뢰도만으로는 방향을 고를 수 없었음)"""
        items = ocr_once(path)
        run.last_angle = 0
        if ocr_quality(items) <= LOW_SHARE:
            return items
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")   # [검토] OpenCV처럼 EXIF 회전 적용
        best = (orient_score(items), 0, items)
        for angle in (90, 270, 180):
            arr = np.asarray(im.rotate(angle, expand=True))[:, :, ::-1].copy()   # RGB → BGR
            cand = ocr_once(arr)
            if orient_score(cand) > best[0]:
                best = (orient_score(cand), angle, cand)
            if ocr_quality(cand) <= LOW_SHARE and wide_share(cand) >= 0.7:   # 충분히 잘 읽혔으면 중단
                break
        run.last_angle = best[1]
        return best[2]
    run.last_angle = 0
    return run


def wide_share(items):
    """[v2] 가로가 세로보다 긴 글자 박스의 비율 (문서가 바로 서 있으면 1에 가까움)"""
    boxes = [it[2] for it in items if len(it[0].strip()) >= 2]
    return sum((b[2] - b[0]) > (b[3] - b[1]) for b in boxes) / len(boxes) if boxes else 0.0


def orient_score(items):
    return mean_conf(items) * wide_share(items)


def mean_conf(items):
    scores = [it[1] for it in items if it[0].strip()]
    return sum(scores) / len(scores) if scores else 0.0


# ------------------------------------------------------------------ 2. 후처리: 글자 조각 → 줄
def skew_angle(items):
    """[v2] 가로로 긴 글자 조각들의 윗변 기울기 중앙값(라디안). 다각형이 없으면 0."""
    angles = []
    for it in items:
        poly = it[3] if len(it) > 3 else None
        if not poly:
            continue
        (x0, y0), (x1, y1) = poly[0], poly[1]
        w = math.hypot(x1 - x0, y1 - y0)
        h = math.hypot(poly[3][0] - x0, poly[3][1] - y0)
        if w > 1.5 * h and w > 0:
            angles.append(math.atan2(y1 - y0, x1 - x0))
    return statistics.median(angles) if len(angles) >= 3 else 0.0


def group_lines(items):
    """같은 높이에 있는 글자 조각을 한 줄로 묶는다. [v2] 기울어진 사진은 기울기만큼 되돌린 좌표로 묶음."""
    if not items:
        return []
    th = skew_angle(items)
    c, s = math.cos(th), math.sin(th)
    rows = []
    for it in items:
        t, sc, b = it[0], it[1], it[2]
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        poly = it[3] if len(it) > 3 else None
        if poly:
            cx = sum(p[0] for p in poly) / 4
            cy = sum(p[1] for p in poly) / 4
            h = math.hypot(poly[3][0] - poly[0][0], poly[3][1] - poly[0][1])
        else:
            h = b[3] - b[1]
        rx, ry = c * cx + s * cy, -s * cx + c * cy      # -θ 회전
        rows.append((ry, rx, h, (t, sc, b)))
    heights = sorted(r[2] for r in rows)
    tol = max(8, heights[len(heights) // 2] * 0.6)
    rows.sort(key=lambda r: r[0])
    lines, cur, cur_y = [], [], None
    for ry, rx, h, it in rows:
        if cur and abs(ry - cur_y) > tol:
            lines.append([x[1] for x in sorted(cur, key=lambda x: x[0])])
            cur = []
        cur.append((rx, it))
        cur_y = ry if len(cur) == 1 else (cur_y * (len(cur) - 1) + ry) / len(cur)
    if cur:
        lines.append([x[1] for x in sorted(cur, key=lambda x: x[0])])
    return lines


def joined(line):
    return "".join(t.replace(" ", "") for t, _, _ in line)


# ------------------------------------------------------------------ 3. 규칙 엔진
NUM_BLOB = re.compile(r"[+\-]?\d[\d,.]*")
VALID_NUM = re.compile(r"[+\-]?(\d{1,3}(,\d{3})+|\d+)")


def find_amount(line, keys):
    """줄에서 키워드 바로 뒤에 나오는 금액을 찾는다. 반환: (값, 신뢰도, 원문, 형식정상여부)"""
    pieces = [(t.replace(" ", ""), s) for t, s, _ in line]
    text = "".join(p for p, _ in pieces)
    for key in keys:
        k = text.upper().find(key.upper())
        if k < 0:
            continue
        m = NUM_BLOB.search(text, k + len(key))
        if not m:
            return None
        raw = m.group().rstrip(".")
        if re.fullmatch(r"[+\-]?\d+\.\d{2}", raw):   # 45.00 같은 소수 금액 → 원화가 아님
            return None
        raw = raw.replace(".", ",")  # 원화에는 소수점이 없으므로 25.800 → 25,800
        pos, confs = 0, []
        for p, s in pieces:
            if pos < m.end() and pos + len(p) > m.start():
                confs.append(s)
            pos += len(p)
        ok = VALID_NUM.fullmatch(raw) is not None
        value = int(raw.replace(",", "").replace("+", "").replace("-", "")) if ok else None
        return value, min(confs) if confs else 0.0, raw, ok
    return None


def find_approval(lines):
    """승인번호 라벨 뒤(같은 줄, 없으면 다음 줄 첫 조각)에서 번호를 찾는다. 없으면 None."""
    for i, line in enumerate(lines):
        text = joined(line)
        for lab in APPROVAL_LABEL.finditer(text):
            m = APPROVAL_VALUE.match(text, lab.end())
            if m and re.search(r"\d", m.group(1)):
                return m.group(1)
            if i + 1 < len(lines):   # 라벨 아래 줄에 값이 있는 양식 (메일형 매출전표)
                m = APPROVAL_VALUE.match(lines[i + 1][0][0].replace(" ", ""))
                if m and re.search(r"\d", m.group(1)):
                    return m.group(1)
    return None


def find_total(lines):
    """[v2] 키워드 우선순위대로 총액 줄을 찾는다. '합계수량', '할인합계' 같은 줄은 건너뜀."""
    for key in TOTAL_KEYS:
        for line in lines:
            text = joined(line)
            if key.upper() in text.upper() and not any(x in text.upper() for x in TOTAL_SKIP):
                a = find_amount(line, [key])
                if a:
                    return a
    return None


def ocr_quality(items):
    """[v2] 판독 품질: 신뢰도 LOW_CONF 미만 조각의 비율"""
    scores = [it[1] for it in items if it[0].strip()]
    if not scores:
        return 1.0
    return sum(s < LOW_CONF for s in scores) / len(scores)


def judge(lines, approved, threshold=CONF_THRESHOLD, low_share=0.0):
    """판독된 줄에서 금액을 뽑고 검산한 뒤 판정한다."""
    f = {"총액": None, "공급가액": None, "부가세": None, "기본금액": None, "배달비": None, "할인": [],
         "할인요약": None}
    for line in lines:
        text = joined(line)
        for name, keys in [("공급가액", SUPPLY_KEYS), ("부가세", VAT_KEYS),
                           ("기본금액", BASE_KEYS), ("배달비", DELIVERY_KEYS)]:
            if f[name] is None and any(k in text for k in keys):
                if name == "부가세" and (VAT_SUPPLY_LABEL.search(text) or "포함" in text):
                    continue   # [v2-실사] '부가세 과세물품가액 76,000'은 공급가액 줄 ('공급가액 10,000 부가세 1,000'은 해당 없음)
                               # [검토] '합계(부가가치세 포함) 33,000'도 부가세 줄이 아님
                f[name] = find_amount(line, keys)
        if any(k in text for k in DISCOUNT_SUMMARY):
            f["할인요약"] = find_amount(line, DISCOUNT_SUMMARY)
        elif any(k in text for k in DISCOUNT_KEYS) and not any(k in text for k in TOTAL_KEYS):
            a = find_amount(line, DISCOUNT_KEYS)
            if a:
                f["할인"].append(a)
    f["총액"] = tot = find_total(lines)
    whole = "".join(joined(l) for l in lines)
    approval = find_approval(lines)
    f["승인번호"] = approval

    # [v2] ① 판독 품질이 낮으면 다른 규칙보다 먼저 사람에게 넘김 (승인번호를 '못 읽은' 것일 수 있음)
    if low_share > LOW_SHARE:
        return "담당자 확인", [f"판독 품질 낮음: 신뢰도 {LOW_CONF} 미만 글자 조각 {low_share:.0%} "
                            f"(기준 {LOW_SHARE:.0%}) → 흐림·저해상도 의심, 원본 확인 필요"], f, None
    # [v2] ② 결제 증빙이 아닌 서류 / 취소 거래
    hit = next((k for k in NOT_RECEIPT_KEYS if k in whole), None)
    if hit:
        return "추가 증빙 필요", [f"결제 증빙이 아닌 서류로 보임('{hit}') → 카드 매출전표 제출 필요"], f, None
    hit = next((k for k in CANCEL_KEYS if k in whole), None)
    if hit:
        return "추가 증빙 필요", [f"취소 거래 전표로 보임('{hit}') → 승인 전표 제출 필요"], f, None
    # [v2] ③ 외화 결제
    m = FOREIGN.search(whole)
    if m:
        return "담당자 확인", [f"외화 표기('{m.group()}') 발견 → 원화 승인금액과 직접 비교 불가, 환율 확인 필요"], f, None

    if approval is None:
        partial = any(f[k] for k in ("공급가액", "기본금액", "배달비")) or f["할인"]
        if tot is None and partial:   # [v2] ④ 금액 일부만 보이고 총액·승인번호가 모두 없음
            return "담당자 확인", ["총액·승인번호가 모두 없고 금액 일부만 보임 → 이미지가 잘린 것으로 의심"], f, None
        msg = ["승인번호가 없음 → 증빙으로 인정 불가, 승인번호가 있는 카드 매출전표 추가 제출 필요"]
        if tot and tot[3]:
            msg.append(f"참고: 판독한 총액 {tot[0]:,}원")
        return "추가 증빙 필요", msg, f, None
    if tot is None:
        return "담당자 확인", ["총액 항목을 찾지 못함"], f, None
    value, conf, raw, ok = tot
    if not ok:
        return "담당자 확인", [f"총액 '{raw}'이(가) 금액 형식이 아님 (오독 의심)"], f, None
    if conf < threshold:
        return "담당자 확인", [f"총액 '{raw}' 신뢰도 {conf:.6f} < 기준 {threshold}"], f, None

    # 검산: 공급가액+부가세 또는 주문금액+배달비-할인
    check = None
    parts = [p for p in [f["공급가액"], f["부가세"]] if p]
    if len(parts) == 2:
        if all(p[3] for p in parts):
            calc = parts[0][0] + parts[1][0]
            check = (f"{parts[0][0]:,} + {parts[1][0]:,} = {calc:,}", calc == value)
            vat10 = round(parts[0][0] * 0.1)
            # [v2-실사] 부가세 한 줄만 잘못 읽힌 경우: 공급가액의 10%로 맞고, 판독값과 차이가 작을 때만 인정
            # (차이 기준은 총액이 아니라 부가세 계산값의 1%, 최소 9원 → 3,306 vs 3,300은 통과, 9,000 vs 10,000은 불통과)
            if calc != value and abs(parts[0][0] + vat10 - value) <= 1 and abs(parts[1][0] - vat10) <= max(9, vat10 * 0.01):
                check = (f"{parts[0][0]:,} + {vat10:,}(공급가액의 10%) = {parts[0][0] + vat10:,} "
                         f"[부가세 판독값 {parts[1][0]:,}은 오독으로 추정]", True)
        else:
            check = ("공급가액/부가세 형식 오류", False)
    elif f["기본금액"]:
        items = [f["기본금액"]] + ([f["배달비"]] if f["배달비"] else [])
        disc = f["할인"]
        summ = f["할인요약"]
        extra = []   # 내역과 별도로 함께 빼는 할인 요약줄
        # [v2] 할인 요약줄: 내역이 없으면 요약줄을 사용, 내역 합과 같으면 중복이므로 제외,
        #      합과 다르면 중복이 아니므로 별도 할인으로 함께 차감 (오독이면 검산 불일치 → 담당자 확인)
        if summ and summ[3]:
            if not disc:
                disc = [summ]
            elif summ[0] != sum(p[0] for p in disc if p[3]):
                extra = [summ]
        if all(p[3] for p in items + disc):
            calc = sum(p[0] for p in items) - sum(p[0] for p in disc + extra)
            expr = (" + ".join(f"{p[0]:,}" for p in items) + "".join(f" - {p[0]:,}" for p in disc)
                    + "".join(f" - {p[0]:,}(할인 요약줄)" for p in extra))
            check = (f"{expr} = {calc:,}", calc == value)
        else:
            check = ("항목 금액 형식 오류", False)

    if check and not check[1]:
        return "담당자 확인", [f"검산 불일치: {check[0]} ≠ 총액 {value:,} (오독 의심)"], f, check
    reasons = [f"승인번호 확인: {approval}"]
    reasons.append(f"검산 통과: {check[0]}" if check else "검산할 항목 없음 (총액만 사용)")
    diff = approved - value
    if diff == 0:
        reasons.append(f"승인금액 {approved:,} = 증빙금액 {value:,}")
        return "정상", reasons, f, check
    reasons.append(f"승인금액 {approved:,} / 증빙금액 {value:,} / 차액 {diff:,}")
    return "추가 증빙 필요", reasons, f, check


def analyze(items, approved, threshold=CONF_THRESHOLD):
    """OCR 결과 → 판정 (evaluate.py와 process()가 함께 사용)"""
    return judge(group_lines(items), approved, threshold, ocr_quality(items))


# ------------------------------------------------------------------ 4. 결과 출력
def draw_boxes(path, items, out_path, threshold=CONF_THRESHOLD, angle=0):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")   # [검토] OCR 좌표와 같은 방향으로 염
    if angle:   # [v2] 방향 보정된 좌표에 맞게 이미지도 돌림
        im = im.rotate(angle, expand=True)
    d = ImageDraw.Draw(im)
    for i, it in enumerate(items):
        t, s, b = it[0], it[1], it[2]
        poly = it[3] if len(it) > 3 else None
        color = (0, 170, 0) if s >= threshold else (230, 0, 0)
        if poly:
            d.polygon([tuple(p) for p in poly], outline=color, width=3)
        else:
            d.rectangle(b, outline=color, width=3)
        d.text((b[0], max(0, b[1] - 12)), f"{i}:{s:.2f}", fill=color)
    im.save(out_path)


def process(run, path, approved, out_dir, sample_id=None, threshold=CONF_THRESHOLD):
    sid = sample_id or os.path.splitext(os.path.basename(path))[0]
    t0 = time.time()
    items = run(path)                 # ← AI 모델 추론
    sec = time.time() - t0
    lines = group_lines(items)
    verdict, reasons, fields, check = judge(lines, approved, threshold, ocr_quality(items))

    print("=" * 64)
    print(f"[{sid}] {path}  (승인금액 {approved:,}원)")
    print(f"- OCR 추론 시간: {sec:.2f}초, 인식한 글자 조각: {len(items)}개, 문서 방향 보정: {run.last_angle}도")
    print("- OCR 판독 결과 (신뢰도 | 글자)")
    for line in lines:
        print("   " + "   ".join(f"{s:.2f}|{t}" for t, s, _ in line))
    print(f"▶ 판정: {verdict}")
    for r in reasons:
        print(f"   · {r}")

    os.makedirs(out_dir, exist_ok=True)
    draw_boxes(path, items, os.path.join(out_dir, f"{sid}_boxes.png"), threshold, run.last_angle)
    with open(os.path.join(out_dir, f"{sid}_ocr.json"), "w", encoding="utf-8") as fp:
        json.dump([{"text": it[0], "score": it[1], "box": it[2]} for it in items], fp,
                  ensure_ascii=False, indent=1)
    tot = fields["총액"]
    return {"verdict": verdict, "reason": " / ".join(reasons), "sec": round(sec, 2),
            "total_read": tot[2] if tot else "", "total_conf": round(tot[1], 3) if tot else ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?")
    ap.add_argument("approved", nargs="?", type=int)
    ap.add_argument("--csv")
    ap.add_argument("--threshold", type=float, default=CONF_THRESHOLD,
                    help="총액 신뢰도 및 박스 색상 기준 (0~1, 기본값: 0.85)")
    ap.add_argument("--out", help="결과 폴더 (기본: output/<입력이름>_thr<기준값>)")
    a = ap.parse_args()
    if not 0.0 <= a.threshold <= 1.0:
        ap.error("--threshold는 0 이상 1 이하의 숫자여야 합니다")
    print(f"신뢰도 기준: {a.threshold}")

    t0 = time.time()
    run = load_engine("paddle")
    print(f"모델 로딩: PaddleOCR ({time.time() - t0:.1f}초, 검출 모델 {DET})")

    stem = os.path.splitext(os.path.basename(a.csv or "single"))[0]
    out_dir = a.out or os.path.join("output", f"{stem}_thr{a.threshold}")   # [v2] 조건별 폴더

    if not a.csv:
        if not a.image or a.approved is None:
            ap.error("이미지 경로와 승인금액을 넣거나 --csv samples.csv 를 사용하세요")
        process(run, a.image, a.approved, out_dir, threshold=a.threshold)
        return

    with open(a.csv, encoding="utf-8-sig") as fp:
        samples = list(csv.DictReader(fp))
    rows = []
    for s in samples:
        r = process(run, s["image_file"], int(s["approved_amount"]), out_dir, s["sample_id"], a.threshold)
        r.update(sample_id=s["sample_id"], expected=s["expected_result"],
                 match="O" if r["verdict"] == s["expected_result"] else "X")
        rows.append(r)

    n = len(rows)
    hit = sum(r["match"] == "O" for r in rows)
    false_ok = [r["sample_id"] for r in rows if r["verdict"] == "정상" and r["expected"] != "정상"]
    review = sum(r["verdict"] == "담당자 확인" for r in rows)
    print("=" * 64)
    print(f"{'ID':<5}{'정답':<12}{'프로그램':<12}{'일치':<4}{'총액 판독':<12}{'신뢰도':<7}{'시간(초)'}")
    for r in rows:
        print(f"{r['sample_id']:<5}{r['expected']:<12}{r['verdict']:<12}{r['match']:<4}"
              f"{r['total_read']:<12}{str(r['total_conf']):<7}{r['sec']}")
    print("-" * 64)
    print(f"정답 일치: {hit}/{n}   잘못된 정상: {len(false_ok)}건 {false_ok}   "
          f"담당자 확인 비율: {review}/{n}   평균 추론 시간: {sum(r['sec'] for r in rows) / n:.2f}초")
    with open(os.path.join(out_dir, "results.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.DictWriter(fp, fieldnames=["sample_id", "expected", "verdict", "match",
                                           "total_read", "total_conf", "sec", "reason"])
        w.writeheader()
        w.writerows(rows)
    print(f"결과 저장: {out_dir}/results.csv, {out_dir}/*_boxes.png")


if __name__ == "__main__":
    main()
