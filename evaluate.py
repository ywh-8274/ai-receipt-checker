"""
과제6 평가 스크립트: 같은 테스트셋으로 v1(과제5 원본)과 v2(개선판)를 평가한다.

  python evaluate.py --version v1 --sets dev,eval
  python evaluate.py --version v2 --sets dev,eval,holdout

- dev     : samples.csv + samples_fail.csv (과제5의 14건, 규칙을 만들 때 본 데이터)
- eval    : samples_eval.csv (과제6에서 새로 만든 28건, 오류 분석·개선에 사용)
- holdout : samples_holdout.csv (10건, 개선이 끝난 뒤 한 번만 실행하는 검증용)

OCR 결과는 cache/ocr_<설정>/ 에 저장해 두고 다시 쓴다. 같은 OCR 설정이면 v1과 v2가 완전히 같은
모델 출력을 받으므로, 결과 차이는 규칙(후처리) 변경 때문임을 보장할 수 있다.
결과: results/<version>/<set>_results.csv, results/<version>/metrics.json
      (--det mobile → results/<version>_mobile, --threshold를 기본값과 다르게 주면 → results/<version>_thr<값>)

[검토] Claude Code 코드 검토에서 나온 문제 반영
  - 기준값(--threshold)을 바꿔 실행해도 기본 결과 폴더를 덮어쓰지 않음
  - metrics.json의 세트마다 실행 조건(meta: 코드 지문, OCR 설정, 기준값)을 기록 → 서로 다른 코드로 만든
    세트 결과가 한 파일에 섞여도 알아볼 수 있음
  - OCR 캐시에 이미지 경로와 지문(sha1)을 기록하고, 이미지가 바뀌었으면 옛 판독 결과를 쓰지 않고 다시 판독
    (예전 캐시는 처음 쓸 때 지문을 기록). --refresh로 캐시를 무시하고 다시 판독할 수 있음
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if os.path.isdir(os.path.join(ROOT, ".runtime")):
    os.environ["USERPROFILE"] = os.path.join(ROOT, ".runtime")  # 모델 캐시 권한 문제 우회 (과제5와 동일)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

LABELS = ["정상", "추가 증빙 필요", "담당자 확인"]
SETS = {"dev": ["samples.csv", "samples_fail.csv"], "eval": ["samples_eval.csv"],
        "holdout": ["samples_holdout.csv"], "stress": ["samples_stress.csv"],
        "real": ["data_real/samples_real.csv"]}  # 실제 영수증 (카드번호·승인번호 포함 → git·ZIP 제외)
MODULES = {"v1": "v1/main_v1.py", "v2": "main.py"}


def load_module(version):
    spec = importlib.util.spec_from_file_location(f"checker_{version}", MODULES[version])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def file_sha1(path):
    with open(path, "rb") as fp:
        return hashlib.sha1(fp.read()).hexdigest()


def save_json(path, obj, **kw):
    """중간에 멈춰도 깨진 파일이 남지 않도록 임시 파일에 쓴 뒤 바꿔 넣는다."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, **kw)
    os.replace(tmp, path)


def read_samples(files):
    out = []
    for f in files:
        with open(f, encoding="utf-8-sig") as fp:
            out += list(csv.DictReader(fp))
    return out


