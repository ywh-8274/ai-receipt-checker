# 과제6 보고서 PDF 만들기: Word 파일을 먼저 만든 뒤, 설치된 Microsoft Word로 PDF로 변환한다.
# (Word 파일과 PDF의 내용·쪽 나눔이 같아지도록 한 가지 원본에서 만든다)
# 실행: python tools/build_report_pdf.py   (필요: pip install python-docx, Microsoft Word)
import pathlib
import runpy
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORT = ROOT / "report"
NAME = "과제6)AI 모델 평가 및 개선_2026116772_양우희"
DOCX, PDF = REPORT / f"{NAME}.docx", REPORT / f"{NAME}.pdf"

runpy.run_path(str(ROOT / "tools" / "build_report_docx.py"), run_name="__main__")
before = PDF.stat().st_mtime if PDF.exists() else 0
ps = (
    "$w = New-Object -ComObject Word.Application; $w.Visible = $false; "
    "try { $d = $w.Documents.Open($env:SRC_DOCX, $false, $true); "
    "$d.ExportAsFixedFormat($env:OUT_PDF, 17); $d.Close([ref]0) } finally { $w.Quit() }"
)
env = dict(__import__("os").environ, SRC_DOCX=str(DOCX), OUT_PDF=str(PDF))
subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, env=env, timeout=300)
if not PDF.exists() or PDF.stat().st_mtime == before:
    raise SystemExit("PDF가 새로 저장되지 않았습니다. PDF를 연 프로그램을 닫고 다시 실행하세요.")
print("저장:", PDF.relative_to(ROOT))
