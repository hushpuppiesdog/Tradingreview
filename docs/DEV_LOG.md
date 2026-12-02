# 개발 기록

> 규칙: 최신 기록을 위에 쓴다. AI는 작업 시작 시 `현재 상태`와 최근 2~3개 기록만 읽는다. 번호는 같은 종류의 마지막 번호 +1. 약 500줄을 넘으면 오래된 기록을 `docs/archive/DEV_LOG_YYYY.md`로 옮긴다. 모든 내용은 익명화한다.

## 현재 상태

- 진행 중 작업: 없음 (TASK-002 분류·채팅방 완료)
- 승인된 수정 범위: 최초 구현 (사용자 요청)
- 알려진 오류: 없음
- 다음 단계: 실제 API 키·드라이브 자격증명으로 실사용 검증, 체결 내역 자동 수집 범위 결정

## 기록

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
