# 과제6 보고서용 그림·비교표 생성: results/v1, results/v2 (+ v2_mobile) → report/
# 실행: python tools/make_report_figs.py
import csv
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
from matplotlib import font_manager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
OUT = "report"
os.makedirs(OUT, exist_ok=True)
font_manager.fontManager.addfont("C:/Windows/Fonts/malgun.ttf")
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False

V1, V2 = "#9aa4b1", "#2f6fdb"
SET_NAMES = {"dev": "기존 14건\n(과제5)", "eval": "평가셋 28건\n(분석·개선용)", "holdout": "홀드아웃 10건\n(회귀 재평가 포함)",
             "stress": "스트레스 6건\n(개선 후 제작)"}
LABELS = ["정상", "추가 증빙 필요", "담당자 확인"]


def load(v):
    p = f"results/{v}/metrics.json"
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


m1, m2, mm = load("v1"), load("v2"), load("v2_mobile")
sets = [s for s in ["dev", "eval", "holdout", "stress"] if s in m1 and s in m2]

# 1) 세트별 정확도 + 잘못된 정상
fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
x = range(len(sets))
w = 0.36
for ax, key, title in [(axes[0], "accuracy", "정답 일치율 (정확도)"), (axes[1], "false_ok", "잘못된 정상 (건) — 가장 위험한 오류")]:
    a = [m1[s][key] if key != "false_ok" else len(m1[s][key]) for s in sets]
    b = [m2[s][key] if key != "false_ok" else len(m2[s][key]) for s in sets]
    r1 = ax.bar([i - w / 2 for i in x], a, w, label="v1 (과제5)", color=V1)
    r2 = ax.bar([i + w / 2 for i in x], b, w, label="v2 (개선)", color=V2)
    for rects, vals in [(r1, a), (r2, b)]:
        for rc, v in zip(rects, vals):
            ax.text(rc.get_x() + rc.get_width() / 2, rc.get_height(), f"{v:.0%}" if key == "accuracy" else str(v),
                    ha="center", va="bottom", fontsize=10)
    ax.set_xticks(list(x)); ax.set_xticklabels([SET_NAMES[s] for s in sets], fontsize=9)
    ax.set_title(title, fontsize=12)
    ax.spines[["top", "right"]].set_visible(False)
    if key == "accuracy":
        ax.set_ylim(0, 1.15); ax.set_yticks([0, .25, .5, .75, 1]); ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
    else:
        ax.set_ylim(0, max(a + b + [1]) + 1)
        ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
axes[0].legend(frameon=False, loc="upper right")
fig.tight_layout()
fig.savefig(f"{OUT}/fig1_accuracy_falseok.png", dpi=160)

# 2) 평가셋 범주별 정답 수
cats = ["열화", "새 양식", "함정", "담당자 확인"]
fig, ax = plt.subplots(figsize=(8, 3.8))
def frac(m, c):
    s = m["eval"]["by_category"].get(c, "0/0").split("/")
    return int(s[0]), int(s[1])
a = [frac(m1, c) for c in cats]; b = [frac(m2, c) for c in cats]
r1 = ax.bar([i - w / 2 for i in range(4)], [p / q for p, q in a], w, color=V1, label="v1")
r2 = ax.bar([i + w / 2 for i in range(4)], [p / q for p, q in b], w, color=V2, label="v2")
for rects, vals in [(r1, a), (r2, b)]:
    for rc, (p, q) in zip(rects, vals):
        ax.text(rc.get_x() + rc.get_width() / 2, rc.get_height(), f"{p}/{q}", ha="center", va="bottom", fontsize=10)
ax.set_xticks(range(4)); ax.set_xticklabels(["열화(흐림·회전 등)", "새 양식(라벨 변형)", "함정(서류 종류)", "담당자 확인 정답"])
ax.set_ylim(0, 1.18); ax.set_yticks([]); ax.spines[["top", "right", "left"]].set_visible(False)
ax.set_title("평가셋 28건 — 범주별 정답 수", fontsize=12); ax.legend(frameon=False)
fig.tight_layout(); fig.savefig(f"{OUT}/fig2_eval_by_category.png", dpi=160)

