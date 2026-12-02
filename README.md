# 매매 복기 (Trading Review)

채팅하듯 매매 이야기를 하면 Claude 코치가 질문을 던지며 복기를 도와주고,
대화에서 나온 매매·교훈을 **구글 드라이브의 정해진 폴더 구조**에 자동으로 정리하는 로컬 웹앱.

## 분류와 채팅방

모든 매매는 **자산군 × 스타일**로 자동 분류되고, 분류마다 채팅방이 따로 있다.

| 채팅방 | 자산군 (`asset_class`) | 스타일 (`style`) |
| --- | --- | --- |
| 전체 (자동 분류) | 아무 이야기나 — 코치가 분류해 해당 방으로 태그 | |
| 국내주식 단타 / 스윙 / 장투 | `kr_stock` | `day` / `swing` / `long` |
| 미국주식 단타 / 스윙 / 장투 | `us_stock` | `day` / `swing` / `long` |
| 코인현물 | `crypto_spot` | 기록만 함 |
| 코인선물 | `crypto_futures` | 기록만 함 |
| 해외선물 | `overseas_futures` | 기록만 함 |
| 0DTE옵션 | `options_0dte` | 기록만 함 |

분류 우선순위: ① 코치(Claude)가 대화로 판단한 값 → ② 종목코드·티커 같은 확실한 단서(6자리 코드=국내, 영문 티커=미국, BTC·USDT=코인, 코인 숏·PERP=코인선물, NQ·ES·CL=해외선물, 0DTE·5900C=옵션) → ③ 지금 있는 채팅방 → ④ 약한 추정(한글 종목명=국내).
스타일은 보유 기간으로 정한다(당일=단타, 30일 이하=스윙, 그 이상=장투). 규칙은 `app/classify.py`에 있다.

- **전체 방**에서 말하면 메시지에 분류 배지가 붙고, 그 분류 방에서도 보인다.
- **분류 방**에서 다른 자산 이야기를 하면(예: 국내주식 방에서 비트코인) 매매는 맞는 방으로 기록되고 `→ 코인현물`처럼 표시된다.
- 통화가 섞이므로 전체 방 통계는 금액 합계 대신 승률·평균 수익률·원칙 준수율을 보여준다.

## 체결 내역 자동 수집 (뼈대)

증권사·거래소의 **체결**을 가져와 같은 종목의 진입→청산 왕복을 **매매 1건**으로 묶고(물타기·분할청산·숏·포지션 뒤집기 지원), 자동 분류해 원장에 넣는다. 가져온 매매는 코치가 먼저 "복기해 볼까요?" 하고 근거·감정만 묻는다.

| 방식 | 상태 |
| --- | --- |
| CSV 업로드 (오른쪽 패널 → 체결 내역 가져오기) | **동작함.** 국내 증권사(EUC-KR)·바이낸스 등 헤더 자동 인식 (`app/importers/csv_import.py`의 별칭 표) |
| 업비트 / 바이낸스 현물·선물 / 한국투자증권 / IBKR API | **뼈대만.** `.env`에 키를 넣으면 목록에 '준비 중'으로 뜸. `app/importers/connectors.py`의 `fetch()`만 구현하면 됨 |
| 주기적 자동 수집 | `.env`의 `SYNC_INTERVAL_MIN` (분, 0=끔) |

- 같은 파일을 여러 번 올려도 체결 ID로 중복을 거른다. 채팅으로 적은 복기 내용은 다시 가져와도 덮어쓰지 않는다.
- API 키는 반드시 **조회 전용** 권한으로 발급할 것.
- 알려진 한계: 자동 수집된 매매를 삭제해도 같은 체결을 다시 가져오면 다시 생긴다.

## 구글 드라이브 데이터 구조

모든 데이터는 드라이브의 `TradingReview/` 폴더에만 저장된다(PC에는 로그인 토큰 외에 데이터를 남기지 않는다).

