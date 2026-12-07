"""
범용 AI(제미나이) 대 우리 서비스(PaddleOCR + 규칙) 비교 실험 ─ 가상 영수증 58건

  python tools/gemini_compare.py --list-models                      # 내 키로 쓸 수 있는 모델 이름
  python tools/gemini_compare.py --model <모델> --dry-run            # 네트워크 없이 보낼 내용만 점검 (키 불필요)
  python tools/gemini_compare.py --model <모델> --run 1 [--batch 5] [--rpm 5]
  python tools/gemini_compare.py --model <모델> --run 2              # 같은 질문을 한 번 더 (일관성 확인)
  python tools/extract_ocr_lines.py                                   # 실험 B 준비: OCR 글자 뽑기
  python tools/gemini_compare.py --model <모델> --mode text --run 1  # 실험 B: 사진 없이 OCR 글자만 보냄 (보조 검토)
  python tools/gemini_compare.py --model <모델> --report             # 비교표 → results/gemini/<모델>/summary.md

- 실험 A(--mode image): 범용 AI 서비스처럼 사진을 그대로 물었을 때와 우리 서비스를 비교한다.
- 실험 B(--mode text): LLM을 '보조 검토자'로 붙였을 때 규칙이 틀린 건을 경고로 잡는지, 맞은 건에 괜한 경고를 띄우는지 잰다.

- 키: 환경변수 GEMINI_API_KEY 또는 저장소 폴더의 .env(git 제외). 키 값은 어디에도 출력하지 않는다.
- 보내는 것: 가상 영수증 이미지(data/, data_eval/, data_holdout/, data_stress/)와 승인금액뿐이다.
  실제 영수증(data_real/)과 OCR 캐시(cache/)는 읽지 않는다. 무료 등급에서는 보낸 내용이 구글 제품 개선에
  쓰이고 사람이 볼 수 있으므로 실제 영수증은 절대 보내지 않는다.
- 질문: 담당자가 범용 AI에 사진을 올리고 회사 기준(report/final/데이터_설명.md의 판정 정의)을 붙여 묻는 상황.
  우리 서비스 판정은 results/v2/*_results.csv(과제6 결과. 웹 경로 회귀 확인에서 58/58 같음)를 쓴다.
- 한도(429)에 걸리면 받은 데까지 저장하고 멈춘다. 다시 실행하면 이미 받은 건은 건너뛴다.
"""
import argparse
import base64
import csv
import glob
import json
import os
import re
import sys
import time

import httpx

from virtual_data import check_rows   # 가상 영수증 폴더 밖 경로('..'·절대경로·링크·real)를 보내기 전에 모두 막는다

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results", "gemini")
API = "https://generativelanguage.googleapis.com/v1beta"
SETS = [("dev", ["samples.csv", "samples_fail.csv"], "results/v2/dev_results.csv"),
        ("eval", ["samples_eval.csv"], "results/v2/eval_results.csv"),
        ("holdout", ["samples_holdout.csv"], "results/v2/holdout_results.csv"),
        ("stress", ["samples_stress.csv"], "results/v2/stress_results.csv")]
VERDICTS = ["정상", "추가 증빙 필요", "담당자 확인"]
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

RULES = """당신은 회사의 법인카드 경비 정산 담당자를 돕습니다.
영수증 이미지가 카드 승인금액에 대한 결제 증빙으로 적합한지 아래 회사 기준으로 판정하세요.

판정 (셋 중 하나):
- 정상: 카드 승인번호가 있고, 금액 계산(공급가액 + 부가세, 또는 주문금액 + 배달비 - 할인)이 맞고, 총 결제금액이 카드 승인금액과 같음
- 추가 증빙 필요: 승인번호가 없음, 결제 증빙이 아닌 서류(주문확인서·견적서 등), 취소 전표, 총 결제금액과 승인금액이 다름
- 담당자 확인: 흐림·잘림으로 읽기 어려움, 외화 결제, 계산이 맞지 않음 등 자동으로 판단하기 어려움

항목:
- total: 영수증의 총 결제금액(원, 정수). 읽을 수 없으면 null
- approval_no: 카드 승인번호. 없으면 null
- doc_type: 서류 종류 (예: 카드 매출전표, 배달앱 영수증, 주문확인서, 취소 전표)
- reason: 판정 근거 한 문장"""

