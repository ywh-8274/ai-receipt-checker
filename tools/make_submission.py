"""
기말 제출용 ZIP 2개를 만든다: 소스코드 / 샘플 데이터

  python tools/make_submission.py    → dist/소스코드_영수증증빙점검.zip, dist/샘플데이터_영수증증빙점검.zip
  python tools/make_submission.py --cardcheck <CardCheck 저장소 폴더>   # 소스 ZIP에 cardcheck/도 넣기

- 둘 다 **git에 커밋된 파일만** 넣는다(git ls-files). .gitignore에 있는 실제 영수증(data_real/), OCR 캐시(cache/),
  모델 캐시(.runtime/), 비밀값(.env), 가상환경은 구조적으로 들어갈 수 없다. 커밋하지 않은 수정은 반영되지 않으므로
  커밋한 뒤 실행한다.
- 마지막에 ZIP 목록을 다시 검사한다: 금지 경로, 'real'이 들어간 이름(가린 그림 fig7_real_masked.png만 허용),
  키처럼 보이는 문자열(AIza…, sb_secret_, eyJ…, hf_…).
- --cardcheck: OCR API를 부르는 CardCheck(별도 저장소)도 그 저장소에 커밋된 파일만 cardcheck/ 아래에 넣는다.
  라이브러리 원본(vendor/), 배포 설정(.vercel), 비밀값(.env*), 개발 메모, 배포에서 뺀 파일은 넣지 않는다.
  경로는 내 PC마다 달라 인자로 받는다(공개 저장소에 개인 경로를 적지 않기 위해).
"""
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SOURCE_ZIP = os.path.join(DIST, "소스코드_영수증증빙점검.zip")
SAMPLE_ZIP = os.path.join(DIST, "샘플데이터_영수증증빙점검.zip")
SAMPLE_PREFIXES = ("data/", "data_eval/", "data_holdout/", "data_stress/", "results/v2/", "results/gemini/",
                   "results/llm_text/")
SAMPLE_FILES = {"samples.csv", "samples_fail.csv", "samples_eval.csv", "samples_holdout.csv", "samples_stress.csv",
                "output/S01_ocr.json", "output/S05_ocr.json", "output/S09_ocr.json",
                "tools/supabase_schema.sql", "report/final/데이터_설명.md", "results/app_scenarios_modal.csv"}
CARDCHECK_SKIP = re.compile(r"^(vendor|\.vercel|study-notes|demo-evidence)/|(^|/)\.env|^CLAUDE_CODE_PROMPT\.md$")
CARDCHECK_VENDOR = ["pdfjs/pdf.min.js", "pdfjs/pdf.worker.min.js", "tesseract/tesseract.min.js", "tesseract/worker.min.js",
                    "tesseract/tesseract-core-lstm.wasm.js", "tesseract/tesseract-core-simd-lstm.wasm.js",
                    "tesseract/lang/kor.traineddata.gz", "tesseract/lang/eng.traineddata.gz"]
