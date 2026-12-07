# 개발 기록

> 규칙: 최신 기록을 위에 쓴다. AI는 작업 시작 시 `현재 상태`와 최근 2~3개 기록만 읽는다. 번호는 같은 종류의 마지막 번호 +1. 약 500줄을 넘으면 오래된 기록을 `docs/archive/DEV_LOG_YYYY.md`로 옮긴다. 모든 내용은 익명화한다.

## 현재 상태

- 진행 중 작업: 없음 (TASK-005 자동 타점 차트 + 채팅 `Ctrl+V` 첨부 + 구글 드라이브 자동 미러링 완료)
- 승인된 수정 범위: 가상 PC 없는 차트 자동화(자동 캔들차트 + 채팅 `Ctrl+V` 첨부 + 일지 임베드) 및 GitHub → 구글 드라이브 증분 미러링
- 알려진 오류: 없음
- 다음 단계: GitHub 원격 푸시 후 Pages 활성화, Private 데이터 리포 연결, (선택) 구글 드라이브 시크릿 등록

## 기록

### TASK-005 — 자동 타점 캔들차트 · 채팅 Ctrl+V 차트 첨부 · 구글 드라이브 증분 미러링

- 일시 / AI·모델: 2026-12-07 20:45 (Asia/Seoul) / Gemini
- 요청 요약 / 승인 범위: 가상 PC 없이 차트 사진 자동 확보(자동 타점 캔들차트 + 채팅 `Ctrl+V` 첨부 + 일지 임베드) + GitHub Private 리포에서 구글 드라이브로 차트·문서 자동 미러링
- 변경 파일과 이유:
  - `app/charts.py`(신규): 무료 시세 API(Yahoo Finance/Binance/Upbit) 캔들 조회 + 진입/청산가·MA5/20·거래량 차트 렌더러(`matplotlib` PNG + 무의존성 SVG 폴백) + 일지 자동 임베드
  - `app/storage.py`: `LocalStorage`·`DriveStorage`에 바이너리 이미지 저장(`write_bytes`/`read_bytes`) 및 이미지 MIME 추가
  - `app/drive_sync.py`(신규): GitHub Actions 헤드리스용 구글 드라이브 MD5 증분 미러링 CLI(`GOOGLE_TOKEN_JSON` / `GOOGLE_SERVICE_ACCOUNT_JSON` 지원)
  - `app/repository.py`, `web/js/repository.js`: `chart_path` 컬럼(하위 호환 29열) 추가, 일지 마크다운 이미지 자동 임베드(`../../../charts/...`), GitHub Contents API 이미지 Base64 커밋·Private 이미지 로딩
  - `web/js/chart-canvas.js`(신규), `web/js/app.js`, `web/index.html`, `web/styles.css`: 채팅 `Ctrl+V`/드래그앤드롭/`📎` 차트 첨부·압축·미리보기, 브라우저 내 코인 원클릭 자동 캔들차트 PNG 생성, 확대 라이트박스
  - `.github/workflows/sync-charts-and-drive.yml`(신규), `.github/workflows/issue-to-ledger.yml`: 자동 PNG 차트 렌더링 + 구글 드라이브 미러링 자동화
  - `tests/test_charts_and_drive.py`(신규), `tests/test_web_modules.mjs`: 차트 생성·일지 임베드·드라이브 증분 미러링·웹 차트 저장 테스트
  - `README.md`, `docs/PROJECT.md`, `docs/DEV_LOG.md`, `Basic/대화내역.md`: 문서 갱신
- 백업 / 완료 커밋: `b82f0e8` → 로컬 커밋 직후 기록
- 검증:
  - Python `pytest -q`: 통과 (37/37)
  - Web JS `node --test tests/test_web_modules.mjs`: 통과 (3/3)
  - `node --check web/js/app.js` & `web/js/chart-canvas.js`: 통과
  - `.github/**/*.yml` 6건 YAML 구문 검증: 통과
  - 실제 Yahoo/Binance 라이브 API 호출 및 실제 Google Drive/Actions 업로드: 미검증 (원격 푸시 및 시크릿 설정 후 검증)
- 오류·결정 ID: DEC-006
- 자체 리뷰: 워크플로우 간 `GOOGLE_DRIVE_FOLDER_ID` 참조 방식(`vars` vs `secrets`) 불일치를 점검 중 발견해 양쪽 모두 `secrets || vars` 폴백으로 통일함.

### DEC-006 — 가상 PC 없는 2트랙 차트 자동화 + GitHub→드라이브 증분 미러링

- 배경·대안: 실시간 키움 HTS 화면 캡처 등은 Windows 가상 PC(VPS) 유지·보안 부담이 큼.
- 선택과 이유 / 승인: ① 무료 공개 시세 API 기반 GitHub Actions 자동 타점 캔들차트(PNG/SVG) + ② 웹앱 채팅 `Ctrl+V` 캡처 붙여넣기(본인 추세선 보존) + ③ GitHub Actions에서 구글 드라이브로 MD5 비교 증분 미러링 조합 채택. 가상 PC 비용 0원, 사용자 명시적 승인 완료.

