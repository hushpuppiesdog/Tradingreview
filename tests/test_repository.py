import json

from app import coach
from app.repository import LEDGER_PATH, Repository
from app.storage import LocalStorage


def make_repo(tmp_path):
    return Repository(LocalStorage(tmp_path))


def test_upsert_computes_pnl_and_writes_layout(tmp_path):
    repo = make_repo(tmp_path)
    t = repo.upsert_trade({"trade_date": "2026-12-02", "name": "삼성전자", "side": "long",
                           "entry_price": 70000, "exit_price": 72500, "quantity": 100,
                           "mistakes": ["추격매수", "뇌동매매"], "followed_plan": False})
    assert t["pnl"] == "250000" and t["pnl_pct"] == "3.57"
    assert t["mistakes"] == "추격매수;뇌동매매" and t["followed_plan"] == "N"
    assert (tmp_path / "README.md").exists()
    assert (tmp_path / LEDGER_PATH).read_text(encoding="utf-8").startswith("﻿id,trade_date")
    assert "삼성전자" in (tmp_path / "journal/2026/12/2026-12-02.md").read_text(encoding="utf-8")


def test_short_update_delete_and_reload(tmp_path):
    repo = make_repo(tmp_path)
    t = repo.upsert_trade({"trade_date": "2026-12-01", "symbol": "TSLA", "side": "short",
                           "entry_price": 400, "exit_price": 380, "quantity": 10})
    assert t["pnl"] == "200" and t["pnl_pct"] == "5"
    repo.upsert_trade({"id": t["id"], "grade": "B", "emotion": "차분"})
    reloaded = make_repo(tmp_path).trades()
    assert len(reloaded) == 1 and reloaded[0]["grade"] == "B" and reloaded[0]["pnl"] == "200"
    assert repo.delete_trade(t["id"]) and repo.trades() == []


def test_stats(tmp_path):
    repo = make_repo(tmp_path)
    for p, m in ((100, ""), (-50, "손절지연"), (200, ""), (-30, "손절지연;물타기")):
        repo.upsert_trade({"trade_date": "2026-12-02", "name": "x", "pnl": p, "mistakes": m,
                           "followed_plan": not m})
    s = repo.stats("2026-12")
    assert s["trades"] == 4 and s["win_rate"] == 50.0 and s["total_pnl"] == 220
    assert s["profit_factor"] == 3.75 and s["plan_adherence"] == 50.0
    assert s["top_mistakes"][0] == ("손절지연", 2)
    assert repo.stats("2026-11")["trades"] == 0


def test_chat_roundtrip_and_journal_notes(tmp_path):
    repo = make_repo(tmp_path)
    chat = repo.chat("2026-12-02")
    chat["messages"].append({"role": "user", "content": "안녕"})
    chat["notes"].append({"room": "kr_stock.day", "text": "손절가는 진입 전에 정한다"})
    repo.save_chat(chat)
    saved = json.loads((tmp_path / "chats/2026/12/2026-12-02.json").read_text(encoding="utf-8"))
    assert saved["messages"][0]["content"] == "안녕"
    assert "손절가는 진입 전에" in (tmp_path / "journal/2026/12/2026-12-02.md").read_text(encoding="utf-8")


def test_output_schema_is_strict():
    def walk(s):
        if isinstance(s, dict):
            if s.get("type") == "object":
                assert s["additionalProperties"] is False
                assert set(s["required"]) == set(s["properties"])
            for v in s.values():
                walk(v)
        elif isinstance(s, list):
            for v in s:
                walk(v)
    walk(coach.OUTPUT_SCHEMA)
