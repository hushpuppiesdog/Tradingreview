import pytest

from app.classify import ROOMS, guess_asset_class, guess_style, room_for
from app.repository import Repository
from app.storage import LocalStorage


@pytest.mark.parametrize("symbol,name,market,expected", [
    ("005930", "삼성전자", "", "kr_stock"),
    ("", "에코프로", "키움", "kr_stock"),
    ("TSLA", "", "", "us_stock"),
    ("BTC", "", "업비트", "crypto_spot"),
    ("BTCUSDT", "", "바이낸스 선물", "crypto_futures"),
    ("ETH-PERP", "", "", "crypto_futures"),
    ("NQZ5", "", "", "overseas_futures"),
    ("CL", "크루드오일", "", "overseas_futures"),
    ("SPX 5900C", "", "", "options_0dte"),
    ("QQQ", "0DTE 풋", "", "options_0dte"),
    ("", "", "", ""),
])
def test_guess_asset_class(symbol, name, market, expected):
    assert guess_asset_class(symbol, name, market) == expected


def test_guess_style():
    assert guess_style("30분") == "day"
    assert guess_style("3일") == "swing"
    assert guess_style("6개월") == "long"
    assert guess_style("", "2026-11-01", "2026-12-02") == "long"
    assert guess_style("", "2026-12-02", "2026-12-02") == "day"
    assert guess_style("") == ""


def test_rooms_match_user_categories():
    assert room_for("kr_stock", "swing") == "kr_stock.swing"
    assert room_for("us_stock", "") == "us_stock.day"
    assert room_for("crypto_futures", "swing") == "crypto_futures"
    assert len(ROOMS) == 11  # 전체 + 국내3 + 미국3 + 코인현물/선물 + 해외선물 + 0DTE


def test_room_defaults_and_rules_applied(tmp_path):
    repo = Repository(LocalStorage(tmp_path))
    # 미국주식 스윙 방에서 말한 매매는 그 방 분류를 기본값으로
    t = repo.upsert_trade({"symbol": "NVDA", "entry_price": 100, "exit_price": 110, "quantity": 1}, "us_stock.swing")
    assert (t["asset_class"], t["style"]) == ("us_stock", "swing")
    # 전체 방: 규칙으로 분류, 코인 숏은 선물
    t = repo.upsert_trade({"symbol": "SOL", "side": "short", "holding": "2시간"}, "all")
    assert (t["asset_class"], t["style"]) == ("crypto_futures", "day")
    # 방과 다른 분류를 코치가 명시하면 그대로 (스타일은 방 기본값을 쓰지 않음)
    t = repo.upsert_trade({"symbol": "005930", "asset_class": "kr_stock", "holding": "3주"}, "us_stock.day")
    assert (t["asset_class"], t["style"]) == ("kr_stock", "swing")
    # 주식 방에서 코인 이야기를 해도 코인으로, 미국 방의 한글 이름은 미국주식으로
    t = repo.upsert_trade({"symbol": "BTC", "name": "비트코인"}, "kr_stock.day")
    assert t["asset_class"] == "crypto_spot"
    t = repo.upsert_trade({"name": "테슬라"}, "us_stock.day")
    assert (t["asset_class"], t["style"]) == ("us_stock", "day")
    # 잘못된 값은 버리고 다시 분류
    t = repo.upsert_trade({"symbol": "AAPL", "asset_class": "bond", "style": "x"}, "all")
    assert t["asset_class"] == "us_stock"
    assert repo.stats(room="us_stock.swing")["trades"] == 1
    assert repo.room_counts()["all"] == 6


def test_legacy_ledger_is_migrated(tmp_path):
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger/trades.csv").write_text(
        "﻿id,trade_date,market,symbol,name,side,pnl\nabc,2026-12-01,KR,005930,삼성전자,long,100\n", encoding="utf-8")
    repo = Repository(LocalStorage(tmp_path))
    assert repo.trades()[0]["asset_class"] == "kr_stock"
    assert "asset_class" in (tmp_path / "ledger/trades.csv").read_text(encoding="utf-8").splitlines()[0]
