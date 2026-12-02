import pytest

from app.importers import Execution, match_round_trips, parse_csv
from app.repository import Repository
from app.storage import LocalStorage
from app.sync import SyncService


def ex(i, time, side, price, qty, symbol="005930", source="csv-test", **kw):
    return Execution(source=source, exec_id=str(i), time=time, symbol=symbol, side=side, price=price, quantity=qty, **kw)


def test_long_round_trip_with_scaling():
    trades = match_round_trips([
        ex(1, "2026-12-01T09:00:00", "buy", 100, 10),
        ex(2, "2026-12-01T09:10:00", "buy", 110, 10),   # 물타기(추가) → 평단 105
        ex(3, "2026-12-01T10:00:00", "sell", 120, 5),   # 일부 청산
        ex(4, "2026-12-02T10:00:00", "sell", 130, 15),  # 전부 청산
    ])
    assert len(trades) == 1
    t = trades[0]
    assert (t["side"], t["entry_price"], t["quantity"]) == ("long", 105, 20)
    assert t["exit_price"] == 127.5 and t["pnl"] == 450
    assert (t["entry_date"], t["trade_date"]) == ("2026-12-01", "2026-12-02")


def test_short_flip_and_open_position():
    trades = match_round_trips([
        ex(1, "2026-12-02T09:00:00", "sell", 50, 2, symbol="NQ", multiplier=20),  # 숏 진입
        ex(2, "2026-12-02T09:05:00", "buy", 40, 3, symbol="NQ", multiplier=20),   # 숏 청산 + 롱 1 진입
        ex(3, "2026-12-02T09:10:00", "sell", 45, 1, symbol="NQ", multiplier=20),  # 롱 청산
        ex(4, "2026-12-02T09:20:00", "buy", 46, 1, symbol="NQ", multiplier=20),   # 보유 중 (매매 아님)
    ])
    assert [t["side"] for t in trades] == ["short", "long"]
    assert trades[0]["pnl"] == (50 - 40) * 2 * 20
    assert trades[1]["pnl"] == (45 - 40) * 1 * 20
    assert len({t["id"] for t in trades}) == 2


def test_fees_reduce_pnl():
    t = match_round_trips([ex(1, "2026-12-02T09:00:00", "buy", 100, 1, fee=1),
                           ex(2, "2026-12-02T09:01:00", "sell", 110, 1, fee=1)])[0]
    assert t["pnl"] == 8 and t["fees"] == 2


def test_parse_korean_broker_csv():
    text = ("체결일시,종목코드,종목명,매매구분,체결단가,체결수량,수수료,체결번호\n"
            "2026-12-02 09:01:00,005930,삼성전자,현금매수,\"70,000\",10,15,A1\n"
            "2026-12-02 14:30:00,005930,삼성전자,현금매도,\"72,000\",10,15,A2\n"
            "2026-12-02 15:00:00,,예수금,입금,0,0,0,A3\n")
    execs = parse_csv(text, source="csv-키움", market="키움")
    assert [e.side for e in execs] == ["buy", "sell"]
    assert execs[0].price == 70000 and execs[0].market == "키움"


def test_parse_binance_style_csv():
    text = "Date(UTC),Pair,Side,Price,Executed,Fee\n2026-12-02 01:00:00,BTCUSDT,BUY,97000,0.01,0.1\n"
    e = parse_csv(text, source="csv-바이낸스")[0]
    assert (e.symbol, e.side, e.quantity) == ("BTCUSDT", "buy", 0.01)


def test_missing_columns_error():
    with pytest.raises(ValueError, match="필수 열"):
        parse_csv("a,b\n1,2\n", source="x")


def test_sync_is_idempotent_and_keeps_review(tmp_path):
    repo = Repository(LocalStorage(tmp_path))
    svc = SyncService(repo)
    execs = [ex(1, "2026-12-02T09:00:00", "buy", 400, 10, symbol="TSLA"),
             ex(2, "2026-12-02T15:00:00", "sell", 420, 10, symbol="TSLA")]
    r = svc.ingest(execs)
    assert (r["new_executions"], r["added"]) == (2, 1)
    t = repo.trades()[0]
    assert (t["asset_class"], t["style"], t["pnl"], t["source"]) == ("us_stock", "day", "200", "csv-test")
    assert repo.unreviewed()[0]["id"] == t["id"]

    repo.upsert_trade({"id": t["id"], "setup": "갭상승 돌파", "emotion": "차분"})  # 채팅으로 복기
    assert repo.unreviewed() == []
    assert svc.ingest(execs) == {"new_executions": 0, "added": 0, "updated": 0, "open_positions": 0}
    reloaded = Repository(LocalStorage(tmp_path)).trades()
    assert len(reloaded) == 1 and reloaded[0]["setup"] == "갭상승 돌파"
    assert (tmp_path / "executions/csv-test.csv").exists()


def test_connectors_report_not_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("UPBIT_ACCESS_KEY", "x")
    monkeypatch.setenv("UPBIT_SECRET_KEY", "y")
    svc = SyncService(Repository(LocalStorage(tmp_path)))
    rep = svc.sync_all()
    assert rep[0]["id"] == "upbit" and "준비 중" in rep[0]["error"]
    assert next(c for c in svc.connectors() if c["id"] == "upbit")["status"] == "준비 중"