# 3) 혼동행렬 (평가셋+홀드아웃 합계)
fig, axes = plt.subplots(1, 2, figsize=(10, 4))
for ax, m, name in [(axes[0], m1, "v1"), (axes[1], m2, "v2")]:
    mat = [[sum(m[s]["confusion"][e][p] for s in ["eval", "holdout"]) for p in LABELS] for e in LABELS]
    ax.imshow(mat, cmap="Blues", vmin=0, vmax=max(max(r) for r in mat))
    for i in range(3):
        for j in range(3):
            ax.text(j, i, mat[i][j], ha="center", va="center", fontsize=13,
                    color="white" if mat[i][j] > 10 else "black", weight="bold" if i == j else None)
    ax.set_xticks(range(3)); ax.set_xticklabels(LABELS, fontsize=9)
    ax.set_yticks(range(3)); ax.set_yticklabels(LABELS, fontsize=9)
    ax.set_xlabel("프로그램 판정"); ax.set_ylabel("정답")
    ax.set_title(f"{name} — 평가셋+홀드아웃 38건", fontsize=12)
fig.tight_layout(); fig.savefig(f"{OUT}/fig3_confusion.png", dpi=160)

# 4) 사례별 비교표 (v1 vs v2)
rows = []
for s in sets:
    r1 = {r["sample_id"]: r for r in csv.DictReader(open(f"results/v1/{s}_results.csv", encoding="utf-8-sig"))}
    r2 = {r["sample_id"]: r for r in csv.DictReader(open(f"results/v2/{s}_results.csv", encoding="utf-8-sig"))}
    for sid in r1:
        a, b = r1[sid], r2[sid]
        change = "유지(정답)" if a["match"] == b["match"] == "O" else "유지(오답)" if a["match"] == b["match"] else \
                 "개선" if b["match"] == "O" else "악화"
        rows.append({"set": s, "sample_id": sid, "category": a["category"], "expected": a["expected"],
                     "v1": a["verdict"], "v2": b["verdict"], "change": change,
                     "v1_reason": a["reason"], "v2_reason": b["reason"], "v1_sec": a["sec"], "v2_sec": b["sec"]})
with open(f"{OUT}/compare_v1_v2.csv", "w", newline="", encoding="utf-8-sig") as fp:
    wr = csv.DictWriter(fp, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)

# 5) 요약 표 (markdown)
lines = ["| 세트 | 건수 | 정확도 v1 → v2 | macro-F1 v1 → v2 | 잘못된 정상 v1 → v2 | 담당자 확인 비율 v1 → v2 | 평균 추론(초) v1 → v2 |",
         "|---|---|---|---|---|---|---|"]
for s in sets:
    a, b = m1[s], m2[s]
    lines.append(f"| {SET_NAMES[s].replace(chr(10), ' ')} | {a['n']} | {a['accuracy']:.0%} → {b['accuracy']:.0%} | "
                 f"{a['macro_f1']:.2f} → {b['macro_f1']:.2f} | {len(a['false_ok'])} → {len(b['false_ok'])} | "
                 f"{a['review_rate']:.0%} → {b['review_rate']:.0%} | {a['avg_sec']} → {b['avg_sec']} |")
if mm:
    lines += ["", "| 세트 | v2 server 검출: 정확도 / 평균 초 | v2 mobile 검출: 정확도 / 평균 초 |", "|---|---|---|"]
    for s in sets:
        if s in mm:
            lines.append(f"| {SET_NAMES[s].replace(chr(10), ' ')} | {m2[s]['accuracy']:.0%} / {m2[s]['avg_sec']} | "
                         f"{mm[s]['accuracy']:.0%} / {mm[s]['avg_sec']} |")
open(f"{OUT}/summary_table.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines))
print("저장:", OUT)
