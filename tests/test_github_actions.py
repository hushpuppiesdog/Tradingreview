"""GitHub Actions Zero-AI CLI (Issue Form 파싱·원장 반영·자동 리포트) 테스트."""
from pathlib import Path

from app.github_actions import generate_report_markdown, ingest_issue, main, parse_issue_form
from app.repository import Repository
from app.storage import LocalStorage

SAMPLE_ISSUE = """### 매매 날짜

2026-12-07

### 종목코드 / 티커

005930

### 종목명

삼성전자

### 방향

롱 (long)

### 자산군

자동 분류

### 매매 스타일

단타 (day)

### 증권사 / 거래소

키움

### 진입가

72000

### 청산가

74500

### 수량

100

### 셋업 / 전략

거래량 돌파

### 진입 근거

오전 눌림 후 거래량 동반 돌파

### 청산 이유

목표 저항선 도달

### 당시 감정

차분

### 실수 태그

- [ ] 뇌동매매
- [X] 조기익절
- [ ] 손절지연

### 원래 계획 준수 여부

원칙 준수 (Y)

### 과정 등급 (A~F)

A

### 한 줄 교훈

원칙대로 진입하면 심리가 흔들리지 않는다
"""


def test_parse_issue_form():
    d = parse_issue_form(SAMPLE_ISSUE)
    assert d["trade_date"] == "2026-12-07"
    assert d["symbol"] == "005930"
    assert d["name"] == "삼성전자"
    assert d["side"] == "long"
    assert d["style"] == "day"
    assert d["mistakes"] == ["조기익절"]
    assert d["followed_plan"] is True
    assert d["grade"] == "A"
    assert d["source"] == "github-issue"


def test_ingest_issue_and_generate_report(tmp_path: Path):
    saved, comment = ingest_issue(tmp_path, SAMPLE_ISSUE, issue_number="42")
    assert saved["asset_class"] == "kr_stock"
    assert saved["style"] == "day"
    assert saved["pnl"] == "250000"
    assert saved["source_ref"] == "issue-42"
    assert "자동 반영 완료" in comment
    assert "삼성전자" in comment

    # 일지와 원장 파일 생성 확인
    assert (tmp_path / "ledger" / "trades.csv").exists()
    assert (tmp_path / "journal" / "2026" / "12" / "2026-12-07.md").exists()

    # 리포트 생성 확인
    report = generate_report_markdown(tmp_path)
    assert "총 매매 수 | 1건" in report
    assert "승률 | 100.0%" in report
    assert "원칙 준수 (Y) | 1건 | 100.0%" in report
    assert "조기익절" in report


def test_cli_entrypoints(tmp_path: Path):
    issue_file = tmp_path / "issue.md"
    issue_file.write_text(SAMPLE_ISSUE, encoding="utf-8")
    comment_out = tmp_path / "comment.md"
    report_out = tmp_path / "data" / "reports" / "summary.md"

    rc1 = main([
        "ingest-issue",
        "--data-dir", str(tmp_path / "data"),
        "--body-file", str(issue_file),
        "--issue-number", "7",
        "--comment-out", str(comment_out),
    ])
    assert rc1 == 0
    assert comment_out.exists()

    rc2 = main([
        "generate-report",
        "--data-dir", str(tmp_path / "data"),
        "--out", str(report_out),
    ])
    assert rc2 == 0
    assert report_out.exists()
    repo = Repository(LocalStorage(tmp_path / "data"))
    assert len(repo.trades()) == 1
