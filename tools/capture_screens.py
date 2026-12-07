"""
웹서비스 화면 캡처 (PPT·제출용). 실행 중인 서버에 접속해 시나리오별로 전체 화면을 저장한다.

  python app.py                                   # 먼저 서버 실행 (또는 배포 URL 사용)
  python tools/capture_screens.py                 # → report/final/screens/*.png
  python tools/capture_screens.py --history       # DB 연결 후: 업로드 점검 + 점검 이력 탭 + 담당자 처리까지
  python tools/capture_screens.py --url <배포 URL>  # 예: Modal 배포 주소

- 브라우저는 Windows에 설치된 Edge를 Playwright로 조종한다(브라우저를 따로 내려받지 않음).
- 화면에 쓰는 영수증은 모두 가상 영수증이다.
"""
import argparse
import os
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "report", "final", "screens")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# (파일 이름, 예시 버튼 글자) ─ app.py의 EXAMPLES 라벨 앞부분
EXAMPLE_SHOTS = [
    ("02_정상_배달앱", "배달앱 영수증"),
    ("03_정상_매출전표", "카드 매출전표 · 공급가액"),
    ("04_추가증빙_금액차이", "같은 전표, 승인금액"),
    ("05_추가증빙_승인번호없음", "승인번호 없는 간이영수증"),
    ("06_추가증빙_주문확인서", "주문확인서("),
    ("07_추가증빙_취소전표", "승인취소 전표"),
    ("08_정상_기울기보정", "7도 기울어진"),
    ("09_정상_회전재판독", "90도 돌아간"),
    ("10_담당자확인_외화", "외화(USD)"),
    ("11_담당자확인_흔들림", "심하게 흔들린"),
]
UPLOAD = ("data_holdout/H08_slip_diff.png", 55000)   # 예시에 없는 가상 영수증을 직접 올리는 장면


def wait_result(page, before, timeout=300):
    """#meta 글자가 바뀌고 처리 중 표시가 사라질 때까지 기다린다."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        meta = page.locator("#meta").inner_text()
        busy = page.locator(".progress-text, .eta-bar").count()
        if meta.strip() and meta != before and not busy:
            page.wait_for_timeout(800)   # 박스 그림 표시 대기
            return time.time() - t0
        page.wait_for_timeout(500)
    raise TimeoutError("결과가 나오지 않음")


def shot(page, name):
    path = os.path.join(OUT, f"{name}.png")
    page.screenshot(path=path, full_page=True)
    print(f"  저장 {os.path.relpath(path, ROOT)}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:7860")
    ap.add_argument("--history", action="store_true", help="DB 연결 후 업로드·이력·담당자 처리 화면")
    ap.add_argument("--only", help="이 글자가 들어간 시나리오만 (예: 02)")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5, locale="ko-KR")
        page.goto(a.url, wait_until="networkidle")
        page.wait_for_selector("#run-btn", timeout=120000)
        if not a.only or "01" in a.only:
            shot(page, "01_첫화면")

        for name, label in EXAMPLE_SHOTS:
            if a.only and a.only not in name:
                continue
            before = page.locator("#meta").inner_text()
            page.get_by_text(label, exact=False).first.click()
            sec = wait_result(page, before)
            verdict = page.locator("#verdict").inner_text().split("\n")
            print(f"{name}: {verdict[1] if len(verdict) > 1 else verdict} ({sec:.1f}초)", flush=True)
            page.evaluate("window.scrollTo(0, 0)")
            shot(page, name)

        if a.history:
            # 직접 올리기 → [점검하기] → 이력 저장
            rm = page.locator("#receipt-image button[aria-label='Remove Image'], "
                              "#receipt-image button[aria-label='이미지 지우기']")
            if rm.count():   # 예시를 먼저 눌렀을 때만 이미지가 있음 (--only 12로 이력 화면만 찍을 때는 없음)
                rm.first.click(timeout=5000)
            page.locator("#receipt-image input[type=file]").set_input_files(os.path.join(ROOT, UPLOAD[0]))
            page.locator("#approved input").fill(str(UPLOAD[1]))
            before = page.locator("#meta").inner_text()
            page.locator("#run-btn").click()
            sec = wait_result(page, before)
            print(f"12_직접올리기: {page.locator('#meta').inner_text()[-60:]} ({sec:.1f}초)", flush=True)
            page.evaluate("window.scrollTo(0, 0)")
            shot(page, "12_직접올리기_이력저장")

            page.get_by_role("tab", name="점검 이력").click()
            page.wait_for_function("document.querySelector('#hist-stats').innerText.includes('전체')", timeout=30000)
            page.wait_for_timeout(800)
            shot(page, "13_점검이력")
            page.locator("#hist-filter input").click()
            page.get_by_role("option", name="확인 대기").click()
            page.wait_for_timeout(2000)
            shot(page, "14_확인대기_목록")
        browser.close()


if __name__ == "__main__":
    main()