### TASK-004 — Zero-AI 규칙 코치 및 GitHub 자체 완결형 아키텍처 혁신

- 일시 / AI·모델: 2026-12-07 20:35 (Asia/Seoul) / Gemini
- 요청 요약 / 승인 범위: 외부 AI 모델 없이 GitHub에서 자체적으로 동작하도록 혁신 (전체 혁신안 + Public 앱 / Private 데이터 리포 분리 승인)
- 변경 파일과 이유:
  - `app/rule_coach.py`(신규): Zero-AI 자연어 파서·멀티턴 복기 질문·과정 중심 피드백·통계 응답 코치
  - `app/github_actions.py`(신규): GitHub Issue Form 파싱·원장/일지 반영·주간 리포트(`reports/summary.md`) 생성 CLI
  - `app/config.py`, `app/server.py`, `.env.example`: 로컬 서버 기본값을 `COACH_MODE=rule`, `STORAGE_BACKEND=local`로 전환 (기존 `claude`/`drive` 옵션 보존)
  - `web/*`(신규): GitHub Pages용 무설치·무빌드 정적 웹앱 (`classify.js`, `csv-import.js`, `repository.js`, `rule-coach.js`, `app.js`, `index.html`, `styles.css`) — 빠른 입력/복기 모달, 원칙 준수 승률 비교 바, 브라우저 CSV FIFO, Private 데이터 리포 GitHub Contents API 직통신 및 Public 경고 포함
  - `.github/workflows/{deploy-pages,ci,issue-to-ledger,weekly-report}.yml`, `.github/ISSUE_TEMPLATE/trade-review.yml`(신규): Pages 자동 배포, Issue→원장 자동 반영, 주간 리포트, Python+JS CI
  - `tests/test_rule_coach.py`, `tests/test_github_actions.py`, `tests/test_web_modules.mjs`(신규): Python·JS 단위/통합 테스트
  - `README.md`, `docs/PROJECT.md`, `docs/DEV_LOG.md`: 아키텍처·설정 가이드 갱신
- 백업 / 완료 커밋: `c4e0f6e` (`backup/pre-github-zero-ai`) → `8f6462d`
- 검증:
  - Python 단위 테스트 (`pytest -q`): 통과 (34/34)
  - Web JS 모듈 테스트 (`node --test tests/test_web_modules.mjs`): 통과 (3/3)
  - `web/js/app.js` 문법 검사 (`node --check`): 통과
  - `.github/**/*.yml` YAML 구문 검증: 통과 (5/5)
  - 로컬 FastAPI Zero-AI 상태 확인 (`TestClient /api/status`): 통과
  - 실제 GitHub Pages 배포·PAT 직통신·Actions 실행: 미검증 (원격 푸시 전)
- 오류·결정 ID: DEC-005
- 자체 리뷰: 초기 테스트에서 `등급 A`의 `A`가 영문 티커로 오인되고, `10주`(수량)가 보유기간 `10주(weeks)`로 오인되는 엣지 케이스 2건 발견 → 심볼 추출 전 메타/필드 스트립 및 기간 정규식을 `주일/주간/주 보유`로 한정해 Python·JS 동시 수정 후 재검증 완료.

### DEC-005 — Zero-AI + Public 앱 / Private 데이터 리포 분리 아키텍처

- 배경·대안: 기존 구조는 유료 Claude API + 로컬 PC FastAPI + 구글 드라이브 OAuth가 필요해 진입장벽과 비용이 컸음. (대안 B: Issues+Actions 전용은 실시간 메신저/대시보드 UX 손실, 대안 C: 로컬 앱 유지+Rule 전환은 PC 종속성 잔존)
- 선택과 이유 / 승인: GitHub Pages 정적 웹앱(Public) + Zero-AI 규칙 코치/빠른 입력 + GitHub Contents API 직통신(별도 Private 데이터 리포) + GitHub Issues/Actions 자동화 채택. 기존 Python `app/`은 삭제하지 않고 Actions 엔진 및 로컬 Zero-AI 서버로 계승. 사용자 명시적 승인 완료.

### TASK-003 — 체결 내역 자동 수집 뼈대 + 공개 저장소 준비

- 일시 / AI·모델: 2026-12-02 (Asia/Seoul) / Claude Opus 5.5
- 요청 요약: 어디서 거래가 나든 자동 분류(우선 뼈대), 개인정보 가리고 GitHub Public 커밋·푸시
- 변경 파일: `app/importers/*`(신규), `app/sync.py`(신규), `app/repository.py`(source·source_ref 열, 일괄 반영), `app/server.py`, `app/coach.py`, `app/config.py`, `app/static/index.html`, `tests/test_import.py`(신규), `.gitignore`, `.gitattributes`, `.env.example`, `README.md`
- 검증: 단위 테스트 28개 통과 / CSV 업로드 API·화면 확인 / API 연동은 미구현(뼈대)
- 결정: DEC-004
- 미해결: 연동별 fetch 구현, 자동 수집 매매 삭제 후 재수집 시 부활, 커밋 작성자를 GitHub noreply로 교체

