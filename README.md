# 매매 복기 (Trading Review) — Zero-AI · GitHub Native

외부 유료 AI API·로컬 서버·구글 드라이브 없이, **GitHub 하나만으로 동작하는 무료 매매 복기 웹앱 & 자동화 시스템**입니다.

- **Zero-AI 규칙 코치**: 자연어 채팅(`삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수`) 또는 빠른 입력 폼으로 매매를 기록하면 즉시 자동 분류·손익 계산·복기 질문·과거 실수 패턴 경고를 제공합니다.
- **GitHub Pages 단독 웹앱 (`web/`)**: PC·모바일 어디서나 브라우저로 바로 접속해 사용합니다.
- **안전한 Private 데이터 리포지토리 분리**: 앱 코드는 Public(GitHub Pages), 개인 매매 원장·일지는 별도 **Private 데이터 리포지토리**(예: `Tradingreview-data`)에 GitHub API로 자동 커밋합니다. (토큰 미연결 시에도 브라우저 로컬 모드로 즉시 사용 가능)
- **GitHub Issues & Actions 자동화**: Issue Form 제출 시 원장·일지 자동 반영 및 규칙 기반 피드백 코멘트, 매주 일요일 자동 통계 리포트(`reports/summary.md`) 생성.
- **차트 사진 자동 확보 (가상 PC 불필요)**:
  - **채팅 `Ctrl+V` / 드래그앤드롭 / `📎` 첨부**: HTS·트레이딩뷰 캡처를 바로 붙여 넣으면 `charts/YYYY/MM/`에 저장되고 매매 원장(`chart_path`)과 복기 일지(`journal/*.md`)에 자동 임베드됩니다.
  - **자동 타점 캔들차트 생성**: GitHub Actions(`sync-charts-and-drive.yml`)가 무료 공개 시세 API(Yahoo Finance=국장/미장/해선/옵션, Binance·Upbit=코인)로 캔들을 받아 진입가·청산가·MA5/MA20·거래량이 표시된 PNG 차트를 자동 생성합니다. (코인 종목은 웹앱에서 원클릭 즉시 생성 가능)
- **구글 드라이브 자동 미러링 (선택)**: GitHub Secrets에 `GOOGLE_TOKEN_JSON` 또는 `GOOGLE_SERVICE_ACCOUNT_JSON`만 등록하면 Actions가 차트 사진(`charts/*.png`)과 복기 문서(`journal/*.md`, `ledger/trades.csv`, `reports/summary.md`)를 구글 드라이브 `TradingReview/` 폴더로 증분 동기화합니다.
- **기존 로컬 앱 100% 보존**: 필요 시 Windows 로컬 FastAPI(`run.bat`)에서도 `COACH_MODE=rule`(기본) 또는 `claude` 모드로 실행할 수 있습니다.

---

## GitHub에서 바로 시작하기 (3분 설정)

### 1. GitHub Pages 켜기 (앱 호스팅)
1. 이 저장소의 **Settings → Pages** → Build and deployment Source를 **GitHub Actions**로 선택합니다.
2. `main` 브랜치에 푸시하면 `.github/workflows/deploy-pages.yml`이 `web/`을 자동 배포합니다.
3. 발급된 `https://<아이디>.github.io/Tradingreview/` 주소로 PC·모바일에서 접속합니다.

### 2. Private 데이터 리포지토리 연결 (개인 손익 보호)
1. GitHub에 새 **Private** 저장소(예: `Tradingreview-data`)를 생성합니다(README 초기화 권장).
2. **GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens**에서 새 토큰을 발급합니다.
   - Repository access: 방금 만든 **Private 데이터 저장소 1개만** 선택
   - Permissions: **Contents → Read and write**만 허용
3. 웹앱 좌측 상단 **GitHub 연결** 버튼 → 아이디, Private 저장소 이름, 토큰 입력 → **연결 확인 & 불러오기**.
   - 토큰은 브라우저 `localStorage`에만 보관되며 앱 코드·서버로 전송되지 않습니다.

### 3. (선택) GitHub Actions 자동 차트·리포트·구글 드라이브 미러링
- 앱 저장소 **Settings → Secrets and variables → Actions**에 아래 값을 등록하면 자동 차트 생성(`sync-charts-and-drive.yml`), 주간 리포트(`weekly-report.yml`), Issue 복기(`issue-to-ledger.yml`)가 Private 데이터 저장소에 자동 커밋됩니다.
  - Variable `DATA_REPO`: `<아이디>/Tradingreview-data`
  - Secret `DATA_REPO_TOKEN`: 위에서 만든 Fine-grained PAT
