"""
웹서비스(app.py) 판정이 과제6 평가 결과(results/v2/*_results.csv)와 같은지 확인한다.

  python tools/check_app_regression.py              # 가상 영수증 58건 (server 검출)
  python tools/check_app_regression.py --det mobile  # 빠른 모드 (비교 대상: results/v2_mobile/)

- app.inspect_receipt()로 OCR부터 다시 실행한다(OCR 캐시를 쓰지 않음). 웹과 같은 경로이고, 처리 시간도 함께 잰다.
- 실제 영수증(data_real/)은 쓰지 않는다. 가상 영수증 세트(dev, eval, holdout, stress)만 쓴다.
- 결과: results/app_check_<det>.csv (판정·근거·시간), 화면에 불일치 목록과 요약
"""
import argparse
import csv
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import app  # noqa: E402  (ROOT로 이동하고 모델 캐시 경로를 설정함)
from virtual_data import check_rows  # noqa: E402

SETS = {"dev": ["samples.csv", "samples_fail.csv"], "eval": ["samples_eval.csv"],
        "holdout": ["samples_holdout.csv"], "stress": ["samples_stress.csv"]}


def read_csv(path):
    with open(path, encoding="utf-8-sig") as fp:
        return list(csv.DictReader(fp))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--det", choices=["server", "mobile"], default="server")
    a = ap.parse_args()
    ref_dir = os.path.join("results", "v2" if a.det == "server" else "v2_mobile")

    # 전체 목록을 먼저 읽어 경로를 모두 검사한 뒤에야 OCR을 돌린다
    samples, ref = [], {}
    for set_name, files in SETS.items():
        ref[set_name] = {r["sample_id"]: r for r in read_csv(os.path.join(ref_dir, f"{set_name}_results.csv"))}
        for f in files:
            samples += [dict(s, _set=set_name) for s in read_csv(f)]
    check_rows(samples)

    rows, diffs = [], []
    app.get_engine(a.det)
    for s in samples:
        set_name = s["_set"]
        r = app.inspect_receipt(s["image_file"], int(s["approved_amount"]), a.det)
        old = ref[set_name][s["sample_id"]]
        same = r["verdict"] == old["verdict"] and " / ".join(r["reasons"]) == old["reason"]
        row = {"set": set_name, "sample_id": s["sample_id"], "expected": s["expected_result"],
               "verdict_app": r["verdict"], "verdict_hw6": old["verdict"],
               "same_verdict": "O" if r["verdict"] == old["verdict"] else "X",
               "same_reason": "O" if same else "X", "angle": r["angle"], "sec": round(r["sec"], 2),
               "reason_app": " / ".join(r["reasons"])}
        rows.append(row)
        if not same:
            diffs.append(row)
        print(f"{s['sample_id']:<4} 정답={s['expected_result']:<9} 웹={r['verdict']:<9} "
              f"과제6={old['verdict']:<9} 판정{row['same_verdict']} 근거{row['same_reason']} {r['sec']:.1f}초",
              flush=True)

    out = os.path.join("results", f"app_check_{a.det}.csv")
    with open(out, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    secs = [r["sec"] for r in rows]
    n = len(rows)
    print("=" * 70)
    print(f"판정 일치 {sum(r['same_verdict'] == 'O' for r in rows)}/{n}, 근거까지 일치 {n - len(diffs)}/{n}")
    print(f"정답 일치 {sum(r['verdict_app'] == r['expected'] for r in rows)}/{n}")
    print(f"처리 시간 평균 {statistics.mean(secs):.2f}초, 중앙값 {statistics.median(secs):.2f}초, 최대 {max(secs):.2f}초")
    for d in diffs:
        print(f"  불일치 {d['sample_id']}: 웹 {d['verdict_app']} / 과제6 {d['verdict_hw6']} → {d['reason_app'][:80]}")
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
