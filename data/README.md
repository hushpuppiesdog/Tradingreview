# TradingReview 데이터 폴더

이 폴더는 매매 복기 앱이 자동으로 관리합니다. 파일 이름·위치를 직접 바꾸지 마세요.

| 경로 | 내용 |
| --- | --- |
| `ledger/trades.csv` | 전체 매매 원장. 1행이 1매매. 구글 시트로 열어 `asset_class`·`style` 열로 필터하세요. |
| `charts/YYYY/MM/*.png` | 자동 생성된 타점 캔들차트 및 채팅 `Ctrl+V` 첨부 차트 이미지 |
| `chats/YYYY/MM/YYYY-MM-DD.json` | 그날 나눈 복기 대화 원본(메시지마다 `room` 태그)과 교훈 메모 |
| `journal/YYYY/MM/YYYY-MM-DD.md` | 그날 매매·교훈·차트 이미지를 분류별로 정리한 복기 일지 (자동 생성) |
| `executions/<출처>.csv` | 증권사·거래소에서 가져온 체결 원본 (중복 없이 누적). 원장의 `source`가 `chat`이 아닌 매매는 여기서 계산됨 |
| `reports/summary.md` | GitHub Actions가 자동 갱신하는 전체·월별 통계 리포트 |

자산군(asset_class): `kr_stock`=국내주식, `us_stock`=미국주식, `crypto_spot`=코인현물, `crypto_futures`=코인선물, `overseas_futures`=해외선물, `options_0dte`=0DTE옵션
스타일(style): `day`=단타, `swing`=스윙, `long`=장투
채팅방(room): `all`=전체 (자동 분류), `kr_stock.day`=국내주식 단타, `kr_stock.swing`=국내주식 스윙, `kr_stock.long`=국내주식 장투, `us_stock.day`=미국주식 단타, `us_stock.swing`=미국주식 스윙, `us_stock.long`=미국주식 장투, `crypto_spot`=코인현물, `crypto_futures`=코인선물, `overseas_futures`=해외선물, `options_0dte`=0DTE옵션

원장 컬럼: id, trade_date, entry_date, asset_class, style, market, symbol, name, side, entry_price, exit_price, quantity, fees, pnl, pnl_pct, holding, setup, entry_reason, exit_reason, emotion, mistakes, followed_plan, grade, lesson, chart_path, source, source_ref, created_at, updated_at