TEXT_RULES = RULES.replace("영수증 이미지가", "영수증을 OCR로 읽은 글자(줄 단위)를 보고, 이 영수증이").replace(
    "흐림·잘림으로 읽기 어려움", "글자가 깨지거나 빠져 읽기 어려움")
TEXT_FILE = os.path.join(ROOT, "results", "llm_text", "ocr_lines.jsonl")

ITEM = {"type": "OBJECT", "properties": {
    "verdict": {"type": "STRING", "enum": VERDICTS},
    "total": {"type": "INTEGER", "nullable": True},
    "approval_no": {"type": "STRING", "nullable": True},
    "doc_type": {"type": "STRING"},
    "reason": {"type": "STRING"}},
    "required": ["verdict", "total", "approval_no", "doc_type", "reason"]}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class QuotaStop(Exception):
    pass


def to_int(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = re.sub(r"[^\d\-]", "", str(v))
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def load_key():
    if not os.environ.get("GEMINI_API_KEY"):
        path = os.path.join(ROOT, ".env")
        if os.path.exists(path):
            with open(path, encoding="utf-8-sig") as fp:
                for line in fp:
                    m = re.match(r"\s*GEMINI_API_KEY\s*=\s*(.*)$", line)
                    if m:
                        os.environ["GEMINI_API_KEY"] = m.group(1).strip().strip('"').strip("'")
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise SystemExit("GEMINI_API_KEY가 없습니다. 저장소 폴더의 .env에 GEMINI_API_KEY=... 한 줄을 넣으세요.")
    return key


def cases():
    """가상 58건과 우리 서비스(v2) 판정. 허용 폴더 밖의 이미지가 섞이면 멈춘다."""
    out = []
    for name, csvs, res in SETS:
        with open(os.path.join(ROOT, res), encoding="utf-8-sig", newline="") as fp:
            ours = {r["sample_id"]: r for r in csv.DictReader(fp)}
        for c in csvs:
            with open(os.path.join(ROOT, c), encoding="utf-8-sig", newline="") as fp:
                rows = list(csv.DictReader(fp))
            for r in rows:
                o = ours.get(r["sample_id"], {})
                out.append({"sample_id": r["sample_id"], "set": name, "image_file": r["image_file"],
                            "approved": int(r["approved_amount"]), "expected": r["expected_result"],
                            "expected_total": to_int(r.get("expected_total")),
                            "category": o.get("category") or r.get("category") or "",
                            "ours": o.get("verdict", ""), "ours_total": to_int(o.get("total_read"))})
    check_rows(out)   # 전체를 먼저 검사: 하나라도 어긋나면 아무것도 보내기 전에 멈춘다
    for c in out:
        c["image"] = c.pop("image_file")
    return out


def ocr_lines():
    """실험 B: tools/extract_ocr_lines.py가 만든 줄별 글자와 규칙 결과"""
    if not os.path.exists(TEXT_FILE):
        raise SystemExit("OCR 글자 파일이 없습니다. 먼저 python tools/extract_ocr_lines.py 를 실행하세요.")
    return load_run(TEXT_FILE)


def build_text_body(batch, lines):
    """글자만 보낸다(사진 없음). 여러 건이면 [영수증 i] 구분."""
    head = TEXT_RULES + "\n"
    if len(batch) == 1:
        c = batch[0]
        text = head + (f"\n카드 승인금액: {c['approved']:,}원\nOCR 글자:\n" + "\n".join(lines[c["sample_id"]]["lines"])
                       + "\n\n위 기준으로 판정하고 JSON 객체 하나로만 답하세요.")
        schema = ITEM
    else:
        text = head + (f"\n영수증 {len(batch)}건의 OCR 글자가 차례로 있습니다. 건마다 따로 판정하고 JSON 배열로만 답하세요. "
                       "각 원소의 id에 영수증 번호를 넣으세요.\n")
        for i, c in enumerate(batch, 1):
            text += f"\n[영수증 {i}] 카드 승인금액 {c['approved']:,}원\n" + "\n".join(lines[c["sample_id"]]["lines"]) + "\n"
        schema = {"type": "ARRAY", "items": {**ITEM, "properties": {"id": {"type": "INTEGER"}, **ITEM["properties"]},
                                              "required": ["id"] + ITEM["required"]}}
    return {"contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema}}


def build_body(batch):
    parts = [{"text": RULES + "\n"}]
    if len(batch) == 1:
        parts[0]["text"] += (f"\n카드 승인금액: {batch[0]['approved']:,}원\n"
                             "위 기준으로 이 영수증 이미지 1장을 판정하고 JSON 객체 하나로만 답하세요.")
        schema = ITEM
    else:
        parts[0]["text"] += (f"\n영수증 이미지 {len(batch)}장이 차례로 있습니다. 이미지마다 앞에 적힌 번호와 승인금액을 보고 "
                             "따로 판정하세요. JSON 배열로만 답하고, 각 원소의 id에 이미지 번호를 넣으세요.")
        schema = {"type": "ARRAY", "items": {**ITEM, "properties": {"id": {"type": "INTEGER"}, **ITEM["properties"]},
                                              "required": ["id"] + ITEM["required"]}}
    for i, c in enumerate(batch, 1):
        if len(batch) > 1:
            parts.append({"text": f"[이미지 {i}] 카드 승인금액 {c['approved']:,}원"})
        path = os.path.join(ROOT, c["image"])
        mime = MIME.get(os.path.splitext(path)[1].lower())
        if not mime:
            raise SystemExit(f"지원하지 않는 이미지 형식: {c['image']}")
        with open(path, "rb") as fp:
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(fp.read()).decode("ascii")}})
    return {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema}}


