"""증권사·거래소에서 내려받은 체결 내역 CSV 가져오기.

API가 없거나 아직 연동 전인 곳은 '체결 내역 다운로드 → 앱에 올리기'로 처리한다.
헤더 이름은 아래 별칭 중 하나면 자동으로 인식한다. 맞지 않으면 별칭을 추가하면 된다.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime

from .base import Execution

ALIASES = {
    "time": ["time", "datetime", "date", "체결시간", "체결일시", "주문일시", "거래일시", "일시", "체결일자", "거래일자", "Date(UTC)", "Time"],
    "symbol": ["symbol", "ticker", "code", "종목코드", "코드", "심볼", "마켓", "Pair", "Symbol", "Contract"],
    "name": ["name", "종목명", "종목", "코인명", "Name"],
    "side": ["side", "type", "매매구분", "구분", "매수매도", "거래종류", "주문구분", "Side", "Type"],
    "price": ["price", "체결가", "체결단가", "체결가격", "거래단가", "단가", "Price", "Avg Price"],
    "quantity": ["quantity", "qty", "amount", "체결수량", "수량", "거래수량", "Executed", "Quantity", "Filled"],
    "fee": ["fee", "commission", "수수료", "Fee", "Commission"],
    "currency": ["currency", "통화", "Currency"],
    "exec_id": ["exec_id", "id", "trade_id", "체결번호", "주문번호", "Trade ID", "Order ID"],
    "asset_class": ["asset_class"],
    "multiplier": ["multiplier", "승수", "Multiplier"],
}
BUY = re.compile(r"^(buy|b|bid|long|매수|현금매수|신용매수|.*매수)$", re.I)
SELL = re.compile(r"^(sell|s|ask|short|매도|현금매도|신용매도|.*매도)$", re.I)


def _num(v: str) -> float:
    v = re.sub(r"[^\d.\-eE]", "", str(v or ""))  # 쉼표·통화기호·단위 제거
    return float(v) if v not in ("", "-", ".") else 0.0


def _time(v: str) -> str:
    v = str(v).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y.%m.%d %H:%M:%S",
                "%Y%m%d %H%M%S", "%Y%m%d%H%M%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(v, fmt).isoformat(timespec="seconds")
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).isoformat(timespec="seconds")
    except ValueError as e:
        raise ValueError(f"날짜 형식을 알 수 없습니다: {v}") from e


def _resolve(headers: list[str]) -> dict[str, str]:
    norm = {h.strip().lower(): h for h in headers}
    found = {}
    for key, names in ALIASES.items():
        for n in names:
            if n.lower() in norm:
                found[key] = norm[n.lower()]
                break
    missing = [k for k in ("time", "symbol", "side", "price", "quantity") if k not in found]
    if missing:
        raise ValueError(f"CSV에서 필수 열을 찾지 못했습니다: {', '.join(missing)} (헤더: {', '.join(headers)})")
    return found


def parse_csv(text: str, source: str, market: str = "", asset_class: str = "") -> list[Execution]:
    """CSV 텍스트 → 체결 목록. source 는 'csv:키움' 처럼 출처를 구분하는 이름."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    cols = _resolve(reader.fieldnames or [])
    out = []
    for i, row in enumerate(reader):
        get = lambda k: (row.get(cols[k]) or "").strip() if k in cols else ""  # noqa: E731
        side_raw = get("side")
        side = "buy" if BUY.match(side_raw) else "sell" if SELL.match(side_raw) else ""
        if not side or not get("symbol"):
            continue  # 입출금·배당 등 매매가 아닌 행은 건너뜀
        exec_id = get("exec_id") or hashlib.sha1(
            "|".join(str(v) for v in row.values()).encode() + str(i).encode()).hexdigest()[:12]
        out.append(Execution(
            source=source, exec_id=exec_id, time=_time(get("time")), symbol=get("symbol"), side=side,
            price=_num(get("price")), quantity=abs(_num(get("quantity"))), fee=abs(_num(get("fee"))),
            name=get("name"), currency=get("currency"), market=market,
            asset_class=get("asset_class") or asset_class, multiplier=_num(get("multiplier")) or 1.0,
        ))
    return out
