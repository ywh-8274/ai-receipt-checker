"""
LLM 보조 검토 실험(실험 B)에 쓸 OCR 글자를 뽑는다 ─ 가상 영수증 58건

  python tools/extract_ocr_lines.py     → results/llm_text/ocr_lines.jsonl

- 웹서비스와 같은 경로(app.inspect_receipt, server 검출)로 OCR과 규칙 판정을 다시 실행한다. OCR 캐시(cache/)는 쓰지 않는다.
- 가상 영수증 세트(dev, eval, holdout, stress)만 쓴다. 실제 영수증(data_real/)은 읽지 않는다.
- 한 줄에 한 건: 줄별 글자, 규칙 판정·근거, 규칙이 뽑은 총액·승인번호. 제미나이에는 이 '글자'만 보낸다(사진은 보내지 않음).
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import app  # noqa: E402  (ROOT로 이동하고 모델 캐시 경로를 설정함)
from virtual_data import check_rows  # noqa: E402

SETS = {"dev": ["samples.csv", "samples_fail.csv"], "eval": ["samples_eval.csv"],
        "holdout": ["samples_holdout.csv"], "stress": ["samples_stress.csv"]}
OUT = os.path.join("results", "llm_text", "ocr_lines.jsonl")


def main():
    # 전체 목록을 먼저 읽어 경로를 모두 검사한 뒤에야 OCR을 돌리고 결과 파일을 만든다
    rows = []
    for set_name, files in SETS.items():
        for f in files:
            with open(f, encoding="utf-8-sig") as fp:
                rows += [dict(s, _set=set_name) for s in csv.DictReader(fp)]
    check_rows(rows)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    app.get_engine("server")
    n = 0
    with open(OUT, "w", encoding="utf-8") as out:
        for s in rows:
            r = app.inspect_receipt(s["image_file"], int(s["approved_amount"]), "server")
            lines = [" ".join(t for t, _, _ in line) for line in r["lines"]]
            rec = {"sample_id": s["sample_id"], "set": s["_set"], "approved": int(s["approved_amount"]),
                   "expected": s["expected_result"], "verdict": r["verdict"], "reasons": r["reasons"],
                   "total": (r["fields"].get("총액") or [None])[0],   # (값, 신뢰도, 원문, 형식OK)
                   "approval_no": r["fields"].get("승인번호"),
                   "angle": r["angle"], "lines": lines}
            out.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            out.flush()
            n += 1
            print(f"{s['sample_id']:<4} 규칙={r['verdict']:<9} 줄 {len(lines):>2}개 {r['sec']:.1f}초", flush=True)
    print(f"저장: {OUT} ({n}건)")


if __name__ == "__main__":
    main()
