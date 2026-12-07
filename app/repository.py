"""드라이브 안의 데이터 구조를 한곳에서 관리한다.

TradingReview/
├─ README.md                         폴더 구조·분류 설명 (자동 생성)
├─ ledger/trades.csv                 전체 매매 원장 (1행 = 1매매, 고정 컬럼, 자산군·스타일 분류 포함)
├─ chats/YYYY/MM/YYYY-MM-DD.json     그날의 대화 원본 (메시지마다 채팅방 태그) + 교훈 메모
└─ journal/YYYY/MM/YYYY-MM-DD.md     그날의 복기 일지 (분류별 섹션, 자동 생성)
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config
from .classify import (ASSET_CLASSES, ROOMS, STYLES, guess_asset_class, guess_style,
                       room_defaults, room_for)

SCHEMA_VERSION = 2
LEDGER_PATH = "ledger/trades.csv"

TRADE_FIELDS = [
    "id", "trade_date", "entry_date", "asset_class", "style", "market", "symbol", "name", "side",
    "entry_price", "exit_price", "quantity", "fees", "pnl", "pnl_pct",
    "holding", "setup", "entry_reason", "exit_reason", "emotion",
    "mistakes", "followed_plan", "grade", "lesson", "chart_path", "source", "source_ref", "created_at", "updated_at",
]
# 체결 내역으로 자동 수집된 매매에서 '복기했다'고 볼 필드
REVIEW_FIELDS = ("setup", "entry_reason", "exit_reason", "emotion", "grade", "lesson")
NUMERIC_FIELDS = {"entry_price", "exit_price", "quantity", "fees", "pnl", "pnl_pct"}

ROOT_README = """# TradingReview 데이터 폴더

이 폴더는 매매 복기 앱이 자동으로 관리합니다. 파일 이름·위치를 직접 바꾸지 마세요.

| 경로 | 내용 |
| --- | --- |
| `ledger/trades.csv` | 전체 매매 원장. 1행이 1매매. 구글 시트로 열어 `asset_class`·`style` 열로 필터하세요. |
| `charts/YYYY/MM/*.png` | 자동 생성된 타점 캔들차트 및 채팅 `Ctrl+V` 첨부 차트 이미지 |
| `chats/YYYY/MM/YYYY-MM-DD.json` | 그날 나눈 복기 대화 원본(메시지마다 `room` 태그)과 교훈 메모 |
| `journal/YYYY/MM/YYYY-MM-DD.md` | 그날 매매·교훈·차트 이미지를 분류별로 정리한 복기 일지 (자동 생성) |
| `executions/<출처>.csv` | 증권사·거래소에서 가져온 체결 원본 (중복 없이 누적). 원장의 `source`가 `chat`이 아닌 매매는 여기서 계산됨 |
| `reports/summary.md` | GitHub Actions가 자동 갱신하는 전체·월별 통계 리포트 |

자산군(asset_class): {asset_classes}
스타일(style): {styles}
채팅방(room): {rooms}

