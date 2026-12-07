"""
가상 영수증 경로 검사 ─ 실제 영수증이 실험 입력·결과 파일·외부 API로 새지 않게 막는다.

샘플 CSV의 image_file이 저장소 안의 가상 영수증 폴더(data/, data_eval/, data_holdout/, data_stress/) 안에 있을 때만 통과한다.
- 절대경로·드라이브 경로, '..'로 빠져나가는 경로, 링크(심볼릭 링크·정션)로 폴더 밖을 가리키는 경로는 거절한다.
- 경로에 'real'이 들어가면 거절한다(data_real/, real_* 등).
- check_rows()는 모든 행을 먼저 검사하고, 하나라도 어긋나면 아무것도 처리하기 전에 멈춘다.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIRTUAL_DIRS = ("data", "data_eval", "data_holdout", "data_stress")


def check_image_path(path):
    """허용 폴더 안의 가상 영수증이면 저장소 기준 경로('data/S01.png' 꼴)를 돌려주고, 아니면 ValueError."""
    raw = str(path or "").strip()
    rel = raw.replace("\\", "/")
    parts = rel.split("/")
    if not rel:
        raise ValueError("허용되지 않은 이미지 경로(빈 값)")
    if rel.startswith("/") or ":" in parts[0] or os.path.isabs(raw):
        raise ValueError(f"허용되지 않은 이미지 경로(절대경로): {raw}")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"허용되지 않은 이미지 경로(상대 이동): {raw}")
    if "real" in rel.lower():
        raise ValueError(f"허용되지 않은 이미지 경로(실제 영수증): {raw}")
    if len(parts) < 2 or parts[0] not in VIRTUAL_DIRS:
        raise ValueError(f"허용되지 않은 이미지 경로(가상 영수증 폴더 밖): {raw}")
    base = os.path.normcase(os.path.realpath(os.path.join(ROOT, parts[0])))
    full = os.path.normcase(os.path.realpath(os.path.join(ROOT, *parts)))
    try:
        inside = os.path.commonpath([full, base]) == base and full != base
    except ValueError:   # 다른 드라이브
        inside = False
    if not inside:
        raise ValueError(f"허용되지 않은 이미지 경로(링크로 폴더 밖): {raw}")
    return "/".join(parts)


def check_rows(rows, key="image_file"):
    """모든 행의 이미지 경로를 먼저 검사해 정리된 경로로 바꾼다. 하나라도 어긋나면 처리 전에 멈춘다."""
    bad = []
    for r in rows:
        try:
            r[key] = check_image_path(r.get(key))
        except ValueError as e:
            bad.append(f"{r.get('sample_id', '?')}: {e}")
    if bad:
        raise SystemExit("가상 영수증이 아닌 경로가 있어 멈춥니다.\n" + "\n".join(bad))
    return rows