- **구글 드라이브 자동 미러링까지 켜려면** 아래 중 하나를 Secret에 추가합니다:
  - 개인 구글 드라이브: Secret `GOOGLE_TOKEN_JSON` (로컬 OAuth 1회 로그인으로 발급된 `token.json` 내용)
  - 서비스 계정 공유 폴더: Secret `GOOGLE_SERVICE_ACCOUNT_JSON` + Secret/Variable `GOOGLE_DRIVE_FOLDER_ID`

---

## 분류와 11개 채팅방

모든 매매는 **자산군 × 스타일**로 자동 분류되며, 규칙은 [app/classify.py](app/classify.py) 및 [web/js/classify.js](web/js/classify.js)에서 동일하게 유지됩니다.

| 채팅방 | 자산군 (`asset_class`) | 스타일 (`style`) |
| --- | --- | --- |
| 전체 (자동 분류) | 아무 매매나 입력 → 자동 분류 후 해당 방으로 태그 | |
| 국내주식 단타 / 스윙 / 장투 | `kr_stock` | `day` / `swing` / `long` |
| 미국주식 단타 / 스윙 / 장투 | `us_stock` | `day` / `swing` / `long` |
| 코인현물 | `crypto_spot` | 기록만 함 |
| 코인선물 | `crypto_futures` | 기록만 함 |
| 해외선물 | `overseas_futures` | 기록만 함 |
| 0DTE옵션 | `options_0dte` | 기록만 함 |

---

## 데이터 구조 (GitHub / 로컬 / 드라이브 100% 공통)

```text
<데이터 저장소 루트>/
├─ ledger/trades.csv                 전체 매매 원장 (1행 = 1매매, 29개 고정 컬럼, chart_path 포함, UTF-8 BOM)
├─ charts/YYYY/MM/*.png              자동 타점 캔들차트 + 채팅 Ctrl+V 첨부 차트 이미지
├─ chats/YYYY/MM/YYYY-MM-DD.json     그날의 대화 기록(room 태그·첨부 차트 포함) + 교훈 메모
├─ journal/YYYY/MM/YYYY-MM-DD.md     그날의 복기 일지 (분류별 섹션 + 차트 이미지 자동 임베드)
├─ executions/<출처>.csv             체결 CSV 원본 (중복 없이 누적, FIFO 왕복 매칭)
└─ reports/summary.md                GitHub Actions 주간/자동 통계 리포트
```

---

## Zero-AI 규칙 코치 사용 예시

- **자연어 한 줄 기록**: `삼성전자 롱 72000 74500 100주 근거: 거래량 돌파 원칙 준수 등급 A`
- **간편 기록**: `BTC 숏 -2.5% 손절지연 감정: 조급 원칙 위반`
- **복기 보완**: 코치 질문에 그대로 답하거나 `청산이유: 목표가 도달 / 감정: 차분 / 등급 B`
- **통계·실수 조회**: `/통계`, `이번 달 승률 어때?`, `/미복기`
- **교훈 메모 / 삭제**: `교훈: 손절 라인 이탈 시 즉시 청산`, `삭제 <매매ID>`
- **빠른 입력 모달**: 상단 **+ 빠른 입력** 또는 우측 패널 매매 카드의 **복기/수정** 버튼으로 체크칩 클릭 입력
- **CSV 체결 가져오기**: 국내 증권사(EUC-KR)·바이낸스 등 체결 CSV를 올리면 브라우저에서 바로 FIFO 왕복 매매로 묶어 자동 분류

---

## 로컬 실행 및 테스트 (기존 기능 유지)

```powershell
# Python 단위 테스트 (34개)
.venv\Scripts\python -m pytest -q

# Web JS 모듈 테스트 (Node 22+)
node --test tests/test_web_modules.mjs

# 로컬 FastAPI 서버 실행 (기본값: Zero-AI 규칙 코치 + 로컬 폴더 저장, API 키 불필요)
.venv\Scripts\python -m app.server
```

기존 Claude API 코치나 구글 드라이브 저장을 원하면 `.env`에서 `COACH_MODE=claude`, `STORAGE_BACKEND=drive`로 전환할 수 있습니다.

## 보안

- `.env`, `credentials.json`, `token.json` 및 GitHub PAT는 절대 코드·커밋에 포함하지 마세요.
- 개인 매매 기록은 반드시 **Private 데이터 저장소**에 보관하세요.
