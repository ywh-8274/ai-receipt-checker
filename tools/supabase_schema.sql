-- 영수증 증빙 점검: 점검 이력 테이블 (Supabase 대시보드 → SQL Editor에서 한 번 실행)
-- 영수증 이미지·파일 이름·OCR 전체 글자는 저장하지 않는다. 승인번호는 앱에서 가린 뒤 저장한다.

create table if not exists public.receipt_checks (
  id               bigint generated always as identity primary key,
  created_at       timestamptz not null default now(),
  source           text not null check (source in ('upload', 'example', 'cardcheck')),  -- 직접 올림 / 예시 영수증 / CardCheck API
  image_sha1       text not null,       -- 이미지 지문: 같은 영수증 중복 제출 확인용 (이미지 자체는 저장 안 함)
  approved_amount  integer not null,    -- 카드 승인금액 (입력)
  total_amount     integer,             -- 영수증에서 읽은 총액 (못 읽으면 null)
  total_conf       real,                -- 총액 글자의 OCR 신뢰도
  approval_found   boolean not null,    -- 승인번호를 찾았는지 (번호 자체는 저장 안 함)
  verdict          text not null check (verdict in ('정상', '추가 증빙 필요', '담당자 확인')),
  reasons          text not null,       -- 판정 근거 (승인번호는 끝 2자리만)
  det              text not null,       -- OCR 검출 모델 (server / mobile)
  sec              real,                -- OCR 처리 시간(초)
  angle            integer,             -- 방향 보정 각도
  low_conf_share   real,                -- 신뢰도 0.80 미만 글자 조각 비율
  review_status    text not null default '자동 분류'
                   check (review_status in ('자동 분류', '확인 대기', '승인', '반려', '추가 증빙 요청')),
  review_memo      text,                -- 담당자 메모
  reviewed_at      timestamptz
);

create index if not exists receipt_checks_sha1_idx on public.receipt_checks (image_sha1);
create index if not exists receipt_checks_status_idx on public.receipt_checks (review_status);

-- 행 수준 보안(RLS)을 켜고 정책은 만들지 않는다:
-- 브라우저용 publishable(anon) 키로는 읽기·쓰기가 막히고, 서버(app.py)의 secret key로만 접근한다.
alter table public.receipt_checks enable row level security;

-- 2026-05-30 이후 만든 Supabase 프로젝트는 public 표를 Data API에 자동으로 열어 주지 않는다.
-- 서버용 secret key가 쓰는 service_role에만 필요한 권한을 준다 (anon·authenticated에는 주지 않는다).
grant select, insert, update on public.receipt_checks to service_role;

-- 이미 표를 만든 경우: CardCheck API 판정도 저장하려면 아래 두 줄을 한 번 실행한다.
-- alter table public.receipt_checks drop constraint receipt_checks_source_check;
-- alter table public.receipt_checks add constraint receipt_checks_source_check
--   check (source in ('upload', 'example', 'cardcheck'));
