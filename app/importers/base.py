"""체결 내역(fill) → 매매(trade) 변환의 공통 뼈대.

증권사·거래소는 '매매'가 아니라 '체결'을 준다. 같은 종목의 체결을 시간순으로 모아
포지션이 0 → (진입·추가·일부청산) → 0 이 되는 한 번의 왕복을 매매 1건으로 만든다.
- 진입가 = 진입 방향 체결의 가중평균, 청산가 = 청산 방향 체결의 가중평균
- 롱/숏 모두 지원 (매도로 시작하면 숏). 0을 넘어 반대로 뒤집히면 체결을 쪼갠다.
- 아직 0으로 돌아오지 않은 포지션은 매매로 만들지 않는다(보유 중).
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field, fields
from typing import Protocol

EPS = 1e-9


@dataclass
class Execution:
    source: str            # 가져온 곳 (csv:키움, upbit, binance-futures …)
    exec_id: str           # 출처 안에서 유일한 체결 ID (중복 방지 키)
    time: str              # ISO 8601
    symbol: str
    side: str              # buy | sell
    price: float
    quantity: float
    fee: float = 0.0
    name: str = ""
    currency: str = ""
    market: str = ""       # 증권사·거래소 이름
    asset_class: str = ""  # 출처가 알면 채움 (예: 바이낸스 선물 → crypto_futures)
    multiplier: float = 1.0  # 선물·옵션 계약 승수 (NQ=20, ES=50, 옵션=100)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.exec_id}"

    def to_row(self) -> dict:
        return asdict(self)

    @classmethod
    def from_row(cls, row: dict) -> "Execution":
        kw = {}
        for f in fields(cls):
            v = row.get(f.name, "")
            if f.type in ("float",):
                v = float(v) if v not in ("", None) else (1.0 if f.name == "multiplier" else 0.0)
            kw[f.name] = v if v is not None else ""
        return cls(**kw)


EXECUTION_FIELDS = [f.name for f in fields(Execution)]


@dataclass
class _Episode:
    direction: int                      # +1 롱, -1 숏
    opens: list[Execution] = field(default_factory=list)
    open_qty: list[float] = field(default_factory=list)
    closes: list[Execution] = field(default_factory=list)
    close_qty: list[float] = field(default_factory=list)


def _vwap(execs: list[Execution], qtys: list[float]) -> float:
    total = sum(qtys)
    return sum(e.price * q for e, q in zip(execs, qtys)) / total if total else 0.0


def _episode_to_trade(ep: _Episode) -> dict:
    first, last = ep.opens[0], ep.closes[-1]
    qty = sum(ep.close_qty)
    entry, exit_ = _vwap(ep.opens, ep.open_qty), _vwap(ep.closes, ep.close_qty)
    mult = first.multiplier or 1.0
    # 수수료는 체결 수량 비율만큼 배분
    fees = sum(e.fee * q / e.quantity for e, q in zip(ep.opens + ep.closes, ep.open_qty + ep.close_qty) if e.quantity)
    pnl = (exit_ - entry) * qty * mult * ep.direction - fees
    trade_id = "x" + hashlib.sha1(f"{first.source}|{first.symbol}|{first.exec_id}".encode()).hexdigest()[:7]
    return {
        "id": trade_id,
        "source": first.source,
        "source_ref": ";".join(dict.fromkeys(e.exec_id for e in ep.opens + ep.closes)),
        "trade_date": last.time[:10],
        "entry_date": first.time[:10],
        "asset_class": first.asset_class or None,
        "market": first.market or None,
        "symbol": first.symbol,
        "name": first.name or None,
        "side": "long" if ep.direction > 0 else "short",
        "entry_price": round(entry, 8),
        "exit_price": round(exit_, 8),
        "quantity": round(qty, 8),
        "fees": round(fees, 8),
        "pnl": round(pnl, 8),
        "pnl_pct": round((exit_ - entry) / entry * 100 * ep.direction, 2) if entry else None,
        "holding": None,
    }


def match_round_trips(executions: list[Execution]) -> list[dict]:
    """체결 목록 → 청산 완료된 매매 목록. 출처·종목별로 따로 맞춘다."""
    by_key: dict[tuple[str, str], list[Execution]] = {}
    for e in sorted(executions, key=lambda e: (e.time, e.exec_id)):
        by_key.setdefault((e.source, e.symbol), []).append(e)

    trades: list[dict] = []
    for execs in by_key.values():
        pos = 0.0
        ep: _Episode | None = None
        for e in execs:
            sign = 1 if e.side == "buy" else -1
            remaining = e.quantity
            while remaining > EPS:
                if ep is None or abs(pos) < EPS:
                    ep = _Episode(direction=sign)
                if sign == ep.direction:          # 진입·추가
                    ep.opens.append(e)
                    ep.open_qty.append(remaining)
                    pos += sign * remaining
                    remaining = 0
                else:                              # 청산 (일부/전부, 넘치면 반대 포지션으로)
                    q = min(remaining, abs(pos))
                    ep.closes.append(e)
                    ep.close_qty.append(q)
                    pos += sign * q
                    remaining -= q
                    if abs(pos) < EPS:
                        trades.append(_episode_to_trade(ep))
                        pos, ep = 0.0, None
    return trades


class Importer(Protocol):
    """증권사·거래소 연동기. 새 연동은 이 형태로 만들어 registry 에 등록한다."""

    id: str
    label: str

    def configured(self) -> bool:
        """필요한 API 키가 .env 에 있는지."""

    def fetch(self, since: str | None) -> list[Execution]:
        """since(ISO 시각) 이후 체결을 가져온다."""
