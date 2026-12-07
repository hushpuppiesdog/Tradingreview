# 주요 오류 및 TroubleShooter

### [ERR-001] 자연어 파서에서 `등급 A`의 `A`를 미국주식 티커로 오인
- **발생 원인**: `_extract_symbol_and_name` / `extractSymbolAndName`에서 대문자 영문 1~5글자 정규식이 한글 종목명 검사보다 먼저 실행되어 `"삼성전자 ... 등급 A"`의 `A`를 티커로 추출함.
- **해결 방법**: 심볼 추출 전 `등급 [A-F]` 및 명시적 `키:값` 필드(`근거:`, `교훈:` 등)를 제거하는 전처리 함수(`_strip_meta_for_symbol` / `stripMetaForSymbol`)를 Python과 JS 양쪽에 추가.
- **방지책**: `tests/test_rule_coach.py`와 `tests/test_web_modules.mjs`에 한글 종목명 + `등급 A` 회귀 테스트 추가.

### [ERR-002] 거래 수량 `10주`를 보유기간 `10주(weeks)`로 오인해 스윙으로 분류
- **발생 원인**: 보유기간 정규식 `\d+\s*(?:...|주|...)`가 주식 수량 표현인 `10주`까지 매칭하여 `guess_style`이 `swing`을 반환함.
- **해결 방법**: 주 단위 보유기간은 `주일`, `주간`, `주 보유`처럼 기간 의미가 명확한 표현만 매칭하도록 Python·JS 정규식 동시 수정.
- **방지책**: `NVDA 롱 130 136.5 10주` 당일 단타 분류 회귀 테스트 추가.
