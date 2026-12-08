"""
배포 서버(Modal) 웹 기능 시나리오 11개 ─ 발표 '처리 시간과 웹 기능 테스트' 표의 '실제 · 시간'

  python tools/check_deploy_scenarios.py            # → results/app_scenarios_modal.csv

- [점검하기] 버튼과 같은 경로(api_name="check")를 부른다. 그래서 정상 처리된 건은 Supabase 점검 이력에 저장된다.
- 가상 영수증만 쓴다. '10MB 큰 사진'은 S01을 키우고 잡음을 넣어 이 스크립트가 만든다(작업 폴더 밖 임시 파일).
- 시간은 요청부터 응답까지(왕복)와 화면에 찍힌 서버 처리 시간을 함께 적는다. 서버가 꺼져 있으면 먼저 깨운다.
"""
import csv
import os
import re
import sys
import tempfile
import time
import urllib.request

import numpy as np
from gradio_client import Client, handle_file
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://ywh-8274--receipt-checker-web.us-east.modal.run"
OUT = os.path.join(ROOT, "results", "app_scenarios_modal.csv")
VERDICTS = ["추가 증빙 필요", "담당자 확인", "정상"]


def big_photo(tmp):
    """S01을 키우고 잡음을 넣어 10~15MB PNG를 만든다 (가상 영수증, 웹 화면 상한 15MB 안쪽)."""
    im = Image.open(os.path.join(ROOT, "data", "S01_delivery_app.png")).convert("RGB")
    path = os.path.join(tmp, "S01_big.png")
    for scale in [x / 4 for x in range(4, 17)]:   # 1.0 ~ 4.0배
        a = np.asarray(im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)).astype(np.int16)
        a = np.clip(a + np.random.default_rng(0).integers(-6, 7, a.shape), 0, 255).astype(np.uint8)
        Image.fromarray(a).save(path)
        mb = os.path.getsize(path) / 1e6
        if mb >= 10:
            return path, mb
    return path, mb


def main():
    t0 = time.time()
    urllib.request.urlopen(URL + "/api/health", timeout=300).read()
    print(f"서버 깨움 {time.time() - t0:.1f}초", flush=True)
    client = Client(URL, verbose=False)
    tmp = tempfile.mkdtemp(prefix="scn_")
    txt = os.path.join(tmp, "not_image.txt")
    with open(txt, "w", encoding="utf-8") as f:
        f.write("영수증이 아닌 글자 파일\n")
    big, big_mb = big_photo(tmp)
    d = lambda p: os.path.join(ROOT, p)
    cases = [
        ("정상 배달앱 (S01)", "정상", d("data/S01_delivery_app.png"), 35500),
        ("금액 차이 (S05, 34,500원)", "추가 증빙 필요", d("data/S05_card_slip_app.png"), 34500),
        ("승인번호 없음 (S11)", "추가 증빙 필요", d("data/S11_paper_simple_no_approval.jpg"), 12000),
        ("주문확인서 (E20)", "추가 증빙 필요", d("data_eval/E20_kiosk_order.png"), 18000),
        ("90도 회전 (E12)", "정상", d("data_eval/E12_slip_rot90.png"), 33000),
        ("흐린 사진 (E28)", "담당자 확인", d("data_eval/E28_paper_blur_heavy.jpg"), 27000),
        ("이미지가 아닌 파일", "오류 안내", txt, 10000),
        ("승인금액 빈칸", "입력 안내", d("data/S01_delivery_app.png"), None),
        ("승인금액 음수", "입력 안내", d("data/S01_delivery_app.png"), -1000),
        (f"10MB 큰 사진 ({big_mb:.1f}MB)", "처리 또는 안내", big, 35500),
        ("같은 이미지 다시 제출 (S01)", "중복 제출 경고", d("data/S01_delivery_app.png"), 35500),
    ]
    only = sys.argv[1] if len(sys.argv) > 1 else ""   # 예: "큰 사진" → 그 시나리오만 다시 재고 CSV의 해당 줄만 바꾼다
    if only:
        cases = [c for c in cases if only in c[0]]
    rows = []
    for name, expected, path, approved in cases:
        t = time.time()
        try:
            out = client.predict(handle_file(path), approved, False, api_name="/check")
            wall = time.time() - t
            verdict = next((v for v in VERDICTS if v in str(out[0])), "?")
            meta = str(out[2])
            m = re.search(r"처리 시간 \*\*([\d.]+)초", meta)
            sec = float(m.group(1)) if m else None
            angle = re.search(r"방향 보정 (\d+)도", meta)
            note = ("중복 제출 경고" if "같은 이미지가 이전에" in meta else "") + (f" 회전 {angle.group(1)}도" if angle and angle.group(1) != "0" else "")
            saved = re.search(r"점검 이력 \*\*#(\d+)\*\*", meta)
            rows.append([name, expected, verdict, f"{sec:.1f}" if sec is not None else "", f"{wall:.1f}", note.strip(),
                         saved.group(1) if saved else ""])
        except Exception as e:
            wall = time.time() - t
            msg = str(e).strip().splitlines()[-1][:120] if str(e).strip() else type(e).__name__
            rows.append([name, expected, f"오류: {msg}", "", f"{wall:.1f}", type(e).__name__, ""])
        print(" | ".join(rows[-1]), flush=True)
    if only and os.path.exists(OUT):
        with open(OUT, encoding="utf-8-sig", newline="") as f:
            old = list(csv.reader(f))[1:]
        key = lambda r: re.sub(r" \(.*MB\)", "", r[0])
        new = {key(r): r for r in rows}
        rows = [new.pop(key(r), r) for r in old] + list(new.values())
    with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "expected", "actual", "server_sec", "roundtrip_sec", "note", "history_id"])
        w.writerows(rows)
    print("저장:", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    sys.exit(main())