def metrics(rows):
    n = len(rows)
    per, raw_f1 = {}, {}
    for lab in LABELS:
        tp = sum(r["expected"] == lab and r["verdict"] == lab for r in rows)
        fp = sum(r["expected"] != lab and r["verdict"] == lab for r in rows)
        fn = sum(r["expected"] == lab and r["verdict"] != lab for r in rows)
        p = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * rc / (p + rc) if p + rc else 0.0
        raw_f1[lab] = f1   # macro-F1은 반올림 전 값으로 평균 (Codex 교차 검토 반영)
        per[lab] = {"precision": round(p, 3), "recall": round(rc, 3), "f1": round(f1, 3),
                    "support": tp + fn}
    present = [lab for lab in LABELS if per[lab]["support"] > 0]
    conf = {e: {v: sum(r["expected"] == e and r["verdict"] == v for r in rows) for v in LABELS} for e in LABELS}
    return {
        "n": n,
        "accuracy": round(sum(r["match"] == "O" for r in rows) / n, 3) if n else 0,
        "macro_f1": round(sum(raw_f1[l] for l in present) / len(present), 3) if present else 0,
        "per_class": per,
        "false_ok": [r["sample_id"] for r in rows if r["verdict"] == "정상" and r["expected"] != "정상"],
        "ok_to_review": [r["sample_id"] for r in rows if r["expected"] == "정상" and r["verdict"] == "담당자 확인"],
        "missed_ok": [r["sample_id"] for r in rows if r["expected"] == "정상" and r["verdict"] == "추가 증빙 필요"],
        "review_rate": round(sum(r["verdict"] == "담당자 확인" for r in rows) / n, 3) if n else 0,
        "avg_sec": round(sum(r["sec"] for r in rows) / n, 2) if n else 0,
        "confusion": conf,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=list(MODULES), required=True)
    ap.add_argument("--sets", default="dev,eval")
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--det", choices=["server", "mobile"], default="server",
                    help="v2 검출 모델 실험 (결과 폴더: results/v2_mobile)")
    ap.add_argument("--refresh", action="store_true",
                    help="OCR 캐시를 쓰지 않고 다시 판독 (캐시는 새 판독 결과로 바뀜)")
    a = ap.parse_args()

    os.environ["RECEIPT_DET"] = a.det
    mod = load_module(a.version)
    ocr_key = getattr(mod, "OCR_KEY", "base")
    cache_dir = os.path.join("cache", f"ocr_{ocr_key}")
    os.makedirs(cache_dir, exist_ok=True)
    thr = a.threshold if a.threshold is not None else mod.CONF_THRESHOLD
    run = None
    # [검토] 기준값을 바꿔 실행하면 기본 결과를 덮어쓰지 않도록 폴더를 나눔 (예: results/v2_thr0.9)
    out_dir = os.path.join("results", a.version + ("" if a.det == "server" else "_" + a.det)
                           + ("" if thr == mod.CONF_THRESHOLD else f"_thr{thr}"))
    os.makedirs(out_dir, exist_ok=True)
    mpath = os.path.join(out_dir, "metrics.json")
    all_metrics = {}
    if os.path.exists(mpath):
        with open(mpath, encoding="utf-8") as fp:
            all_metrics = json.load(fp)
    # [검토] 세트마다 어떤 코드·설정으로 만든 결과인지 기록
    meta = {"module": MODULES[a.version], "module_sha1": file_sha1(MODULES[a.version])[:12],
            "evaluate_sha1": file_sha1(os.path.join(ROOT, "evaluate.py"))[:12],
            "ocr_key": ocr_key, "det": a.det, "threshold": thr}

    for set_name in a.sets.split(","):
        rows = []
        for s in read_samples(SETS[set_name]):
            img = s["image_file"]
            cpath = os.path.join(cache_dir, os.path.basename(img) + ".json")
            sha = file_sha1(img)
            c = None
            if os.path.exists(cpath) and not a.refresh:
                with open(cpath, encoding="utf-8") as fp:
                    c = json.load(fp)
                # [검토] 캐시 이름이 파일 이름뿐이므로, 다른 폴더의 같은 이름 이미지나 다시 만든 이미지에
                #        옛 판독 결과를 쓰지 않도록 경로와 지문을 확인
                if c.get("image", img) != img:
                    sys.exit(f"캐시 이름 충돌: {cpath} 는 {c['image']} 의 판독 결과인데 {img} 에도 쓰이려 함 "
                             f"→ 이미지 파일 이름을 바꾸세요")
                if c.get("sha1", sha) != sha:
                    print(f"  ! {img}: 캐시를 만든 뒤 이미지가 바뀜 → 다시 판독")
                    c = None
                elif "sha1" not in c:   # 지문이 없는 예전 캐시: 처음 쓸 때 기록
                    c.update(image=img, sha1=sha)
                    save_json(cpath, c)
            if c is None:
                if run is None:
                    t0 = time.time()
                    run = mod.load_engine("paddle")
                    print(f"모델 로딩 {time.time() - t0:.1f}초 (OCR 설정: {ocr_key})")
                t0 = time.time()
                items = run(img)
                c = {"sec": round(time.time() - t0, 2), "angle": getattr(run, "last_angle", 0),
                     "items": [list(it) for it in items], "image": img, "sha1": sha}
                save_json(cpath, c)
            items = [tuple(x) for x in c["items"]]
            approved = int(s["approved_amount"])
            if hasattr(mod, "analyze"):
                verdict, reasons, fields, _ = mod.analyze(items, approved, thr)
            else:
                verdict, reasons, fields, _ = mod.judge(mod.group_lines(items), approved, thr)
            tot = fields.get("총액")
            r = {"sample_id": s["sample_id"], "category": s.get("category", "기본"),
                 "expected": s["expected_result"], "verdict": verdict,
                 "match": "O" if verdict == s["expected_result"] else "X",
                 "total_read": tot[2] if tot else "", "total_conf": round(tot[1], 3) if tot else "",
                 "approval": fields.get("승인번호") or "", "sec": c["sec"], "reason": " / ".join(reasons)}
            rows.append(r)
            print(f"[{a.version}] {r['sample_id']:<4} 정답={r['expected']:<9} 판정={verdict:<9} {r['match']}  {r['reason'][:90]}")

        with open(os.path.join(out_dir, f"{set_name}_results.csv"), "w", newline="", encoding="utf-8-sig") as fp:
            w = csv.DictWriter(fp, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        m = metrics(rows)
        m["by_category"] = {}
        for cat in sorted({r["category"] for r in rows}):
            sub = [r for r in rows if r["category"] == cat]
            m["by_category"][cat] = f"{sum(r['match'] == 'O' for r in sub)}/{len(sub)}"
        m["meta"] = meta
        all_metrics[set_name] = m
        print("-" * 70)
        print(f"{a.version} / {set_name}: 정확도 {m['accuracy']:.3f}  macro-F1 {m['macro_f1']:.3f}  "
              f"잘못된 정상 {len(m['false_ok'])}건 {m['false_ok']}  담당자 확인 비율 {m['review_rate']:.2f}  "
              f"평균 추론 {m['avg_sec']}초")
        for lab, v in m["per_class"].items():
            print(f"   {lab:<9} P={v['precision']:.2f} R={v['recall']:.2f} F1={v['f1']:.2f} (n={v['support']})")
        print(f"   범주별 정답: {m['by_category']}")
        print("=" * 70)

    save_json(mpath, all_metrics, indent=1)
    print(f"저장: {out_dir}/")


if __name__ == "__main__":
    main()