원장 컬럼: {fields}
"""


def now_local() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE))


def today_str() -> str:
    return now_local().strftime("%Y-%m-%d")


def _day_path(kind: str, date: str, ext: str) -> str:
    y, m, _ = date.split("-")
    return f"{kind}/{y}/{m}/{date}.{ext}"


def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _fmt_num(v) -> str:
    if v is None:
        return ""
    v = round(float(v), 4)
    return str(int(v)) if v.is_integer() else str(v)


def trade_room(t: dict) -> str:
    return room_for(t.get("asset_class", ""), t.get("style", ""))


def in_room(t: dict, room: str | None) -> bool:
    return not room or room == "all" or trade_room(t) == room


def _classify(t: dict, room: str | None = None) -> None:
    """빈 분류값을 방 기본값 → 규칙 순서로 채운다. 잘못된 값은 버린다."""
    if t.get("asset_class") not in ASSET_CLASSES:
        t["asset_class"] = ""
    if t.get("style") not in STYLES:
        t["style"] = ""
    room_ac, room_st = room_defaults(room or "all")
    if not t["asset_class"]:
        fields = (t["symbol"], t["name"], t["market"], t["holding"])
        # 종목코드·티커 등 확실한 단서 > 지금 방 > 약한 추정(한글 이름 등)
        t["asset_class"] = (guess_asset_class(*fields, strict=True) or room_ac
                            or guess_asset_class(*fields))
        if t["asset_class"] == "crypto_spot" and t.get("side") == "short":
            t["asset_class"] = "crypto_futures"  # 현물은 숏 불가
    if not t["style"]:
        same_class = not room_ac or room_ac == t["asset_class"]
        t["style"] = (room_st if same_class else "") or guess_style(t["holding"], t["entry_date"], t["trade_date"])
        if not t["style"] and t["asset_class"] == "options_0dte":
            t["style"] = "day"


def _note_text(n) -> str:
    return n["text"] if isinstance(n, dict) else n


def _note_room(n) -> str:
    return n.get("room", "all") if isinstance(n, dict) else "all"


class Repository:
    def __init__(self, storage):
        self.storage = storage
        self._trades: list[dict] | None = None
        readme = ROOT_README.format(
            asset_classes=", ".join(f"`{k}`={v}" for k, v in ASSET_CLASSES.items()),
            styles=", ".join(f"`{k}`={v}" for k, v in STYLES.items()),
            rooms=", ".join(f"`{k}`={v}" for k, v in ROOMS.items()),
            fields=", ".join(TRADE_FIELDS),
        )
        if self.storage.read_text("README.md") != readme:
            self.storage.write_text("README.md", readme)

    # ---------- 매매 원장 ----------
    def trades(self) -> list[dict]:
        if self._trades is None:
            text = self.storage.read_text(LEDGER_PATH)
            rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿")))) if text else []
            self._trades = [{f: r.get(f) or "" for f in TRADE_FIELDS} for r in rows]
            migrated = False
            for t in self._trades:
                if not t["asset_class"]:  # 이전 버전 원장(분류 없음) 자동 분류
                    _classify(t)
                    migrated = migrated or bool(t["asset_class"])
            if migrated:
                self._save_ledger()
        return self._trades

    def _save_ledger(self) -> None:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=TRADE_FIELDS, lineterminator="\n")
        w.writeheader()
        for t in sorted(self.trades(), key=lambda t: (t["trade_date"], t["created_at"])):
            w.writerow(t)
        # 구글 시트·엑셀에서 한글이 깨지지 않도록 BOM 포함
        self.storage.write_text(LEDGER_PATH, "﻿" + buf.getvalue())

    @staticmethod
    def _normalize(data: dict, base: dict) -> dict:
        t = dict(base)
        for k in TRADE_FIELDS:
            if k in ("id", "created_at", "updated_at"):
                continue
            v = data.get(k)
            if v is None or v == "":
                continue
            if isinstance(v, list):
                v = ";".join(str(x).strip() for x in v if str(x).strip())
            if isinstance(v, bool):
                v = "Y" if v else "N"
            if k in NUMERIC_FIELDS:
                v = _fmt_num(_num(v))
            t[k] = str(v).strip()
        if t.get("side"):
            t["side"] = "short" if t["side"].lower() in ("short", "숏", "공매도", "sell", "put") else "long"
        # 손익이 비어 있으면 가격·수량으로 계산
        entry, exit_, qty, fees = (_num(t.get(k)) for k in ("entry_price", "exit_price", "quantity", "fees"))
        if entry and exit_:
            direction = -1 if t.get("side") == "short" else 1
            if not t.get("pnl") and qty:
                t["pnl"] = _fmt_num((exit_ - entry) * qty * direction - (fees or 0))
            if not t.get("pnl_pct"):
                t["pnl_pct"] = _fmt_num(round((exit_ - entry) / entry * 100 * direction, 2))
        return t

    def _upsert(self, data: dict, room: str | None, keep_id: bool) -> tuple[dict, bool]:
        """저장 없이 메모리에서만 반영. (매매, 새로 만들었는지)"""
        ts = now_local().isoformat(timespec="seconds")
        trades = self.trades()
        existing = next((t for t in trades if data.get("id") and t["id"] == data["id"]), None)
        if existing:
            before = dict(existing)
            existing.update(self._normalize(data, existing))
            _classify(existing, room)
            if existing != before:
                existing["updated_at"] = ts
            return existing, False
        base = {f: "" for f in TRADE_FIELDS}
        new_id = data["id"] if keep_id and data.get("id") else uuid.uuid4().hex[:8]
        base.update(id=new_id, trade_date=today_str(), created_at=ts, source="chat")
        result = self._normalize(data, base)
        _classify(result, room)
        result["updated_at"] = ts
        trades.append(result)
        return result, True

    def upsert_trade(self, data: dict, room: str | None = None) -> dict:
        result, _ = self._upsert(data, room, keep_id=False)
        self._save_ledger()
        self._render_journal(result["trade_date"])
        return result

    def upsert_imported(self, rows: list[dict]) -> tuple[int, int]:
        """체결 내역에서 계산된 매매를 id 그대로 반영. 사용자가 적은 복기 필드는 덮어쓰지 않는다.
        반환: (새로 추가된 수, 갱신된 수)"""
        added = updated = 0
        dates = set()
        for data in rows:
            data = {k: v for k, v in data.items() if v is not None and k not in REVIEW_FIELDS}
            before = next((dict(t) for t in self.trades() if t["id"] == data.get("id")), None)
            t, created = self._upsert(data, None, keep_id=True)
            if created:
                added += 1
            elif before != t:
                updated += 1
            else:
                continue
            dates.add(t["trade_date"])
        if dates:
            self._save_ledger()
            for d in dates:
                self._render_journal(d)
        return added, updated

    def unreviewed(self, limit: int = 20) -> list[dict]:
        """자동 수집됐지만 아직 복기(근거·감정·등급 등)가 없는 매매, 최근순."""
        rows = [t for t in self.trades()
                if t["source"] and t["source"] != "chat" and not any(t[f] for f in REVIEW_FIELDS)]
        return sorted(rows, key=lambda t: t["trade_date"], reverse=True)[:limit]

    def delete_trade(self, trade_id: str) -> bool:
        trades = self.trades()
        target = next((t for t in trades if t["id"] == trade_id), None)
        if not target:
            return False
        trades.remove(target)
        self._save_ledger()
        self._render_journal(target["trade_date"])
        return True

    # ---------- 대화 ----------
    def chat(self, date: str) -> dict:
        text = self.storage.read_text(_day_path("chats", date, "json"))
        if text:
            chat = json.loads(text)
            for m in chat["messages"]:
                m.setdefault("room", "all")
            chat["notes"] = [n if isinstance(n, dict) else {"room": "all", "text": n} for n in chat["notes"]]
            return chat
        return {"schema": SCHEMA_VERSION, "date": date, "messages": [], "notes": []}

    def save_chat(self, chat: dict) -> None:
        chat["schema"] = SCHEMA_VERSION
        self.storage.write_text(
            _day_path("chats", chat["date"], "json"), json.dumps(chat, ensure_ascii=False, indent=2)
        )
        self._render_journal(chat["date"], chat)

    def room_counts(self, month: str | None = None) -> dict[str, int]:
        counts = Counter(trade_room(t) for t in self.trades() if not month or t["trade_date"].startswith(month))
        counts["all"] = sum(counts.values())
        return dict(counts)

    # ---------- 일지 ----------
    def _render_journal(self, date: str, chat: dict | None = None) -> None:
        chat = chat or self.chat(date)
        day_trades = [t for t in self.trades() if t["trade_date"] == date]
        if not day_trades and not chat["notes"]:
            return
        total = sum(_num(t["pnl"]) or 0 for t in day_trades)
        lines = [f"# {date} 매매 복기", "", f"- 매매 수: {len(day_trades)}", f"- 실현 손익 합계(통화 혼합): {_fmt_num(total)}", ""]
        order = list(ROOMS)
        groups: dict[str, list[dict]] = defaultdict(list)
        for t in day_trades:
            groups[trade_room(t)].append(t)
        notes_by_room: dict[str, list[str]] = defaultdict(list)
        for n in chat["notes"]:
            notes_by_room[_note_room(n)].append(_note_text(n))
        for room in sorted(set(groups) | set(notes_by_room), key=order.index):
            rows = groups.get(room, [])
            lines += [f"## {ROOMS[room]}", ""]
            if rows:
                lines.append(f"- 손익 합계: {_fmt_num(sum(_num(t['pnl']) or 0 for t in rows))}")
                lines += ["", "| 종목 | 방향 | 진입 | 청산 | 수량 | 손익 | 수익률% | 셋업 | 실수 | 원칙준수 | 등급 |",
                          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
                for t in rows:
                    lines.append("| " + " | ".join([
                        t["name"] or t["symbol"], t["side"], t["entry_price"], t["exit_price"], t["quantity"],
                        t["pnl"], t["pnl_pct"], t["setup"], t["mistakes"], t["followed_plan"], t["grade"],
                    ]) + " |")
                lines.append("")
                for t in rows:
                    detail = [f"### {t['name'] or t['symbol']} ({t['id']})"]
                    for label, key in (("진입 근거", "entry_reason"), ("청산 이유", "exit_reason"),
                                       ("감정", "emotion"), ("교훈", "lesson")):
                        if t[key]:
                            detail.append(f"- {label}: {t[key]}")
                    charts = [c.strip() for c in t.get("chart_path", "").split(";") if c.strip()]
                    for cpath in charts:
                        rel = cpath if cpath.startswith(("http://", "https://", "../")) else f"../../../{cpath}"
                        detail.append(f"\n![{t['name'] or t['symbol']} 차트]({rel})")
                    if len(detail) > 1:
                        lines += detail + [""]
            if notes_by_room.get(room):
                lines += ["**교훈**", ""] + [f"- {n}" for n in notes_by_room[room]] + [""]
        self.storage.write_text(_day_path("journal", date, "md"), "\n".join(lines))

    # ---------- 통계 ----------
    def stats(self, month: str | None = None, room: str | None = None) -> dict:
        rows = [t for t in self.trades()
                if (not month or t["trade_date"].startswith(month)) and in_room(t, room)]
        pnls = [p for p in (_num(t["pnl"]) for t in rows) if p is not None]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        rates = [p for p in (_num(t["pnl_pct"]) for t in rows) if p is not None]
        mistakes = Counter(m.strip() for t in rows for m in t["mistakes"].split(";") if m.strip())
        by_setup: dict[str, list[float]] = defaultdict(list)
        by_cat: dict[str, list[float]] = defaultdict(list)
        for t in rows:
            p = _num(t["pnl"])
            by_cat[ROOMS.get(trade_room(t), "미분류")].append(p or 0)
            if p is not None:
                by_setup[t["setup"] or "미분류"].append(p)
        plan = [t["followed_plan"] for t in rows if t["followed_plan"] in ("Y", "N")]
        return {
            "period": month or "전체",
            "room": room or "all",
            "trades": len(rows),
            "win_rate": round(len(wins) / len(pnls) * 100, 1) if pnls else None,
            "total_pnl": round(sum(pnls), 2),
            "avg_return_pct": round(sum(rates) / len(rates), 2) if rates else None,
            "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
            "profit_factor": round(sum(wins) / -sum(losses), 2) if losses else None,
            "plan_adherence": round(plan.count("Y") / len(plan) * 100, 1) if plan else None,
            "top_mistakes": mistakes.most_common(5),
            "by_category": [{"category": k, "count": len(v), "pnl": round(sum(v), 2)} for k, v in by_cat.items()],
            "by_setup": sorted(
                ({"setup": k, "count": len(v), "pnl": round(sum(v), 2)} for k, v in by_setup.items()),
                key=lambda x: x["pnl"],
            ),
        }