### DEC-004 — 체결 → 매매 변환

- 선택: 체결 원본을 출처별 CSV로 누적하고, 매번 전체 체결로 왕복 매매를 다시 계산(포지션 0→0이 1건, 결정적 id). 복기 필드는 가져오기 때 건드리지 않음.
- 이유: 증권사마다 '매매' 정의가 없고 체결만 줌. 재계산 방식이라 중복 업로드·순서 뒤섞임에도 결과가 같음.

### TASK-002 — 자산군·스타일 자동 분류와 분류별 채팅방

- 일시 / AI·모델: 2026-12-02 (Asia/Seoul) / Claude Opus 5.5
- 요청 요약: 국내/미국 주식(단타·스윙·장투), 코인현물·선물, 해외선물, 0DTE옵션 매매를 자동 분류하고 채팅방도 분류
- 변경 파일: `app/classify.py`(신규), `app/repository.py`, `app/coach.py`, `app/server.py`, `app/static/index.html`, `tests/test_classify.py`(신규), `tests/test_repository.py`, `README.md`
- 검증: 단위 테스트 20개 통과 / 방 라우팅 E2E(스텁 코치) 통과 / UI 넓은·좁은 화면 확인 / 실제 Claude·드라이브 미검증
- 결정: DEC-003
- 자체 리뷰: 처음엔 방 기본값이 규칙보다 앞서 국내주식 방의 비트코인이 국내주식으로 분류됨 → '확실한 단서 > 방 > 약한 추정' 순서로 수정, 테스트 추가
- 미해결: 증권사·거래소 체결 내역 자동 수집은 미구현(범위 확인 필요)

### DEC-003 — 채팅방 저장 방식

- 선택: 방마다 파일을 나누지 않고 날짜별 대화 파일 하나에 메시지마다 `room` 태그. 원장에는 `asset_class`·`style` 열 추가, 방은 둘에서 계산.
- 이유: 전체 방과 분류 방이 같은 메시지를 중복 저장하지 않음. 원장 하나를 구글 시트에서 열 필터로 볼 수 있음. 이전 원장은 열 때 자동 분류 이전(migration).

### TASK-001 — 채팅형 매매 복기 앱 최초 구현

- 일시 / AI·모델: 2026-12-02 (Asia/Seoul) / Claude Opus 5.5
- 요청 요약: 채팅으로 주고받는 매매 복기 프로그램, 데이터는 구글 드라이브에 일관되게 정리
- 변경 파일: `app/*`, `app/static/index.html`, `tests/test_repository.py`, `README.md`, `run.bat`, `requirements.txt`, `.env.example`, `.gitignore`, `docs/*`
- 백업 / 커밋: 신규 프로젝트, git 미초기화
- 검증: 단위 테스트 5개 통과 / 서버·UI(스텁 코치, 로컬 저장소) 통과 / 실제 Claude 호출 미검증 / 실제 드라이브 저장 미검증
- 결정: DEC-001, DEC-002

### DEC-001 — 저장 구조

- 선택: 드라이브 `TradingReview/` 아래 `ledger/trades.csv`(원장) + `chats/YYYY/MM/날짜.json`(원본) + `journal/YYYY/MM/날짜.md`(일지). 원본은 드라이브만, PC엔 토큰만.
- 이유: CSV는 구글 시트로 바로 열림, 날짜별 파일로 충돌·용량 분산, 일지는 사람이 읽기 쉬움. Sheets API 없이 Drive API 하나로 해결.

### DEC-002 — 코치 호출 방식

- 선택: Messages API 구조화 출력(JSON: reply/trades/delete_trade_ids/notes) 1회 호출. 도구 루프·Managed Agents 미사용.
- 이유: 드라이브 접근은 사용자 PC에서 해야 하고, 턴마다 기록 결과가 스키마로 보장돼 데이터 일관성이 높음. 거절 시 서버측 fallback 사용.

## 양식

### TASK-001 — [작업명]

- 일시 / AI·모델: YYYY-MM-DD HH:mm (Asia/Seoul) / [모르면 `확인 불가`]
- 요청 요약 / 승인 범위: [개인정보 없이]
- 변경 파일과 이유: [목록·요약]
- 백업 / 완료 커밋: [작업 전 커밋 ID] → [작업 후 커밋 ID]
- 검증: [항목별 통과 / 실패 / 미검증]
- 오류·결정 ID: [ERR-001, DEC-001 또는 없음]
- 자체 리뷰 / 미해결: [내용]

### ERR-001 — [오류 제목]

- 증상·재현: [기록]
- 원인: [확인 / 가설 / 미확인]
- 해결·관련 파일: [기록]
- 재발 방지 테스트 / 상태: [기록] / 조사 중·해결·미검증

### DEC-001 — [결정 제목]

- 배경·대안: [기록]
- 선택과 이유 / 승인: [기록]