def retry_delay(r):
    try:
        for d in r.json()["error"].get("details", []):
            if d.get("@type", "").endswith("RetryInfo"):
                return float(str(d.get("retryDelay", "0")).rstrip("s")) + 1
    except Exception:
        pass
    return None


def call(model, key, body):
    url = f"{API}/models/{model}:generateContent"
    for attempt in range(6):
        try:
            r = httpx.post(url, headers={"x-goog-api-key": key}, json=body, timeout=180)
        except httpx.TransportError as e:   # 응답 시간 초과·연결 끊김 → 503처럼 다시 시도
            wait = 30 * (attempt + 1)
            print(f"  {type(e).__name__} → {wait}초 기다린 뒤 다시 시도", flush=True)
            time.sleep(wait)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429 and re.search(r"limit:\s*0\b", r.text):
            raise SystemExit("이 모델은 무료 등급에서 쓸 수 없습니다(limit 0). --list-models 로 다른 모델을 고르세요.")
        if r.status_code == 429 and re.search(r"PerDay|per day|daily", r.text, re.I):
            raise QuotaStop("하루 한도에 걸렸습니다")
        if r.status_code == 429 or r.status_code >= 500:
            wait = retry_delay(r) or 30 * (attempt + 1)
            print(f"  응답 {r.status_code} → {wait:.0f}초 기다린 뒤 다시 시도", flush=True)
            time.sleep(wait)
            continue
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text
        raise SystemExit(f"API 오류 {r.status_code}: {msg[:300]}")
    raise QuotaStop("여러 번 다시 시도했지만 실패했습니다")


