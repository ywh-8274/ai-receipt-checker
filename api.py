"""
CardCheck(https://card-evidence-check.vercel.app)가 부르는 영수증 글자 읽기 API ─ modal_app.py가 웹 화면과 같은 서버의 /api 아래에 붙인다

  GET  /api/health    서버가 켜져 있는지 확인. CardCheck가 페이지를 열 때 불러 꺼진 서버를 미리 깨운다.
  POST /api/read      영수증 사진 1장(폼 필드 이름 image, PNG·JPG, 10MB 이하)
                      → {"text": 줄별 글자, "total": 규칙이 읽은 총액 또는 null, "angle": 방향 보정, "sec": 처리 시간}

- CardCheck는 판정을 자기 JavaScript 규칙으로 한다. 이 API는 글자 읽기만 대신한다(지금 브라우저 안의 Tesseract.js가 하는 일).
- 받은 사진은 임시 파일로만 쓰고 바로 지운다. 점검 이력 DB에 넣지 않고, 읽은 글자를 로그에 남기지 않는다.
- 브라우저에서는 CardCheck 주소와 로컬 미리보기 주소만 부를 수 있다(CORS).
- 공개 주소라 누구나 부를 수 있으므로 IP마다 1분에 RATE_LIMIT번까지만 받는다. 서버는 최대 1대(modal_app.py)라 비용도 그 안에서 묶인다.
"""
import io
import os
import tempfile
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image

ORIGINS = ["https://card-evidence-check.vercel.app", "http://127.0.0.1:8081", "http://localhost:8081"]
MAX_BYTES = 10 * 1024 * 1024
FORMATS = {"PNG": ".png", "JPEG": ".jpg"}
RATE_LIMIT = 20                       # IP마다 1분에 받는 요청 수

_hits = defaultdict(deque)
_hits_lock = threading.Lock()


def _client_ip(request: Request):
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def _allow(ip):
    now = time.time()
    with _hits_lock:
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return False
        q.append(now)
        return True


def create(svc):
    """svc = app.py 모듈 (inspect_receipt로 웹 화면과 같은 OCR·규칙을 쓴다)."""
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST"],
                       allow_headers=["*"], max_age=600)

    @api.get("/health")
    def health():
        return {"ok": True}

    @api.post("/read")
    def read(request: Request, image: UploadFile = File(...)):
        if not _allow(_client_ip(request)):
            raise HTTPException(429, "요청이 너무 많습니다. 1분 뒤 다시 시도하세요.")
        data = image.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "10MB 이하 이미지만 받습니다.")
        try:
            with Image.open(io.BytesIO(data)) as im:
                fmt = im.format
                im.verify()
        except Exception:
            fmt = None
        if fmt not in FORMATS:
            raise HTTPException(415, "PNG·JPG 이미지만 받습니다.")

        fd, path = tempfile.mkstemp(suffix=FORMATS[fmt])
        try:
            with os.fdopen(fd, "wb") as fp:
                fp.write(data)
            r = svc.inspect_receipt(path, 0, "server")   # 승인금액은 CardCheck가 따로 비교하므로 0
        except Exception as e:
            print(f"[api] 판독 실패: {type(e).__name__}", flush=True)   # 내용은 로그에 남기지 않음
            raise HTTPException(422, "이미지를 읽지 못했습니다.")
        finally:
            os.remove(path)

        total = r["fields"].get("총액")              # (값, 신뢰도, 원문, 금액 형식 OK)
        return {"text": "\n".join(" ".join(t for t, _, _ in line) for line in r["lines"]),
                "total": total[0] if total and total[3] else None,
                "angle": r["angle"], "sec": round(r["sec"], 2)}

    return api
