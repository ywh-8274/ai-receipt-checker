"""
점검 이력 저장 (Supabase, 선택 기능) ─ app.py가 사용

- 환경변수 SUPABASE_URL, SUPABASE_KEY(서버용 secret key, sb_secret_...)가 있을 때만 켜진다. 없으면 웹 화면은
  그대로 동작하고 이력 탭에 '연결 안 됨'만 표시한다.
  로컬: 저장소 폴더의 .env 파일(git 제외)에 적거나 PowerShell에서 $env:SUPABASE_URL = '...'
  Hugging Face Spaces: Settings → Variables and secrets 에 Secret으로 등록
- 테이블 만들기: tools/supabase_schema.sql 을 Supabase 대시보드의 SQL Editor에서 한 번 실행
- 저장하는 것: 판정·금액·근거·처리 시간·이미지 지문(sha1, 중복 제출 확인용)
  저장하지 않는 것: 영수증 이미지, 업로드 파일 이름, OCR 전체 글자. 승인번호는 끝 2자리만 남기고 가린다.
- 별도 라이브러리 없이 Supabase REST API(PostgREST)를 httpx로 호출한다(httpx는 gradio와 함께 설치됨).
"""
import os
import re
from datetime import datetime, timedelta, timezone

import httpx

TABLE = "receipt_checks"
KST = timezone(timedelta(hours=9))
STATUSES = ["자동 분류", "확인 대기", "승인", "반려", "추가 증빙 요청"]
_client = None


def _load_dotenv(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    """저장소 폴더의 .env(KEY=VALUE 줄)를 읽어 환경변수에 넣는다. 이미 있는 환경변수는 덮어쓰지 않는다."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def enabled():
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_KEY"))


def client():
    global _client
    if _client is None:
        key = os.environ["SUPABASE_KEY"]
        headers = {"apikey": key, "Content-Type": "application/json"}
        if key.startswith("eyJ"):   # 예전 JWT 형식 키(service_role)는 Authorization 헤더도 필요
            headers["Authorization"] = f"Bearer {key}"
        _client = httpx.Client(base_url=os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1",
                               headers=headers, timeout=10)
    return _client


def mask_approval(text):
    """근거 문장 속 승인번호를 끝 2자리만 남기고 가린다. 예: '승인번호 확인: SIM-0121' → '승인번호 확인: ******21'"""
    return re.sub(r"(승인번호 확인: )(\S+)", lambda m: m.group(1) + "*" * max(len(m.group(2)) - 2, 2) + m.group(2)[-2:],
                  text)


def initial_status(verdict):
    return "확인 대기" if verdict == "담당자 확인" else "자동 분류"


def save_check(rec):
    """점검 1건 저장. rec: source, image_sha1, approved_amount, total_amount, total_conf, approval_found,
    verdict, reasons(list), det, sec, angle, low_conf_share. 반환: (새 id, 같은 이미지의 이전 점검 목록)"""
    c = client()
    prev = c.get(f"/{TABLE}", params={"select": "id,created_at,verdict,approved_amount",
                                      "image_sha1": f"eq.{rec['image_sha1']}", "order": "id.desc",
                                      "limit": "5"})
    prev.raise_for_status()
    row = dict(rec, reasons=mask_approval(" / ".join(rec["reasons"])), review_status=initial_status(rec["verdict"]))
    r = c.post(f"/{TABLE}", json=row, headers={"Prefer": "return=representation"})
    r.raise_for_status()
    return r.json()[0]["id"], prev.json()


def recent(filter_name="전체", limit=50):
    params = {"select": "id,created_at,source,verdict,approved_amount,total_amount,review_status,reasons,review_memo",
              "order": "id.desc", "limit": str(limit)}
    if filter_name in ("정상", "추가 증빙 필요", "담당자 확인"):
        params["verdict"] = f"eq.{filter_name}"
    elif filter_name == "확인 대기":
        params["review_status"] = "eq.확인 대기"
    r = client().get(f"/{TABLE}", params=params)
    r.raise_for_status()
    return r.json()


def stats(limit=5000):
    r = client().get(f"/{TABLE}", params={"select": "verdict,review_status,sec", "limit": str(limit)})
    r.raise_for_status()
    rows = r.json()
    out = {"n": len(rows), "by_verdict": {}, "waiting": 0, "avg_sec": 0.0}
    for x in rows:
        out["by_verdict"][x["verdict"]] = out["by_verdict"].get(x["verdict"], 0) + 1
        out["waiting"] += x["review_status"] == "확인 대기"
    if rows:
        out["avg_sec"] = sum(x["sec"] or 0 for x in rows) / len(rows)
    return out


def update_status(row_id, status, memo):
    if status not in STATUSES:
        raise ValueError(status)
    r = client().patch(f"/{TABLE}", params={"id": f"eq.{int(row_id)}"},
                       json={"review_status": status, "review_memo": memo or None,
                             "reviewed_at": datetime.now(timezone.utc).isoformat()},
                       headers={"Prefer": "return=representation"})
    r.raise_for_status()
    return r.json()


def kst(ts):
    """Supabase의 timestamptz(UTC) 문자열 → '12-03 18:20' (한국 시간)"""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(KST).strftime("%m-%d %H:%M")
    except (ValueError, AttributeError):
        return ts or ""