def parse(resp, n):
    """→ (응답 글자, {번호: 항목}, finishReason, usage)"""
    cand = (resp.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [] if not p.get("thought"))
    try:
        data = json.loads(text)
    except Exception:
        data = None
    items = {}
    if n == 1:
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict):
            items[1] = data
    elif isinstance(data, list):
        for d in data:
            if isinstance(d, dict) and to_int(d.get("id")) in range(1, n + 1):
                items.setdefault(to_int(d.get("id")), d)
    return text, items, cand.get("finishReason"), resp.get("usageMetadata", {})


def norm_verdict(v):
    v = (v or "").strip()
    if v.startswith("담당자"):
        return "담당자 확인"
    return v if v in VERDICTS else ""


def folder(model):
    return os.path.join(OUT, re.sub(r"[^\w.\-]", "_", model.split("/")[-1]))


def load_run(path):
    recs = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fp:
            for line in fp:
                if line.strip():
                    r = json.loads(line)
                    recs[r["sample_id"]] = r
    return recs


def run(args):
    cs = cases()
    text_mode = args.mode == "text"
    lines = ocr_lines() if text_mode else None
    body_of = (lambda b: build_text_body(b, lines)) if text_mode else build_body
    path = os.path.join(folder(args.model), f"{'text_run' if text_mode else 'run'}{args.run}.jsonl")
    done = {k for k, r in load_run(path).items() if r.get("verdict")}
    todo = [c for c in cs if c["sample_id"] not in done][: args.limit or None]
    if args.dry_run:
        sizes = [len(json.dumps(body_of(todo[i:i + args.batch]))) for i in range(0, len(todo), args.batch)]
        print(f"[dry-run] {args.mode} / 보낼 건수 {len(todo)} / 요청 {len(sizes)}번 (한 번에 {args.batch}건) / "
              f"요청 크기 최대 {max(sizes, default=0) / 1e6:.3f}MB, 합계 {sum(sizes) / 1e6:.2f}MB")
        if not text_mode:
            print("[dry-run] 이미지 폴더:", sorted({c['image'].split('/')[0] for c in todo}))
        return
    key = load_key()
    os.makedirs(folder(args.model), exist_ok=True)
    print(f"모델 {args.model} / {args.mode} run{args.run} / {len(todo)}건 (이미 받은 {len(done)}건 건너뜀) / "
          f"한 번에 {args.batch}건 / 분당 최대 {args.rpm}번", flush=True)
    gap, last = 60.0 / args.rpm, 0.0
    with open(path, "a", encoding="utf-8") as fp:
        for i in range(0, len(todo), args.batch):
            batch = todo[i:i + args.batch]
            wait = last + gap - time.time()
            if wait > 0:
                time.sleep(wait)
            last = time.time()
            try:
                resp = call(args.model, key, body_of(batch))
            except QuotaStop as e:
                print(f"멈춤: {e}. 받은 데까지 저장했습니다. 한도가 풀리면 같은 명령을 다시 실행하세요.")
                return
            sec = time.time() - last
            text, items, finish, usage = parse(resp, len(batch))
            for j, c in enumerate(batch, 1):
                it = items.get(j, {})
                rec = {"sample_id": c["sample_id"], "set": c["set"], "model": args.model, "mode": args.mode, "run": args.run,
                       "batch": len(batch), "verdict": norm_verdict(it.get("verdict")), "total": to_int(it.get("total")),
                       "approval_no": it.get("approval_no"), "doc_type": it.get("doc_type"), "reason": it.get("reason"),
                       "finish": finish, "sec": round(sec / len(batch), 2),
                       "tokens": usage.get("totalTokenCount"), "raw": text if not it else None}
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fp.flush()
                mark = "O" if rec["verdict"] == c["expected"] else "X"
                print(f"{c['sample_id']:4} 정답={c['expected']:8} 제미나이={rec['verdict'] or '(응답 없음)':8} {mark}"
                      f"  총액={rec['total']}  {sec / len(batch):.1f}초", flush=True)