CARDCHECK_NOTE = f"""CardCheck ─ 법인카드 증빙 보완 관리 프로토타입
배포: https://card-evidence-check.vercel.app  (가장 쉬운 확인 방법)

[이 서비스와의 연동]
- 배달 영수증 사진의 금액을 영수증 점검 서비스의 OCR API(/api/read)로 읽는다 (reader.js).
- 서버가 25초 안에 답하지 않으면 브라우저 안의 Tesseract.js로 읽는다.

[ZIP에서 뺀 것]
- vendor/ : 라이브러리 원본 8개 파일(약 14MB). pdf.js 3.11.174(pdfjs-dist), Tesseract.js 5.1.1과 한국어·영어 학습 데이터, 모두 Apache-2.0.
- 개발용 메모와 시연용 증빙(CLAUDE_CODE_PROMPT.md, demo-evidence/, study-notes/)

[내 PC에서 실행] 이 폴더에서 PowerShell로
1. vendor/ 받기 (배포 사이트에 올린 파일과 바이트까지 같다)
   foreach ($f in {", ".join(f'"{v}"' for v in CARDCHECK_VENDOR)}) {{ curl.exe -fsSL --create-dirs -o "vendor/$f" "https://card-evidence-check.vercel.app/vendor/$f" }}
2. python -m http.server 8081 --bind 127.0.0.1
3. 브라우저에서 http://127.0.0.1:8081 을 연다.
   OCR 서버는 배포 주소와 127.0.0.1:8081·localhost:8081에서 온 요청만 받으므로 포트를 8081로 맞춘다.

- vendor/가 없어도 화면, 점검 규칙, 사진 판독(OCR 서버)은 동작한다. PDF 판독과 서버가 안 될 때의 브라우저 OCR만 안 된다.
- index.html을 더블클릭(file://)하면 화면·규칙·PDF 판독은 되지만, 사진 판독은 브라우저가 막는다.
- 규칙 시험: node tests.js
"""
FORBIDDEN = re.compile(r"(^|/)(data_real|cache|\.runtime|\.gradio|dist)/|(^|/)\.env$|__pycache__")
ALLOWED_REAL = {"report/fig7_real_masked.png", "tools/make_real_fig.py"}   # 가린 그림, 가린 그림을 만드는 코드
SECRET = re.compile(rb"AIza[A-Za-z0-9_\-]{30,}|sb_secret_[A-Za-z0-9_\-]{10,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}|hf_[A-Za-z0-9]{30,}")


def tracked_files(root=ROOT):
    out = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z"], cwd=root, capture_output=True,
                         check=True).stdout
    return [p.decode("utf-8") for p in out.split(b"\0") if p]


def check(names, zpath):
    bad = [n for n in names if FORBIDDEN.search(n) or ("real" in n.lower() and n not in ALLOWED_REAL)]
    if bad:
        raise SystemExit(f"{zpath}: 넣으면 안 되는 파일 {bad}")
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            if SECRET.search(z.read(n)):
                raise SystemExit(f"{zpath}: 키처럼 보이는 문자열이 있음 → {n}")


def write_zip(zpath, names, top, extra=None):
    """extra: (다른 저장소 폴더, 그 안의 파일 목록, ZIP 안 하위 폴더 이름, 안내문)"""
    if os.path.exists(zpath):
        os.remove(zpath)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.write(os.path.join(ROOT, n), f"{top}/{n}")
        if extra:
            xroot, xnames, sub, note = extra
            for n in xnames:
                z.write(os.path.join(xroot, n), f"{top}/{sub}/{n}")
            z.writestr(f"{top}/{sub}/ZIP_안내.txt", note)
            names = names + [f"{sub}/{n}" for n in xnames]
    check(names, zpath)
    print(f"{os.path.relpath(zpath, ROOT)}: {len(names)}개 파일, {os.path.getsize(zpath) / 1e6:.1f}MB")


def main():
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
    if dirty.strip():
        print("주의: 커밋하지 않은 변경이 있습니다. ZIP에는 커밋된 내용이 아니라 지금 폴더의 파일이 들어가지만,"
              " 새 파일은 커밋해야 목록에 포함됩니다.\n" + dirty)
    os.makedirs(DIST, exist_ok=True)
    files = tracked_files()
    extra = None
    if "--cardcheck" in sys.argv:
        cc = os.path.abspath(sys.argv[sys.argv.index("--cardcheck") + 1])
        cc_files = [f for f in tracked_files(cc) if not CARDCHECK_SKIP.search(f)]
        extra = (cc, cc_files, "cardcheck", CARDCHECK_NOTE)
        print(f"CardCheck {len(cc_files)}개 파일을 cardcheck/에 넣음")
    write_zip(SOURCE_ZIP, files, "ai-receipt-checker", extra)
    write_zip(SAMPLE_ZIP, [f for f in files if f.startswith(SAMPLE_PREFIXES) or f in SAMPLE_FILES], "sample_data")


if __name__ == "__main__":
    main()
