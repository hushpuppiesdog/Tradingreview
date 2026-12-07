"""자동 타점 캔들차트 생성(app/charts.py) 및 구글 드라이브 미러링(app/drive_sync.py) 테스트."""
from pathlib import Path

from app.charts import Candle, generate_chart_for_trade, render_chart_svg, resolve_market_symbols
from app.drive_sync import collect_sync_files, main as drive_sync_main
from app.repository import Repository
from app.storage import LocalStorage


def _sample_candles() -> list[Candle]:
    return [
        Candle("2026-12-03 09:00", 70000, 71200, 69500, 71000, 120000),
        Candle("2026-12-04 09:00", 71000, 72500, 70800, 72000, 180000),
        Candle("2026-12-05 09:00", 72000, 73800, 71900, 73500, 210000),
        Candle("2026-12-06 09:00", 73500, 75000, 73000, 74500, 250000),
        Candle("2026-12-07 09:00", 74500, 75200, 73800, 74100, 160000),
    ]


def test_resolve_market_symbols():
    assert resolve_market_symbols({"asset_class": "kr_stock", "symbol": "005930"}) == [
        ("yahoo", "005930.KS"), ("yahoo", "005930.KQ")
    ]
    assert resolve_market_symbols({"asset_class": "us_stock", "symbol": "NVDA"}) == [("yahoo", "NVDA")]
    assert resolve_market_symbols({"asset_class": "overseas_futures", "symbol": "NQZ5"}) == [("yahoo", "NQ=F")]
    assert resolve_market_symbols({"asset_class": "options_0dte", "symbol": "SPXW 5900C"}) == [
        ("yahoo", "^GSPC"), ("yahoo", "SPY")
    ]
    c_fut = resolve_market_symbols({"asset_class": "crypto_futures", "symbol": "BTC"})
    assert c_fut[0] == ("binance_futures", "BTCUSDT")


def test_generate_chart_and_embed_in_journal(tmp_path: Path):
    repo = Repository(LocalStorage(tmp_path))
    trade = repo.upsert_trade({
        "trade_date": "2026-12-07",
        "asset_class": "kr_stock",
        "style": "day",
        "symbol": "005930",
        "name": "삼성전자",
        "side": "long",
        "entry_price": 72000,
        "exit_price": 74500,
        "quantity": 100,
        "followed_plan": True,
        "grade": "A",
    })
    svg = render_chart_svg(_sample_candles(), trade)
    assert svg.startswith("<svg") and "ENTRY 72,000.00" in svg and "EXIT 74,500.00" in svg

    chart_path = generate_chart_for_trade(repo, trade, candles=_sample_candles())
    assert chart_path is not None
    assert chart_path.startswith("charts/2026/12/")
    assert (tmp_path / chart_path).exists()

    # 원장 chart_path 및 일지 이미지 임베드 확인
    reloaded = Repository(LocalStorage(tmp_path)).trades()[0]
    assert chart_path in reloaded["chart_path"]
    journal_md = (tmp_path / "journal/2026/12/2026-12-07.md").read_text(encoding="utf-8")
    assert f"../../../{chart_path}" in journal_md


def test_local_storage_bytes_and_drive_sync_collect(tmp_path: Path, monkeypatch):
    storage = LocalStorage(tmp_path)
    storage.write_bytes("charts/2026/12/demo.png", b"\x89PNG\r\n\x1a\nfake")
    assert storage.read_bytes("charts/2026/12/demo.png") == b"\x89PNG\r\n\x1a\nfake"

    repo = Repository(storage)
    repo.upsert_trade({"trade_date": "2026-12-07", "symbol": "NVDA", "side": "long", "pnl": 50})
    rels = [r for r, _ in collect_sync_files(tmp_path)]
    assert "ledger/trades.csv" in rels
    assert "charts/2026/12/demo.png" in rels
    assert "journal/2026/12/2026-12-07.md" in rels

    # 인증 미설정 시 오류 없이 정상 스킵(exit 0)
    monkeypatch.delenv("GOOGLE_TOKEN_JSON", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    assert drive_sync_main(["--data-dir", str(tmp_path)]) == 0