def metrics(cs, pred, total):
    """pred, total: 사례 → 판정, 총액"""
    rows = [c for c in cs if pred(c)]
    prob = [c for c in rows if c["expected"] != "정상"]
    with_total = [c for c in rows if c["expected_total"] is not None]
    by_set = {}
    for c in rows:
        s = by_set.setdefault(c["set"], [0, 0])
        s[0] += pred(c) == c["expected"]
        s[1] += 1
    conf = {(e, p): sum(1 for c in rows if c["expected"] == e and pred(c) == p) for e in VERDICTS for p in VERDICTS}
    return {"n": len(rows), "correct": sum(pred(c) == c["expected"] for c in rows),
            "false_ok": [c["sample_id"] for c in prob if pred(c) == "정상"],
            "caught": sum(pred(c) != "정상" for c in prob), "problems": len(prob),
            "total_ok": sum(total(c) == c["expected_total"] for c in with_total), "with_total": len(with_total),
            "manager": sum(pred(c) == "담당자 확인" for c in rows), "by_set": by_set, "conf": conf}


def pct(a, b):
    return f"{a}/{b} ({a / b:.0%})" if b else "-"


def report(args):
    cs = cases()
    d = folder(args.model)
    runs = {os.path.basename(p)[:-6]: load_run(p) for p in sorted(glob.glob(os.path.join(d, "run*.jsonl")))}
    text_runs = {os.path.basename(p)[:-6]: load_run(p) for p in sorted(glob.glob(os.path.join(d, "text_run*.jsonl")))}
    if not runs and not text_runs:
        raise SystemExit("결과 파일이 없습니다. 먼저 --run 으로 실행하세요.")
    L = [f"# LLM(제미나이) 비교 실험 ─ 가상 영수증 {len(cs)}건", "",
         f"- 모델: `{args.model}` (`tools/gemini_compare.py`). 같은 회사 판정 기준과 승인금액을 함께 물었다.",
         "- 우리 서비스: PaddleOCR + 규칙 (results/v2, 과제6 결과)",
         "- 실제 영수증은 보내지 않았다. 가상 영수증만 사용.", ""]
    if runs:
        L += image_section(cs, runs)
    if text_runs:
        L += text_section(cs, text_runs)
    out = os.path.join(d, "summary.md")
    with open(out, "w", encoding="utf-8") as fp:
        fp.write("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"\n저장: {os.path.relpath(out, ROOT)}")


def flagged(rule, g):
    """보조 검토 경고: 규칙이 자동으로 처리한 건(정상·추가 증빙 필요)에서 제미나이 판정이 다르거나, 둘 다 읽은 총액이 다름.
    규칙이 이미 '담당자 확인'으로 보낸 건은 사람이 보므로 경고를 띄우지 않는다."""
    if not g.get("verdict") or rule["verdict"] == "담당자 확인":
        return False
    totals_differ = g.get("total") is not None and rule.get("total") is not None and g["total"] != rule["total"]
    return g["verdict"] != rule["verdict"] or totals_differ


def text_section(cs, runs):
    rule = ocr_lines()
    L = ["## 실험 B: OCR 글자 → 제미나이 (LLM 보조 검토)", "",
         "- 사진은 보내지 않고 PaddleOCR이 읽은 글자만 보냈다.",
         "- 가정한 설계: 판정은 규칙 그대로 두고, 규칙이 자동 처리한 건(정상·추가 증빙 필요)에서 제미나이의 판정이 다르거나 "
         "총액이 다르면 '담당자 확인 권장' 경고만 띄운다. 규칙이 이미 담당자 확인으로 보낸 건은 경고하지 않는다.", ""]
    rows = [c for c in cs if c["sample_id"] in rule]
    wrong = [c for c in rows if rule[c["sample_id"]]["verdict"] != c["expected"]]
    right = [c for c in rows if rule[c["sample_id"]]["verdict"] == c["expected"]]
    names = list(runs)
    L += ["| 지표 | " + " | ".join(f"제미나이 {n}" for n in names) + " |", "|---|" + "---|" * len(names)]

    def row(label, f):
        L.append(f"| {label} | " + " | ".join(f(runs[n]) for n in names) + " |")

    got = lambda r, group: [c for c in group if (r.get(c["sample_id"]) or {}).get("verdict")]
    row("응답 받은 건수", lambda r: f"{len(got(r, rows))}/{len(rows)}")
    row("제미나이(글자만) 판정 정확도", lambda r: pct(sum(r[c['sample_id']]['verdict'] == c['expected'] for c in got(r, rows)), len(got(r, rows))))
    row("제미나이 잘못된 정상", lambda r: f"{sum(c['expected'] != '정상' and r[c['sample_id']]['verdict'] == '정상' for c in got(r, rows))}건")
    row("**규칙이 틀린 건 중 경고로 잡음**", lambda r: pct(sum(flagged(rule[c['sample_id']], r[c['sample_id']]) for c in got(r, wrong)), len(got(r, wrong)))
        + " " + ", ".join(c["sample_id"] for c in got(r, wrong) if flagged(rule[c["sample_id"]], r[c["sample_id"]])))
    row("**규칙이 맞은 건 중 괜한 경고**", lambda r: pct(sum(flagged(rule[c['sample_id']], r[c['sample_id']]) for c in got(r, right)), len(got(r, right))))
    row("(판정만 비교) 틀린 건 잡음", lambda r: pct(sum(r[c['sample_id']]['verdict'] != rule[c['sample_id']]['verdict'] for c in got(r, wrong)), len(got(r, wrong))))
    row("(판정만 비교) 괜한 경고", lambda r: pct(sum(r[c['sample_id']]['verdict'] != rule[c['sample_id']]['verdict'] for c in got(r, right)), len(got(r, right))))
    first = runs[names[0]]
    L += ["", f"### 경고가 뜨거나 규칙이 틀린 건 ({names[0]} 기준)", "",
          "| 사례 | 정답 | 규칙 | 제미나이(글자) | 규칙 총액 | 제미나이 총액 | 경고 | 제미나이 근거 |", "|---|---|---|---|---|---|---|---|"]
    for c in rows:
        r, g = rule[c["sample_id"]], first.get(c["sample_id"]) or {}
        if r["verdict"] != c["expected"] or flagged(r, g):
            reason = (g.get("reason") or "").replace("|", "/").replace("\n", " ")[:70]
            won = lambda v: "-" if to_int(v) is None else f"{to_int(v):,}"   # 문자열 숫자("26800")도 금액으로
            L.append(f"| {c['sample_id']} | {c['expected']} | {r['verdict']} | {g.get('verdict') or '-'} | {won(r.get('total'))} "
                     f"| {won(g.get('total'))} | {'경고' if flagged(r, g) else '-'} | {reason} |")
    return L + [""]


def image_section(cs, runs):
    cols = [("우리 서비스 (v2)", lambda c: c["ours"], lambda c: c["ours_total"])]
    for name, recs in runs.items():
        cols.append((f"제미나이 {name}", lambda c, r=recs: (r.get(c["sample_id"]) or {}).get("verdict", ""),
                     lambda c, r=recs: (r.get(c["sample_id"]) or {}).get("total")))
    ms = [(title, metrics(cs, p, t)) for title, p, t in cols]
    L = ["## 실험 A: 영수증 사진 → 제미나이 (범용 AI 서비스와 비교)", "",
         "| 지표 | " + " | ".join(t for t, _ in ms) + " |", "|---|" + "---|" * len(ms)]
    row = lambda label, f: L.append(f"| {label} | " + " | ".join(f(m) for _, m in ms) + " |")
    row("응답 받은 건수", lambda m: f"{m['n']}/{len(cs)}")
    row("판정 정확도", lambda m: pct(m["correct"], m["n"]))
    row("문제 영수증을 걸러냄 (정답이 정상이 아닌 건)", lambda m: pct(m["caught"], m["problems"]))
    row("잘못된 정상 (가장 위험)", lambda m: f"{len(m['false_ok'])}건 " + (", ".join(m["false_ok"]) if m["false_ok"] else ""))
    row("총액을 정확히 읽음", lambda m: pct(m["total_ok"], m["with_total"]))
    row("담당자 확인으로 보냄", lambda m: pct(m["manager"], m["n"]))
    for s, _, _ in SETS:
        row(f"정확도 · {s}", lambda m, s=s: pct(*m["by_set"].get(s, [0, 0])))
    secs = [r["sec"] for recs in runs.values() for r in recs.values() if r.get("sec")]
    if secs:
        L += ["", f"- 제미나이 응답 시간: 1장 평균 {sum(secs) / len(secs):.1f}초 (묶어 보낸 경우 요청 시간 ÷ 장 수)"]
    names = list(runs)
    if len(names) >= 2:
        a, b = runs[names[0]], runs[names[1]]
        common = [k for k in a if k in b and a[k].get("verdict") and b[k].get("verdict")]
        same = sum(a[k]["verdict"] == b[k]["verdict"] for k in common)
        diff = [k for k in common if a[k]["verdict"] != b[k]["verdict"]]
        L.append(f"- 같은 질문을 두 번 했을 때 판정이 같음: {pct(same, len(common))}" + (f" / 달라진 건: {', '.join(diff)}" if diff else ""))
    first = runs[names[0]]
    L += ["", f"### 사례별 차이 ({names[0]} 기준, 정답·우리 서비스·제미나이 중 하나라도 다른 건)", "",
          "| 사례 | 범주 | 정답 | 우리 서비스 | 제미나이 | 제미나이 총액 | 제미나이 근거 |", "|---|---|---|---|---|---|---|"]
    for c in cs:
        g = first.get(c["sample_id"]) or {}
        if len({c["expected"], c["ours"], g.get("verdict", "")}) > 1:
            reason = (g.get("reason") or "").replace("|", "/").replace("\n", " ")[:80]
            L.append(f"| {c['sample_id']} | {c['category']} | {c['expected']} | {c['ours']} | {g.get('verdict') or '-'} "
                     f"| {g.get('total') if g.get('total') is not None else '-'} | {reason} |")
    L += ["", "### 혼동행렬 (행: 정답, 열: 예측)", ""]
    for title, m in ms:
        L += [f"**{title}**", "", "| 정답 \\ 예측 | " + " | ".join(VERDICTS) + " |", "|---|---|---|---|"]
        L += [f"| {e} | " + " | ".join(str(m["conf"][(e, p)]) for p in VERDICTS) + " |" for e in VERDICTS]
        L.append("")
    return L


def list_models():
    key = load_key()
    r = httpx.get(f"{API}/models", headers={"x-goog-api-key": key}, params={"pageSize": 1000}, timeout=60)
    if r.status_code != 200:
        raise SystemExit(f"API 오류 {r.status_code}")
    for m in r.json().get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            print(f"{m['name'].split('/')[-1]:45} {m.get('displayName', '')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-models", action="store_true")
    ap.add_argument("--model")
    ap.add_argument("--mode", choices=["image", "text"], default="image",
                    help="image: 사진을 보냄(실험 A) / text: OCR 글자만 보냄(실험 B, 먼저 tools/extract_ocr_lines.py)")
    ap.add_argument("--run", type=int, default=1)
    ap.add_argument("--batch", type=int, default=1, help="한 번에 보낼 이미지 수 (하루 한도가 작으면 5~10)")
    ap.add_argument("--rpm", type=float, default=5, help="분당 최대 요청 수")
    ap.add_argument("--limit", type=int, default=0, help="앞에서부터 N건만 (시험용)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    if args.list_models:
        return list_models()
    if not args.model:
        ap.error("--model 이 필요합니다 (--list-models 로 확인)")
    if args.batch < 1 or args.rpm <= 0:
        ap.error("--batch는 1 이상, --rpm은 0보다 커야 합니다")
    return report(args) if args.report else run(args)


if __name__ == "__main__":
    main()
