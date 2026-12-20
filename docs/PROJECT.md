# 프로젝트 명세

> 잘 바뀌지 않는 기준만 적는다. 진행 상황은 `DEV_LOG.md`에 쓴다.

## 1. 개요

- 이름 / 목적 / 핵심 사용자: 매매 복기 — 외부 유료 AI 없이 규칙 기반 코치·빠른 입력·CSV 자동 매칭으로 매매를 복기하고, GitHub(Pages + Private 데이터 리포 + Actions)에서 자체 완결적으로 운영 / 개인 트레이더 1인
- 플랫폼 / 언어 / 프레임워크:
  - **GitHub Pages 정적 웹앱 (`web/`)**: 바닐라 HTML·CSS·ES Modules JS, Zero-AI 규칙 코치, 브라우저 CSV FIFO 파서, GitHub Contents API 직통신(Private 데이터 리포) + `localStorage` 로컬 모드
  - **GitHub Actions 자동화 (`.github/`)**: Pages 자동 배포, Issue Form → 원장/일지 자동 반영, 주간 통계 리포트(`reports/summary.md`), CI 테스트
  - **로컬 백엔드 (`app/`, 보존)**: Python 3.13 / FastAPI, 기본값 `COACH_MODE=rule` + `STORAGE_BACKEND=local` (옵션으로 기존 Claude API / Google Drive 유지)
- 실행·테스트 방법:
  - GitHub Pages: `web/` 자동 배포
  - Python 테스트: `.venv\Scripts\python -m pytest -q`
  - Web JS 테스트: `node --test tests/test_web_modules.mjs`
  - 로컬 실행: `run.bat` 또는 `.venv\Scripts\python -m app.server`

## 2. 기능 보존 목록

| ID | 기능 | 관련 코드·이벤트 | 기대 동작 | 검사 결과 |
| --- | --- | --- | --- | --- |
| F-001 | 채팅 복기 | `POST /api/chat`, `rule_coach.py`, `coach.py` | Zero-AI 규칙 코치 기본 응답 + 매매/교훈 자동 기록 (`claude` 옵션 유지) | 통과 (Zero-AI), 실제 Claude API 미검증 |
| F-002 | 매매 원장 | `repository.py`, `web/js/repository.js` `ledger/trades.csv` | 28개 고정 컬럼, 손익 자동 계산, 수정·삭제 | 통과 (Python & JS) |
| F-003 | 날짜별 대화·일지 | `chats/…json`, `journal/…md` | 날짜별 저장·재로드, 분류별 일지 자동 생성 | 통과 (Python & JS) |
| F-004 | 통계 | `GET /api/stats`, `web/js/repository.js` | 승률·손익비·원칙준수율·원칙효과 비교·실수 TOP5 | 통과 (Python & JS) |
| F-005 | 드라이브 저장 | `storage.py` `DriveStorage` | `TradingReview/` 아래 동일 구조 (옵션 유지) | 미검증 (자격증명 없음) |
| F-006 | 자동 분류·채팅방 | `classify.py`, `web/js/classify.js`, `room` 태그 | 11개 방, 분류 우선순위, 이전 원장 이전 | 통과 (Python & JS) |
| F-007 | 체결 CSV 가져오기 | `importers/csv_import.py`, `web/js/csv-import.js` | EUC-KR/UTF-8 인식, FIFO 왕복 매매 묶기, 중복 제거 | 통과 (Python & JS) |
| F-008 | GitHub Pages 웹앱 + Private 리포 동기화 | `web/*`, `GitHubRepoStorage` | 서버/AI 없이 브라우저 단독 실행, Private 리포 자동 커밋, Public 경고 | 단위·문법 통과 (실제 GitHub PAT 동기화 미검증) |
| F-009 | GitHub Issues/Actions 자동화 | `.github/*`, `app/github_actions.py` | Issue Form → 원장/일지/피드백 코멘트, 주간 `reports/summary.md`, Pages 배포 | CLI·YAML 통과 (실제 Actions 런 미검증) |
| F-010 | 차트 사진 자동 생성 + `Ctrl+V` 첨부 + 드라이브 미러링 | `app/charts.py`, `app/drive_sync.py`, `web/js/chart-canvas.js`, `sync-charts-and-drive.yml` | 무료 시세 API 타점 캔들차트 생성, 채팅/모달 `Ctrl+V` 첨부, 일지 임베드, 구글 드라이브 MD5 증분 미러링 | 단위·모의 테스트 통과 (실제 외부 시세/드라이브 런 미검증) |
| F-010 | 자동 타점 차트 & 채팅 `Ctrl+V` 첨부 | `app/charts.py`, `web/js/chart-canvas.js`, `web/js/app.js` | 무료 시세 API 캔들차트 PNG/SVG 자동 생성, 채팅 `Ctrl+V`/드래그 첨부, 일지 자동 임베드, 확대 라이트박스 | 단위·SVG·JS 테스트 통과 (실제 시세 API 호출 미검증) |
| F-011 | 구글 드라이브 자동 증분 미러링 | `app/drive_sync.py`, `sync-charts-and-drive.yml` | Private 데이터 리포의 차트 사진 + 복기 문서를 MD5 비교로 구글 드라이브에 자동 미러링 | Mock 단위 테스트 통과 (실제 Drive 인증 미검증) |

## 3. 디자인

- 메신저형 채팅 + 빠른 명령 칩 + 빠른 입력/복기 모달 + 우측 패널 3탭(이 날 / 통계 / 데이터, 마지막 탭 기억), 모바일(860px 미만)은 '기록' 버튼으로 패널 토글
- 날짜 ◀ ▶ 이동, 알림은 토스트(alert 금지), 매매 삭제는 확인창 대신 '되돌리기' 토스트, 단축키(`Alt+N`·`Alt+←/→`·`Alt+T`·`/`·`?`·`Esc`)
- 시스템 폰트(맑은 고딕), 글래스모피즘 경량 스타일, 라이트/다크 자동, 수익 빨강·손실 파랑(국내 관례), 외부 CDN 의존성 0

## 4. 성능

- 원장은 메모리에 캐시, 변경 시에만 저장소에 기록. GitHub API는 파일 SHA 캐시 및 로컬 미러링으로 불필요한 요청 최소화.

## 5. 폴더 구조

- `web/`(GitHub Pages 정적 웹앱), `.github/`(워크플로우·이슈 템플릿), `app/`(Python 로컬 서버·규칙 코치·Actions CLI·기존 연동), `tests/`(Python·JS 테스트), `docs/`
- 데이터 구조는 `app/repository.py` 및 `web/js/repository.js`가 공통 기준. 경로·컬럼 변경 시 마이그레이션 필요.
- AI 탐색 제외 대상: `.venv/`, `.git/`, `local_data/`, 캐시, `docs/archive/`

## 6. 데이터·보안

- 권장 구조: 앱 코드 = Public 리포(GitHub Pages), 개인 매매 데이터 = 별도 **Private 데이터 리포**(CSV·JSON·MD, UTF-8).
- 비밀값: `.env`, `credentials.json`, `token.json`(`.gitignore` 포함), GitHub Fine-grained PAT(사용자 브라우저 `localStorage` 또는 GitHub Actions Secret에만 보관).
