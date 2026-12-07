"""로컬 웹 서버. 실행: python -m app.server"""
from __future__ import annotations

import threading
import webbrowser
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config
from .classify import ROOMS
from .coach import Coach, CoachError
from .repository import Repository, in_room, now_local, today_str, trade_room
from .rule_coach import RuleCoach
from .importers import parse_csv
from .storage import get_storage
from .sync import SyncService

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="매매 복기")
_state: dict = {}
_lock = threading.Lock()


def repo() -> Repository:
    if "repo" not in _state:
        _state["repo"] = Repository(get_storage())
    return _state["repo"]


def coach():
    if "coach" not in _state:
        _state["coach"] = Coach(repo()) if config.COACH_MODE == "claude" else RuleCoach(repo())
    return _state["coach"]


def sync() -> SyncService:
    if "sync" not in _state:
        _state["sync"] = SyncService(repo())
    return _state["sync"]


class CsvIn(BaseModel):
    source: str = Field(min_length=1, max_length=40)  # 증권사·거래소 이름 (예: 키움, 바이낸스)
    text: str = Field(min_length=1, max_length=20_000_000)
    asset_class: str = ""


class ChatIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    message: str = Field(min_length=1, max_length=8000)
    room: str = "all"


def _check_room(room: str) -> str:
    if room not in ROOMS:
        raise HTTPException(status_code=400, detail="알 수 없는 채팅방입니다.")
    return room


def _with_room(t: dict) -> dict:
    room = trade_room(t)
    return {**t, "room": room, "room_label": ROOMS.get(room, "미분류")}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    model = config.CLAUDE_MODEL if config.COACH_MODE == "claude" else "rule-coach (Zero-AI)"
    return {"today": today_str(), "storage": repo().storage.location(), "model": model, "coach_mode": config.COACH_MODE}


@app.get("/api/rooms")
def rooms(month: str | None = None):
    counts = repo().room_counts(month)
    return [{"id": k, "label": v, "count": counts.get(k, 0)} for k, v in ROOMS.items()]


@app.get("/api/chat")
def get_chat(date: str, room: str = "all"):
    _check_room(room)
    chat = repo().chat(date)
    show = lambda r: room == "all" or r == room  # noqa: E731
    day_trades = [_with_room(t) for t in repo().trades() if t["trade_date"] == date and in_room(t, room)]
    all_day = {t["id"]: _with_room(t) for t in repo().trades() if t["trade_date"] == date}
    return {
        "messages": [m for m in chat["messages"] if show(m["room"])],
        "notes": [n for n in chat["notes"] if show(n["room"])],
        "trades": day_trades,
        "trade_index": all_day,
    }


@app.post("/api/chat")
def post_chat(body: ChatIn):
    with _lock:
        r = repo()
        room = _check_room(body.room)
        chat = r.chat(body.date)
        ts = now_local().isoformat(timespec="seconds")
        user_msg = {"role": "user", "content": body.message.strip(), "ts": ts, "room": room}
        history = [m for m in chat["messages"] if room == "all" or m["room"] == room] + [user_msg]
        try:
            result = coach().respond(body.date, room, history)
        except CoachError as e:
            raise HTTPException(status_code=502, detail=str(e))

        saved = []
        for t in result["trades"]:
            data = {k: v for k, v in t.items() if v is not None}
            data.setdefault("trade_date", body.date)
            saved.append(r.upsert_trade(data, room))
        deleted = [tid for tid in result["delete_trade_ids"] if r.delete_trade(tid)]
        # 전체 방에서 한 이야기는 코치가 고른 방(또는 기록된 매매의 방)으로 분류한다
        turn_room = room
        if room == "all":
            turn_room = trade_room(saved[0]) if saved else result["room"]
            turn_room = turn_room if turn_room in ROOMS else "all"
        user_msg["room"] = turn_room
        known = {n["text"] for n in chat["notes"]}
        chat["notes"] += [{"room": turn_room, "text": n} for n in result["notes"] if n and n not in known]
        chat["messages"] += [user_msg, {
            "role": "assistant", "content": result["reply"], "room": turn_room,
            "ts": now_local().isoformat(timespec="seconds"),
            "saved_trade_ids": [t["id"] for t in saved], "deleted_trade_ids": deleted,
        }]
        r.save_chat(chat)
    return {"reply": result["reply"], "room": turn_room, "room_label": ROOMS[turn_room],
            "saved": [_with_room(t) for t in saved], "deleted": deleted, "notes": result["notes"]}


@app.get("/api/trades")
def list_trades(month: str | None = None, room: str = "all"):
    _check_room(room)
    rows = [_with_room(t) for t in repo().trades()
            if (not month or t["trade_date"].startswith(month)) and in_room(t, room)]
    return sorted(rows, key=lambda t: (t["trade_date"], t["created_at"]), reverse=True)


@app.delete("/api/trades/{trade_id}")
def delete_trade(trade_id: str):
    with _lock:
        if not repo().delete_trade(trade_id):
            raise HTTPException(status_code=404, detail="해당 매매가 없습니다.")
    return {"ok": True}


@app.get("/api/stats")
def stats(month: str | None = None, room: str = "all"):
    return repo().stats(month, _check_room(room))


@app.get("/api/import/connectors")
def import_connectors():
    return sync().connectors()


@app.post("/api/import/csv")
def import_csv(body: CsvIn):
    name = body.source.strip()
    try:
        execs = parse_csv(body.text, source=f"csv-{name}", market=name, asset_class=body.asset_class)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not execs:
        raise HTTPException(status_code=400, detail="매수/매도 체결 행을 찾지 못했습니다.")
    with _lock:
        return {"parsed": len(execs), **sync().ingest(execs)}


@app.post("/api/import/sync")
def import_sync():
    with _lock:
        return sync().sync_all()


def main():
    import uvicorn

    sync().start_background()
    print(f"저장소 연결 중... ({config.STORAGE_BACKEND})")
    print(f"저장 위치: {repo().storage.location()}")  # 최초 실행 시 구글 로그인 창이 열림
    url = f"http://{config.HOST}:{config.PORT}"
    print(f"매매 복기 앱: {url}")
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