```
TradingReview/
├─ README.md                         폴더 구조 설명 (자동 생성)
├─ ledger/trades.csv                 전체 매매 원장 — 1행 = 1매매, 고정 컬럼, 분류 포함
├─ chats/YYYY/MM/YYYY-MM-DD.json     그날의 대화 원본 (메시지마다 채팅방 태그) + 교훈 메모
├─ journal/YYYY/MM/YYYY-MM-DD.md     그날의 복기 일지 (분류별 섹션, 자동 생성)
└─ executions/<출처>.csv             증권사·거래소에서 가져온 체결 원본 (중복 없이 누적)
```

- `trades.csv` 컬럼: `id, trade_date, entry_date, asset_class, style, market, symbol, name, side, entry_price, exit_price, quantity, fees, pnl, pnl_pct, holding, setup, entry_reason, exit_reason, emotion, mistakes, followed_plan, grade, lesson, created_at, updated_at`
- `market`은 증권사·거래소 이름(키움, 바이낸스 등). 분류가 없는 이전 원장은 열 때 자동으로 분류해 다시 저장한다.
- `mistakes`는 `;`로 구분한 태그(뇌동매매, 추격매수, 손절지연 …), `followed_plan`은 `Y/N`, `grade`는 과정 기준 A~F.
- 손익(`pnl`, `pnl_pct`)은 가격·수량으로 앱이 계산한다.
- 드라이브 권한은 `drive.file`(앱이 만든 파일만)만 요청한다. 다른 드라이브 파일은 읽지 않는다.

## 처음 설정 (1회)

### 1. Anthropic API 키
[console.anthropic.com](https://console.anthropic.com) 에서 API 키를 만든다.

### 2. 구글 드라이브 연결용 `credentials.json`
1. [Google Cloud Console](https://console.cloud.google.com/) → 새 프로젝트 생성
2. **API 및 서비스 → 라이브러리** → `Google Drive API` 사용 설정
3. **OAuth 동의 화면** → 외부(External) → 앱 이름 입력 → **테스트 사용자**에 본인 구글 계정 추가
4. **사용자 인증 정보 → 사용자 인증 정보 만들기 → OAuth 클라이언트 ID** → 애플리케이션 유형 **데스크톱 앱**
5. JSON 다운로드 → 이 폴더에 `credentials.json` 이름으로 저장

### 3. 실행
`run.bat` 더블클릭.
- 첫 실행 시 `.env`가 만들어지고 메모장이 열린다 → `ANTHROPIC_API_KEY=` 뒤에 키를 붙여 넣고 저장 → 다시 `run.bat`
- 구글 로그인 창이 뜨면 본인 계정으로 허용 (이후엔 `token.json`으로 자동 로그인)
- 브라우저에서 `http://127.0.0.1:8765` 가 열린다

수동 실행:
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.server
```

## 사용법
- 채팅창에 매매를 편하게 적는다: "오늘 에코프로 숏 쳤다가 손절 늦게 해서 -3% 났어"
- 코치가 빠진 정보(진입 근거, 감정, 계획 준수 여부 등)를 물어보고, 확인된 내용은 바로 원장에 기록된다.
- "이번 달 승률 어때?", "내가 제일 자주 하는 실수가 뭐야?" 같은 질문도 가능하다.
- 상단 날짜를 바꾸면 그날의 대화·매매를 다시 보고 이어서 복기할 수 있다.
- 오른쪽 패널: 월간/전체 통계, 자주 하는 실수, 그날 매매(삭제 가능), 교훈.

## 테스트
```powershell
.venv\Scripts\python -m pytest -q
```
드라이브 없이 점검하려면 `.env`에서 `STORAGE_BACKEND=local` (데이터가 `local_data/`에 같은 구조로 저장됨).

## 보안
`.env`, `credentials.json`, `token.json`은 비밀값이다. 공유·커밋하지 말 것(`.gitignore`에 포함).
