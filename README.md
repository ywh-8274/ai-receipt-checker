# 영수증 증빙 점검 서비스 (PaddleOCR + 규칙)

영수증 이미지와 카드 승인금액을 넣으면, AI 모델(PaddleOCR)이 영수증 글자를 읽고
규칙 엔진이 승인번호·검산·금액을 확인해 **정상 / 추가 증빙 필요 / 담당자 확인**으로 판정한다.

## 기말 제출물 바로 보기

| 항목 | 위치 |
|---|---|
| 웹서비스 (배포) | https://ywh-8274--receipt-checker-web.us-east.modal.run (20분 동안 쓰는 사람이 없으면 꺼져서, 첫 접속에 수십 초 걸림) |
| 연동 서비스 CardCheck | https://card-evidence-check.vercel.app (배달 영수증 사진과 승인금액을 이 서비스의 `/api/read`로 보내 금액 판독과 판정·근거를 받음) |
| 발표자료 | `report/final/기말발표_영수증증빙점검.pptx` |
| 샘플 데이터 설명 | `report/final/데이터_설명.md` (가상 영수증 58건, 정답표, 실행 결과 파일 형식) |
| 내 PC에서 실행 | 아래 [실행 방법](#실행-방법-windows-python-312)대로 PaddlePaddle·PaddleOCR을 설치하고 `pip install -r requirements.txt` 한 뒤 `python app.py` → http://127.0.0.1:7860 |

- AI 모델: PaddleOCR 3.3.2 (PP-OCRv5 텍스트 검출 + 한국어 텍스트 인식), CPU 실행
- 데이터: 실제 영수증 양식을 참고해 만든 가상 영수증 58건 (과제5 14건, 평가셋 28건, 홀드아웃 10건, 스트레스 6건). 개인정보는 없다. 실제 영수증은 저장소와 제출 파일에서 뺐다.
- AI 코딩 도구: Claude(초기 코드·데이터 생성), OpenAI Codex(설치·실행, `--threshold` 옵션 추가)

## 폴더 구조

```
main.py               판정 프로그램 (OCR 실행 → 줄 묶기 → 규칙 판정 → 결과 저장), 과제6 개선판(v2)
app.py                웹 화면 (Gradio): 영수증 점검 탭 + 점검 이력 탭
api.py                CardCheck용 판독·판정 API (/api/health, /api/read)
db.py                 점검 이력 저장 (Supabase, 선택)
modal_app.py          배포 설정 (Modal)
evaluate.py           세트별 평가 (과제6)
requirements.txt      웹서비스 실행에 필요한 패키지
v1/                   과제5 버전 (main_v1.py)
samples*.csv          세트별 입력(승인금액)과 정답 판정
data/                 과제5 가상 영수증 (14건, 이미지 13장: S08은 S05 이미지를 다른 승인금액으로 사용)
data_eval/            평가셋 가상 영수증 28건
data_holdout/         홀드아웃 가상 영수증 10건
data_stress/          스트레스 가상 영수증 6건
output/               과제5 실행 결과 (글자 박스 이미지, OCR 결과 JSON, results.csv)
evidence_threshold/   신뢰도 기준값 0.85 vs 0.97 비교 실행 결과 (Codex가 --threshold 추가 후 저장)
results/              평가(v1, v2, v2_mobile), 웹·배포 서버 확인, Gemini 비교 결과
report/               과제6 보고서와 그림
report/final/         기말 발표자료, 데이터 설명, 범용 AI 비교 질문, 화면 캡처
tools/                데이터 생성, 평가 그림, 화면 캡처, 발표자료, 제출 ZIP 등 보조 코드
preview_all.png       과제5 샘플 입력 이미지 미리보기
```

## 실행 방법 (Windows, Python 3.12)

```
python -m pip install paddlepaddle==3.2.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
python -m pip install paddleocr==3.3.2

# 모델 캐시는 영문·숫자로만 된 경로에 둔다
# (사용자 폴더나 작업 폴더 경로에 한글이 있으면 "Cannot open file ...inference.json" 오류가 난다)
$env:USERPROFILE = "C:\paddle_home"
# 작업 폴더 경로가 영문이면 $env:USERPROFILE = "$PWD\.runtime" 처럼 작업 폴더 안에 두어도 된다

# 영수증 1장: 이미지 경로 + 승인금액
python main.py data/S01_delivery_app.png 35500

# 샘플 12건 전체: 정답과 비교한 요약 표 출력
python main.py --csv samples.csv

# 오류 사례 2건
python main.py --csv samples_fail.csv

# 신뢰도 기준값 변경 (기본 0.85)
python main.py --csv samples.csv --threshold 0.97
```

처음 실행할 때 OCR 모델을 내려받는다(인터넷 필요, 몇 분 소요).

## 판정 규칙

현재 `main.py`(v2)는 아래 순서로 확인하고, 먼저 해당하는 규칙에서 판정한다.

1. 판독 품질이 낮음 → 담당자 확인
2. 주문확인서·견적서 등 결제 증빙이 아닌 서류 / 취소 전표 → 추가 증빙 필요
3. 외화 표기 → 담당자 확인
4. 승인번호 없음 → 추가 증빙 필요. 단, 총액·승인번호가 모두 없고 금액 일부만 보이면 잘린 문서로 의심해 담당자 확인
5. 총액 없음 / 금액 형식 오류 / 총액 신뢰도가 설정 기준값(기본 0.85) 미만 → 담당자 확인
6. 검산에 필요한 항목이 갖춰지면 검산하고, 불일치하면 담당자 확인
7. 총액 = 승인금액 → 정상, 다르면 → 추가 증빙 필요(차액)

**검산에 필요한 항목이 갖춰지지 않으면 검산을 생략하고 승인번호·총액으로 판단한다.** 따라서 정상 판정이 항상 검산 완료를 뜻하지는 않는다.

## 과제5 당시 실행 결과 요약 (v1)

- 샘플 12건: 정답 일치 12/12, 잘못된 정상 0건, 평균 추론 시간 14.23초(CPU)
- 오류 사례 2건(카페 주문확인증, 쇼핑몰 주문상세 화면): 2건 모두 "추가 증빙 필요"로 정답 일치

※ 모든 영수증 이미지는 실제 영수증이 아닌 과제 시연용 가상 문서다.
※ `tools/`의 코드는 데이터를 만든 환경 기준 경로로 작성되어 있어, 다시 실행하려면 경로 수정이 필요하다.

## 과제6: 평가 및 개선 (v2)

과제5 버전(v1)은 `v1/main_v1.py`와 `hw5` 브랜치(git 태그 `v1-hw5`, 과제5 제출 상태 그대로)로 보존했고, `main.py`는 개선판(v2)이다.

```powershell
python tools/make_eval_set.py                                   # 평가 이미지 생성
python evaluate.py --version v1 --sets dev,eval,holdout,stress  # 개선 전
python evaluate.py --version v2 --sets dev,eval,holdout,stress  # 개선 후
python evaluate.py --version v2 --det mobile --sets dev,eval,holdout,stress   # 가벼운 검출 모델
python tools/make_report_figs.py                                # report/ 그림·비교표
```

| 세트 | 건수 | v1 정확도 | v2 정확도 | 잘못된 정상 v1 → v2 |
|---|---|---|---|---|
| 기존 (과제5) | 14 | 100% | 100% | 0 → 0 |
| 평가셋 (분석·개선용) | 28 | 46% | 100% | 2 → 0 |
| 홀드아웃 (회귀 재평가 포함) | 10 | 50% | 100% | 2 → 0 |
| 스트레스 (개선 후 제작) | 6 | 33% | 33% | 1 → 1 |
| 실제 영수증 (실물 2장 + 변형 3건) | 5 | 0% | 0% → 규칙 2개 수정 후 100% | 0 → 0 |

실제 영수증(`data_real/`)은 법인카드번호·승인번호가 있어 저장소와 제출 파일에서 제외했다. 보고서에는 카드번호·승인번호와 대표자 이름·전화번호를 가린 그림(`report/fig7_real_masked.png`)만 넣었다.

오류 분석, 개선 방법, 실패한 시도, 남은 한계는 `report/과제6_보고서.md`(제출용: 같은 이름의 `.pdf`, `.docx` — `report/과제6)AI 모델 평가 및 개선_2026116772_양우희`)에 정리했다.

## 기말 프로젝트: 웹서비스

v2 판정 코드(`main.py`)를 그대로 쓰는 Gradio 웹 화면(`app.py`)이다. 규칙은 바꾸지 않았다.

- **영수증 점검 탭**: 영수증 이미지와 카드 승인금액을 넣으면 판정, 근거(검산식), 읽은 항목, 글자 박스 그림, OCR 판독 줄을 보여 준다. 예시 영수증(가상) 10건을 누르면 바로 결과가 나온다. 빠른 모드를 켜면 mobile 검출 모델을 쓴다.
- **점검 이력 탭 (Supabase, 선택)**: [점검하기] 결과와 CardCheck가 API로 받은 판정을 DB에 저장하고, 경로(웹 업로드·웹 예시·CardCheck)를 함께 보여 준다. 판정별 통계, 담당자 확인 대기 목록, 담당자 처리(승인·반려·추가 증빙 요청)를 다루고, 같은 이미지가 다시 올라오면 중복 제출 경고를 띄운다. 이미지와 OCR 전체 글자는 저장하지 않고, 승인번호는 끝 2자리만 남긴다.

```powershell
python -m pip install -r requirements.txt       # Windows는 paddlepaddle을 위 공식 인덱스에서 먼저 설치
python app.py                                    # http://127.0.0.1:7860
python tools/check_app_regression.py             # 웹 경로 판정이 과제6 결과(results/v2)와 같은지 확인 (가상 58건)
python tools/capture_screens.py                  # 시나리오별 화면 캡처 → report/final/screens/ (처음 한 번: python -m pip install playwright, 브라우저는 설치된 Edge를 씀)
python tools/make_submission.py                  # 제출용 소스코드·샘플 데이터 ZIP (커밋된 파일만)
python tools/make_submission.py --cardcheck <CardCheck 폴더>   # 소스 ZIP에 CardCheck(커밋된 파일, vendor/ 제외)도 넣기
python tools/check_deploy_scenarios.py           # 배포 서버(Modal) 웹 기능 시나리오 11개 → results/app_scenarios_modal.csv (이력에 저장됨)
```

**보안 보완 (2026-12-09, 배포 서버에도 반영):** 담당자 처리 저장은 기본 차단되어 있다. 버튼을 비활성화하고 서버 함수에서도 저장 요청을 거부한다. 로그인·역할 구분은 아직 없어 이력 조회는 공개되므로 가상 데이터 시연에만 사용한다. RLS는 브라우저의 DB 직접 접근을 제한하며, 웹 화면의 사용자 인증을 대신하지 않는다.

`RECEIPT_ALLOW_REVIEW_WRITES=1`은 별도의 인증·접근 통제가 적용된 환경에서만 사용한다. 이 설정 자체는 담당자 인증 기능이 아니다. 실제 업무 도입 전에는 이력 조회와 저장 모두에 사용자별 권한 검사가 필요하다.

점검 이력을 쓰려면 Supabase 프로젝트를 만들고, SQL Editor에서 `tools/supabase_schema.sql`을 실행한다. 그다음 저장소 폴더에 `.env` 파일(git 제외)을 만들어 아래 두 줄을 넣는다. Modal에서는 같은 두 값을 `receipt-supabase`라는 Secret으로 등록한다.

```
SUPABASE_URL=https://<프로젝트>.supabase.co
SUPABASE_KEY=sb_secret_...
```

샘플 데이터의 구조는 `report/final/데이터_설명.md`에 정리했다.

### 배포 (Modal)

공개 주소: https://ywh-8274--receipt-checker-web.us-east.modal.run

Hugging Face Spaces는 2026년 7월쯤부터 무료 계정이 Gradio 앱을 새로 올릴 수 없게 되어 [Modal](https://modal.com)에 올렸다. `modal_app.py`가 배포 설정이다.

```powershell
python -m venv .runtime\modal-venv; .runtime\modal-venv\Scripts\pip install modal   # 처음 한 번
.runtime\modal-venv\Scripts\modal secret create receipt-supabase --from-dotenv .env  # 처음 한 번 (Supabase 키)
.runtime\modal-venv\Scripts\modal deploy modal_app.py
```

- 이미지에는 허용 목록의 파일만 넣는다: 코드(`app.py`, `main.py`, `db.py`, `api.py`), 예시 영수증(가상), 예시 결과 캐시. 실제 영수증, OCR 캐시, `.env`는 넣지 않는다.
- OCR 모델은 이미지를 만들 때 미리 받아 둔다.
- 20분 동안 쓰는 사람이 없으면 서버가 꺼지고, 다음 접속 때 다시 켜지면서 수십 초가 걸린다.
- Gradio가 한 컨테이너 안에서 대기열을 관리하므로 컨테이너는 최대 1개로 둔다.

### CardCheck용 글자 읽기 API (`api.py`)

같은 서버의 `/api` 아래에 CardCheck([card-evidence-check.vercel.app](https://card-evidence-check.vercel.app))가 배달 영수증 사진을 보낼 때 부르는 API를 붙였다. 사진만 보내면 PaddleOCR 판독(글자·총액)만, 거래의 승인금액을 함께 보내면 웹 화면 [점검하기]와 같은 규칙으로 판정·근거까지 돌려준다. 이 판정은 1차 제안이고, 경비 승인은 CardCheck에서 담당자가 한다.

| 주소 | 하는 일 |
|---|---|
| `GET /api/health` | 서버를 깨운다. CardCheck가 페이지를 열 때 부른다. |
| `POST /api/read` | 사진(`image`, PNG·JPEG, 10MB 이하)과 승인금액(`approved`, 원, 선택)을 받아 `{text, total, angle, sec}`을 돌려준다. `total`은 총액 줄을 찾았을 때만 들어간다. `approved`를 보내면 `verdict`(정상 / 추가 증빙 필요 / 담당자 확인)와 `reasons`(근거, 승인번호는 끝 2자리만)도 들어간다. |

- 브라우저에서 부르는 것은 CardCheck 주소와 내 PC 미리보기(`127.0.0.1:8081`, `localhost:8081`)에만 허용한다(CORS). CORS는 다른 사이트의 웹페이지가 부르는 것만 막으므로, 주소를 아는 사람이 직접 보내는 요청(curl 등)은 받는다. 공개 API다.
- 그래서 IP마다 1분에 20번, 10MB 이하 PNG·JPEG만 받는다. 배포 서버에서 21번째 요청이 막히고, 요청에 가짜 `X-Forwarded-For`를 넣어도 제한을 피하지 못하는 것을 확인했다(2026-12-08).
- 받은 사진은 처리한 뒤 바로 지운다. 승인금액을 함께 보낸 판정은 웹 화면과 같은 점검 이력에 경로 `cardcheck`로 남는다(이미지·OCR 전체 글자는 저장 안 함, 승인번호는 끝 2자리만). 2026-12-09 전에 표를 만들었다면 `tools/supabase_schema.sql` 끝의 두 줄을 한 번 실행해 `cardcheck`를 허용한다.
- 웹 화면과 API가 OCR 엔진을 동시에 쓰지 않도록 `app.py`에서 잠금을 건다.
- CardCheck는 서버가 25초 안에 답하지 않거나 오류가 나면 브라우저 안의 Tesseract.js로 읽는다.

### 범용 AI(LLM)와 비교 실험 (`tools/gemini_compare.py`)

같은 가상 58건을 Google Gemini에 물어 우리 서비스(PaddleOCR + 규칙, `results/v2`)와 비교했다. 회사 판정 기준과 카드 승인금액을 함께 주고, 건마다 한 번씩(1회)만 물었다. 하루 요청 한도 때문에 실험 A는 6건씩 묶어 보냈고(마지막 요청은 4건), 실험 B는 처음 22건(S01~E08)을 1건씩 보낸 뒤 나머지 36건을 6건씩 묶어 보냈다. 실제 영수증은 보내지 않는다. 보내기 전에 `tools/virtual_data.py`가 전체 목록을 검사해, 가상 영수증 폴더(`data`, `data_eval`, `data_holdout`, `data_stress`) 밖의 경로가 하나라도 있으면 아무것도 보내지 않고 멈춘다.

```powershell
python tools/extract_ocr_lines.py                                               # 실험 B 준비: PaddleOCR 글자 → results/llm_text/
python tools/gemini_compare.py --model gemini-3.5-flash --mode image --run 1 --batch 6   # 실험 A: 사진
python tools/gemini_compare.py --model gemini-3.5-flash --mode text --run 1 --batch 6    # 실험 B: 글자만 (기록의 처음 22건은 --batch 1로 보냄)
python tools/gemini_compare.py --model gemini-3.5-flash --report                # → results/gemini/gemini-3.5-flash/summary.md
```

키는 환경변수 `GEMINI_API_KEY` 또는 `.env`(git 제외)에 둔다.

**실험 A: 영수증 사진을 그대로 물었을 때 (범용 AI 서비스처럼 쓰는 경우)**

| 지표 | 우리 서비스 | Gemini 3.5 Flash |
|---|---|---|
| 판정 정확도 | 54/58 (93%) | 53/58 (91%) |
| 잘못된 정상 (가장 위험) | 1건 (X06) | 2건 (E24, E27) |
| 문제 영수증을 걸러냄 | 23/24 | 22/24 |
| 총액을 정확히 읽음 | 50/58 (86%) | 55/58 (95%) |

- Gemini는 글자를 더 잘 읽어서 우리 서비스가 틀린 X02·X03·X06을 맞혔다.
- 하지만 E24(색이 바랜 감열지)와 E27(썸네일 크기 사진)은 글자가 거의 보이지 않는데도, 총액을 승인금액과 같은 값으로 답하고 '정상'으로 판정했다. 우리 서비스는 두 건 모두 '담당자 확인'으로 보냈다.
- Gemini 4 Hydrogen은 서버가 붐벼(503) 11장만 받았다(11장 모두 정답, 1장 평균 90초). 결과는 `results/gemini/gemini-4-hydrogen/`에 따로 두었다.

**실험 B: PaddleOCR이 읽은 글자만 보내고, 규칙과 다를 때 경고만 띄울 때 (LLM 보조 검토)**

- 판정은 규칙이 그대로 하고, 규칙이 자동으로 처리한 건(정상·추가 증빙 필요)에서 Gemini의 판정이나 총액이 다르면 '담당자 확인 권장' 경고만 띄운다고 가정했다.
- 규칙이 틀린 4건 중 3건(X02, X03, X06)에 경고가 떴다. 규칙의 유일한 잘못된 정상인 X06(현금영수증)도 잡았다.
- 규칙이 맞은 54건에서 괜한 경고는 0건이었다.
- Gemini 판정만 보면 56/58이었다. 흔들린 사진 E28을 글자만 보고 '정상'으로 판정했다(사진의 품질은 글자로 전달되지 않는다).

**결론**: 판정을 LLM에 맡기지 않는다. LLM은 OCR 글자를 받아 규칙과 다를 때 경고만 하는 보조 검토자로 쓸 때 효과가 있었다. 다만 지금 배포한 서비스에는 넣지 않았다. 무료 등급은 보낸 내용이 구글 제품 개선에 쓰일 수 있고, 하루 요청 한도가 20번 안팎이기 때문이다. 사내에 도입할 때는 입력을 학습에 쓰지 않는 유료 API나 사내에 설치한 모델에 OCR 글자만 보내는 방식으로 붙인다. 가상 58건에 1회만 물은 결과라, 같은 질문을 반복했을 때 판정이 같은지는 확인하지 않았다.
