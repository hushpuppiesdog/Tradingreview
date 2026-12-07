"""Zero-AI 규칙 기반 복기 코치 테스트."""
from pathlib import Path

from app.repository import Repository
from app.rule_coach import RuleCoach, parse_trade_message
from app.storage import LocalStorage


def _make_repo(tmp_path: Path) -> Repository:
    return Repository(LocalStorage(tmp_path))


def test_parse_kr_stock_trade():
    p = parse_trade_message("삼성전자 롱 72000 74500 100주 근거: 거래량 돌파 원칙 준수 등급 A", "2026-12-07", "all")
    assert p["name"] == "삼성전자"
    assert p["side"] == "long"
    assert p["entry_price"] == 72000
    assert p["exit_price"] == 74500
    assert p["quantity"] == 100
    assert p["asset_class"] == "kr_stock"
    assert p["followed_plan"] is True
    assert p["grade"] == "A"
    assert "거래량 돌파" in p["entry_reason"]


def test_parse_crypto_short_auto_futures():
    p = parse_trade_message("오늘 BTC 숏 -2.5% 손절지연 감정: 조급", "2026-12-07", "kr_stock.day")
    assert p["symbol"] == "BTC"
    assert p["side"] == "short"
    assert p["pnl_pct"] == -2.5
    assert p["asset_class"] == "crypto_futures"
    assert "손절지연" in p["mistakes"]
    assert "조급" in p["emotion"]


def test_rule_coach_multiturn_and_stats(tmp_path: Path):
    repo = _make_repo(tmp_path)
    coach = RuleCoach(repo)

    # 1턴: 신규 매매 기록
    h1 = [{"role": "user", "content": "NVDA 롱 130 136.5 10주 근거: 돌파 원칙 준수"}]
    r1 = coach.respond("2026-12-07", "all", h1)
    assert len(r1["trades"]) == 1
    assert r1["room"] == "us_stock.day"
    saved = repo.upsert_trade(r1["trades"][0], "all")
    assert saved["pnl"] == "65"
    assert saved["pnl_pct"] == "5"

    # 2턴: 직전 질문에 대한 복기 보완 (청산 이유 + 감정 + 등급)
    h2 = h1 + [
        {"role": "assistant", "content": r1["reply"]},
        {"role": "user", "content": "청산이유: 목표가 도달 / 감정: 차분 / 등급 A"},
    ]
    r2 = coach.respond("2026-12-07", "all", h2)
    assert len(r2["trades"]) == 1
    assert r2["trades"][0]["id"] == saved["id"]
    updated = repo.upsert_trade(r2["trades"][0], "all")
    assert updated["grade"] == "A"
    assert updated["emotion"] == "차분"

    # 3턴: 통계 조회
    r3 = coach.respond("2026-12-07", "all", [{"role": "user", "content": "이번 달 승률 어때?"}])
    assert r3["trades"] == []
    assert "승률 100.0%" in r3["reply"]

    # 4턴: 교훈 메모
    r4 = coach.respond("2026-12-07", "all", [{"role": "user", "content": "교훈: 분할 익절 기준을 먼저 정하자"}])
    assert r4["notes"] == ["분할 익절 기준을 먼저 정하자"]

    # 5턴: 삭제
    r5 = coach.respond("2026-12-07", "all", [{"role": "user", "content": f"삭제 {saved['id']}"}])
    assert r5["delete_trade_ids"] == [saved["id"]]
