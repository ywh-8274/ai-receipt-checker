"""
Modal 배포 ─ 기말 프로젝트 웹서비스의 공개 주소

  .runtime\\modal-venv\\Scripts\\modal secret create receipt-supabase --from-dotenv .env   # 처음 한 번 (Supabase 키)
  .runtime\\modal-venv\\Scripts\\modal deploy modal_app.py                                  # 배포 → https://<workspace>--receipt-checker-web.modal.run

- Hugging Face Spaces는 2026년 7월쯤부터 무료 계정이 Gradio 앱을 새로 올릴 수 없게 되어 Modal을 쓴다.
- 이미지에는 허용 목록의 파일만 넣는다: 코드 3개(app.py, main.py, db.py), app.py의 예시 영수증(가상),
  예시 결과 캐시. 실제 영수증(data_real/), OCR 캐시(cache/), 모델 캐시(.runtime/), 비밀값(.env)은 넣지 않는다.
- OCR 모델은 이미지를 만들 때 미리 받아 둔다. 쓰는 사람이 없으면 컨테이너가 꺼지고(scale to zero),
  다음 접속 때 다시 켜지면서 모델 로딩에 수십 초가 걸린다.
- Gradio는 한 컨테이너 안에서 대기열과 업로드 파일을 관리하므로 컨테이너는 최대 1개로 둔다.
"""
import ast
import csv
import os
import pathlib
import shutil

import modal

ROOT = pathlib.Path(__file__).resolve().parent
REMOTE = "/root/svc"
CODE = ["app.py", "db.py", "api.py"]   # api.py: CardCheck가 부르는 글자 읽기 API. main.py는 모델을 받을 때 필요해서 이미지 안에 따로 복사한다
FORBIDDEN = ["data_real", "cache/", ".runtime", ".env", "real_", "results"]
CACHE_SRC = ROOT / ".gradio" / "cached_examples"
CACHE_OUT = ROOT / "dist" / "modal_cache"


def example_paths():
    """app.py의 EXAMPLES 목록에서 예시 영수증 경로를 읽는다 (app.py를 import하지 않음)."""
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "EXAMPLES" for t in node.targets):
            return sorted({ast.literal_eval(e)[0] for e in node.value.elts})
    raise SystemExit("app.py에서 EXAMPLES를 찾지 못함")


def prepare_example_cache():
    """로컬(Windows)에서 만든 예시 결과 캐시를 Linux 경로(/)로 바꿔 복사한다. 캐시가 없으면 서버에서 처음 누를 때 계산."""
    if not CACHE_SRC.is_dir():
        return None
    if CACHE_OUT.exists():
        shutil.rmtree(CACHE_OUT)
    shutil.copytree(CACHE_SRC, CACHE_OUT)
    for log in CACHE_OUT.glob("*/log.csv"):
        with open(log, encoding="utf-8", newline="") as fp:
            rows = [[cell.replace("\\\\", "/") for cell in row] for row in csv.reader(fp)]
        with open(log, "w", encoding="utf-8", newline="") as fp:
            csv.writer(fp).writerows(rows)
    return CACHE_OUT


def download_models():
    """이미지를 만들 때 OCR 모델(server·mobile 검출, 한국어 인식)을 받아 둔다."""
    import sys
    sys.path.insert(0, REMOTE)
    import main
    for det in ("server", "mobile"):
        main.DET = det
        main.load_engine("paddle")


image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("libgl1", "libglib2.0-0", "libgomp1")   # opencv, paddle이 쓰는 시스템 라이브러리
    .pip_install("paddlepaddle==3.2.0", "paddleocr==3.3.2", "gradio==6.33.0", "pillow", "numpy", "httpx", "fastapi")
    .env({"GRADIO_ANALYTICS_ENABLED": "False", "PYTHONUNBUFFERED": "1"})
)
if modal.is_local():
    image = image.add_local_file(ROOT / "main.py", f"{REMOTE}/main.py", copy=True)
    image = image.run_function(download_models).env({"DISABLE_MODEL_SOURCE_CHECK": "True"})
    files = CODE + example_paths()
    for rel in files:
        if any(f in rel for f in FORBIDDEN):
            raise SystemExit(f"허용되지 않은 파일: {rel}")
        image = image.add_local_file(ROOT / rel, f"{REMOTE}/{rel}")
    cache = prepare_example_cache()
    if cache:
        image = image.add_local_dir(cache, f"{REMOTE}/.gradio/cached_examples")

app = modal.App("receipt-checker")


@app.function(image=image, cpu=2.0, memory=4096, timeout=600, startup_timeout=600,
              max_containers=1, scaledown_window=1200,
              secrets=[modal.Secret.from_name("receipt-supabase", required_keys=["SUPABASE_URL", "SUPABASE_KEY"])])
@modal.concurrent(max_inputs=50)
@modal.asgi_app()
def web():
    import sys
    sys.path.insert(0, REMOTE)
    os.chdir(REMOTE)
    import gradio as gr
    from fastapi import FastAPI

    import api          # api.py (CardCheck용 /api/health, /api/read)
    import app as svc   # app.py (Gradio 화면)

    svc.get_engine("server")   # 첫 요청 전에 모델을 불러 둠
    demo = svc.build_ui().queue(default_concurrency_limit=1, max_size=20)
    root = FastAPI()
    root.mount("/api", api.create(svc))   # Gradio("/")보다 먼저 붙여야 /api 요청이 여기로 온다
    return gr.mount_gradio_app(root, demo, path="/", css=svc.CSS, theme=gr.themes.Soft(),
                               max_file_size="15mb", footer_links=["gradio"])
