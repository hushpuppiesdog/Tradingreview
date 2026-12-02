# 프로젝트 명세

> 잘 바뀌지 않는 기준만 적는다. 진행 상황은 `DEV_LOG.md`에 쓴다.

## 1. 개요

- 이름 / 목적 / 핵심 사용자: 매매 복기 — 채팅으로 매매를 이야기하면 Claude 코치가 복기를 돕고, 기록을 구글 드라이브에 일관된 구조로 저장 / 개인 트레이더 1인
- 플랫폼 / 언어 / 프레임워크: Windows 로컬 웹앱 / Python 3.13 / FastAPI + 바닐라 HTML·JS, Anthropic SDK(Claude Opus 5.5, 구조화 출력), Google Drive API v3
- 실행·테스트 방법: `run.bat` 또는 `.venv\Scripts\python -m app.server` / `.venv\Scripts\python -m pytest -q`

## 2. 기능 보존 목록

| ID | 기능 | 관련 코드·이벤트 | 기대 동작 | 검사 결과 |
| --- | --- | --- | --- | --- |
| F-001 | 채팅 복기 | `POST /api/chat`, `coach.py` | 답장 + 매매/교훈 자동 기록 | 스텁으로 통과, 실제 API 미검증 |
| F-002 | 매매 원장 | `repository.py` `ledger/trades.csv` | 고정 컬럼, 손익 자동 계산, 수정·삭제 | 통과 |
| F-003 | 날짜별 대화·일지 | `chats/…json`, `journal/…md` | 날짜별 저장·재로드, 일지 자동 생성 | 통과 (로컬 백엔드) |
| F-004 | 통계 | `GET /api/stats` | 승률·손익비·원칙준수율·실수 TOP5 | 통과 |
| F-006 | 자동 분류·채팅방 | `classify.py`, `room` 태그 | 11개 방, 분류 우선순위, 이전 원장 이전 | 통과 |
| F-005 | 드라이브 저장 | `storage.py` `DriveStorage` | `TradingReview/` 아래 동일 구조 | 미검증 (자격증명 없음) |

## 3. 디자인

- 메신저형 채팅 + 우측 통계/기록 패널, 모바일(860px 미만)은 '기록' 버튼으로 패널 토글
- 시스템 폰트(맑은 고딕), 라이트/다크 자동, 수익 빨강·손실 파랑(국내 관례)

## 4. 성능

- 원장은 메모리에 캐시, 변경 시에만 드라이브에 업로드. 드라이브 파일 ID 캐시.

## 5. 폴더 구조

- `app/`(서버·저장소·코치), `app/static/`(UI), `tests/`, `docs/`
- 드라이브 데이터 구조는 `app/repository.py` 상단 주석과 README가 기준. 경로·컬럼 변경 시 마이그레이션 필요.
- AI 탐색 제외 대상: `.venv/`, `.git/`, `local_data/`, 캐시, `docs/archive/`

## 6. 데이터·보안

- 데이터 원본: 구글 드라이브 `TradingReview/`(CSV·JSON·MD, UTF-8). 드라이브 권한 `drive.file`만 사용.
- 비밀값: `.env`(API 키), `credentials.json`, `token.json` — `.gitignore` 포함.
