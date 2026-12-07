"""Zero-AI 자동 타점 캔들차트 생성기.

가상 PC 없이 무료 공개 시세 API(Yahoo Finance, Binance, Upbit)에서 캔들(OHLCV)을 가져와
진입가·청산가 마커, 이동평균선(MA5/MA20), 거래량이 표시된 차트 이미지를 생성한다.

- matplotlib이 설치된 환경(예: GitHub Actions): 고해상도 PNG (`charts/YYYY/MM/<id>_<sym>_auto.png`)
- matplotlib이 없는 초경량 환경: 의존성 0개 벡터 SVG (`charts/YYYY/MM/<id>_<sym>_auto.svg`)

사용 예:
  python -m app.charts generate --data-dir ./data
"""
from __future__ import annotations

import argparse
import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import httpx

from .repository import Repository, _num
from .storage import LocalStorage

YAHOO_FUTURES_MAP = {
    "NQ": "NQ=F", "MNQ": "NQ=F", "ES": "ES=F", "MES": "ES=F",
    "YM": "YM=F", "MYM": "YM=F", "RTY": "RTY=F", "M2K": "RTY=F",
    "CL": "CL=F", "MCL": "CL=F", "NG": "NG=F", "GC": "GC=F", "MGC": "GC=F",
    "SI": "SI=F", "HG": "HG=F", "ZB": "ZB=F", "ZN": "ZN=F",
    "6E": "6E=F", "6J": "6J=F", "6B": "6B=F", "HSI": "^HSI", "NKD": "NKD=F",
    "나스닥선물": "NQ=F", "S&P선물": "ES=F", "원유선물": "CL=F", "크루드": "CL=F", "골드선물": "GC=F",
}

KR_CRYPTO_MAP = {
    "비트코인": "BTC", "이더리움": "ETH", "솔라나": "SOL", "리플": "XRP", "도지": "DOGE",
}


@dataclass
class Candle:
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def resolve_market_symbols(trade: dict) -> list[tuple[str, str]]:
    """매매 레코드에서 (provider, symbol) 후보 목록을 우선순위순으로 반환."""
    ac = trade.get("asset_class", "")
    raw = (trade.get("symbol") or trade.get("name") or "").strip()
    if not raw:
        return []
    up = raw.upper()

    if ac in ("crypto_spot", "crypto_futures"):
        base = KR_CRYPTO_MAP.get(raw, up)
        base = re.sub(r"(USDT|KRW|USD|PERP|-PERP)$", "", base)
        pair = f"{base}USDT"
        out = [("binance_futures" if ac == "crypto_futures" else "binance_spot", pair)]
        if ac == "crypto_futures":
            out.append(("binance_spot", pair))
        out.append(("upbit", f"KRW-{base}"))
        return out

    if ac == "overseas_futures":
        root = re.sub(r"[FGHJKMNQUVXZ]\d{1,2}$", "", up)
        y_sym = YAHOO_FUTURES_MAP.get(raw) or YAHOO_FUTURES_MAP.get(root) or f"{root}=F"
        return [("yahoo", y_sym)]

    if ac == "options_0dte":
        m = re.match(r"([A-Z]{2,5})", up)
        under = m.group(1) if m else "SPY"
        if under in ("SPX", "SPXW"):
            return [("yahoo", "^GSPC"), ("yahoo", "SPY")]
        return [("yahoo", under)]

    if ac == "kr_stock":
        if re.fullmatch(r"\d{6}", raw):
            return [("yahoo", f"{raw}.KS"), ("yahoo", f"{raw}.KQ")]
        return []

    if ac == "us_stock":
        if re.fullmatch(r"[A-Za-z]{1,5}(\.[A-Za-z])?", raw):
            return [("yahoo", up.replace(".", "-"))]
        return []

    return []


def _choose_interval(trade: dict) -> tuple[str, int, int]:
    """(yahoo_interval, lookback_days, lookahead_days)"""
    style = trade.get("style", "")
    ac = trade.get("asset_class", "")
    if style == "long":
        return "1d", 120, 14
    if style == "swing":
        return "1d", 45, 7
    if ac in ("options_0dte", "overseas_futures", "crypto_futures") or style == "day":
        return "15m", 3, 2
    return "1d", 30, 5


def fetch_yahoo_candles(symbol: str, start_dt: datetime, end_dt: datetime, interval: str = "1d", timeout: float = 10.0) -> list[Candle]:
    p1 = int(start_dt.timestamp())
    p2 = int(end_dt.timestamp())
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; TradingReview/2.0)"}
    r = httpx.get(url, params={"period1": p1, "period2": p2, "interval": interval}, headers=headers, timeout=timeout)
    if r.status_code != 200:
        return []
    body = r.json()
    res = (body.get("chart", {}).get("result") or [None])[0]
    if not res:
        return []
    ts_list = res.get("timestamp") or []
    quote = (res.get("indicators", {}).get("quote") or [{}])[0]
    opens, highs, lows, closes, vols = (
        quote.get("open") or [], quote.get("high") or [], quote.get("low") or [],
        quote.get("close") or [], quote.get("volume") or [],
    )
    out: list[Candle] = []
    for i, ts in enumerate(ts_list):
        if i >= len(closes) or None in (opens[i], highs[i], lows[i], closes[i]):
            continue
        dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        out.append(Candle(
            time=dt_str,
            open=float(opens[i]), high=float(highs[i]), low=float(lows[i]), close=float(closes[i]),
            volume=float(vols[i] or 0.0) if i < len(vols) else 0.0,
        ))
    return out


def fetch_binance_candles(symbol: str, start_dt: datetime, end_dt: datetime, interval: str = "1h", futures: bool = False, timeout: float = 10.0) -> list[Candle]:
    base = "https://fapi.binance.com/fapi/v1/klines" if futures else "https://api.binance.com/api/v3/klines"
    b_int = {"15m": "15m", "1h": "1h", "1d": "1d"}.get(interval, "1h")
    r = httpx.get(base, params={
        "symbol": symbol, "interval": b_int,
        "startTime": int(start_dt.timestamp() * 1000),
        "endTime": int(end_dt.timestamp() * 1000),
        "limit": 120,
    }, timeout=timeout)
    if r.status_code != 200:
        return []
    rows = r.json()
    if not isinstance(rows, list):
        return []
    out: list[Candle] = []
    for row in rows:
        dt_str = datetime.fromtimestamp(int(row[0]) / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        out.append(Candle(
            time=dt_str, open=float(row[1]), high=float(row[2]), low=float(row[3]),
            close=float(row[4]), volume=float(row[5]),
        ))
    return out


def fetch_upbit_candles(market: str, end_dt: datetime, interval: str = "1d", timeout: float = 10.0) -> list[Candle]:
    path = "minutes/15" if interval == "15m" else "days"
    url = f"https://api.upbit.com/v1/candles/{path}"
    r = httpx.get(url, params={"market": market, "to": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "count": 80}, timeout=timeout)
    if r.status_code != 200:
        return []
    rows = r.json()
    if not isinstance(rows, list):
        return []
    out = [
        Candle(
            time=str(row.get("candle_date_time_kst", ""))[:16].replace("T", " "),
            open=float(row["opening_price"]), high=float(row["high_price"]),
            low=float(row["low_price"]), close=float(row["trade_price"]),
            volume=float(row.get("candle_acc_trade_volume", 0.0)),
        )
        for row in reversed(rows)
    ]
    return out


def fetch_candles_for_trade(trade: dict) -> list[Candle]:
    """매매 정보에 맞는 시세 캔들을 무료 공개 API에서 조회한다. 분봉 실패 시 일봉으로 자동 폴백."""
    candidates = resolve_market_symbols(trade)
    if not candidates:
        return []
    interval, back_days, ahead_days = _choose_interval(trade)
    exit_str = trade.get("trade_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entry_str = trade.get("entry_date") or exit_str
    try:
        start_base = datetime.fromisoformat(entry_str).replace(tzinfo=timezone.utc)
        end_base = datetime.fromisoformat(exit_str).replace(tzinfo=timezone.utc) + timedelta(days=1)
    except ValueError:
        return []

    for try_interval, b_days, a_days in ((interval, back_days, ahead_days), ("1d", max(30, back_days), max(5, ahead_days))):
        start_dt = start_base - timedelta(days=b_days)
        end_dt = min(end_base + timedelta(days=a_days), datetime.now(timezone.utc) + timedelta(days=1))
        for provider, sym in candidates:
            try:
                if provider == "yahoo":
                    cs = fetch_yahoo_candles(sym, start_dt, end_dt, try_interval)
                elif provider == "binance_futures":
                    cs = fetch_binance_candles(sym, start_dt, end_dt, try_interval, futures=True)
                elif provider == "binance_spot":
                    cs = fetch_binance_candles(sym, start_dt, end_dt, try_interval, futures=False)
                elif provider == "upbit":
                    cs = fetch_upbit_candles(sym, end_dt, try_interval)
                else:
                    cs = []
                if len(cs) >= 3:
                    return cs[-90:]
            except Exception:
                continue
    return []


def _sma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(values)):
        if i + 1 < period:
            out.append(None)
        else:
            out.append(sum(values[i + 1 - period:i + 1]) / period)
    return out


def render_chart_svg(candles: list[Candle], trade: dict) -> str:
    """의존성 0개로 고선명 다크 트레이딩뷰 스타일 SVG 캔들차트를 생성한다."""
    w, h = 960, 560
    pad_l, pad_r, pad_t, pad_b = 24, 92, 62, 34
    price_h = 365
    vol_top = pad_t + price_h + 14
    vol_h = h - vol_top - pad_b
    plot_w = w - pad_l - pad_r

    entry = _num(trade.get("entry_price"))
    exit_ = _num(trade.get("exit_price"))
    highs = [c.high for c in candles] + [p for p in (entry, exit_) if p]
    lows = [c.low for c in candles] + [p for p in (entry, exit_) if p]
    hi, lo = max(highs), min(lows)
    span = (hi - lo) or (hi * 0.02) or 1.0
    hi += span * 0.08
    lo -= span * 0.08
    span = hi - lo

    max_vol = max((c.volume for c in candles), default=1.0) or 1.0
    n = len(candles)
    step = plot_w / max(n, 1)
    cw = max(2.0, min(14.0, step * 0.66))

    def y_price(p: float) -> float:
        return pad_t + (hi - p) / span * price_h

    def x_at(idx: int) -> float:
        return pad_l + (idx + 0.5) * step

    title_name = trade.get("name") or trade.get("symbol") or "TRADE"
    side = "SHORT" if trade.get("side") == "short" else "LONG"
    pct = trade.get("pnl_pct")
    pct_txt = f"  {'+' if _num(pct) and _num(pct) > 0 else ''}{pct}%" if pct else ""
    meta = " · ".join(x for x in (
        trade.get("trade_date", ""), side,
        f"Plan:{trade['followed_plan']}" if trade.get("followed_plan") else "",
        f"Grade:{trade['grade']}" if trade.get("grade") else "",
        trade.get("setup", ""),
    ) if x)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="12"/>',
        f'<text x="{pad_l}" y="30" fill="#f8fafc" font-size="18" font-weight="700" font-family="sans-serif">{html.escape(title_name + pct_txt)}</text>',
        f'<text x="{pad_l}" y="49" fill="#94a3b8" font-size="12" font-family="sans-serif">{html.escape(meta)}</text>',
        '<text x="860" y="30" fill="#f59e0b" font-size="11" font-family="sans-serif" text-anchor="end">MA5</text>',
        '<text x="905" y="30" fill="#a78bfa" font-size="11" font-family="sans-serif" text-anchor="end">MA20</text>',
    ]

    # 수평 가격 그리드
    for g in range(5):
        p = lo + span * (g / 4)
        y = y_price(p)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" stroke="#1e293b" stroke-width="1"/>')
        parts.append(f'<text x="{w - pad_r + 8}" y="{y + 4:.1f}" fill="#94a3b8" font-size="11" font-family="monospace">{p:,.2f}</text>')

    # 캔들 + 거래량 (국내 관례: 상승 빨강 #ef4444, 하락 파랑 #3b82f6)
    for i, c in enumerate(candles):
        x = x_at(i)
        up = c.close >= c.open
        col = "#ef4444" if up else "#3b82f6"
        yh, yl, yo, yc = y_price(c.high), y_price(c.low), y_price(c.open), y_price(c.close)
        top_y, bot_y = min(yo, yc), max(yo, yc)
        body_h = max(1.5, bot_y - top_y)
        parts.append(f'<line x1="{x:.1f}" y1="{yh:.1f}" x2="{x:.1f}" y2="{yl:.1f}" stroke="{col}" stroke-width="1.3"/>')
        parts.append(f'<rect x="{x - cw / 2:.1f}" y="{top_y:.1f}" width="{cw:.1f}" height="{body_h:.1f}" fill="{col}" rx="1"/>')
        vh = (c.volume / max_vol) * vol_h
        parts.append(f'<rect x="{x - cw / 2:.1f}" y="{vol_top + vol_h - vh:.1f}" width="{cw:.1f}" height="{max(1.0, vh):.1f}" fill="{col}" opacity="0.38"/>')

    # MA5 / MA20
    closes = [c.close for c in candles]
    for period, color in ((5, "#f59e0b"), (20, "#a78bfa")):
        ma = _sma(closes, period)
        pts = [f"{x_at(i):.1f},{y_price(v):.1f}" for i, v in enumerate(ma) if v is not None]
        if len(pts) >= 2:
            parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.5" points="{" ".join(pts)}"/>')

    # 진입가 / 청산가 타점 수평선
    if entry:
        ye = y_price(entry)
        parts.append(f'<line x1="{pad_l}" y1="{ye:.1f}" x2="{w - pad_r}" y2="{ye:.1f}" stroke="#22c55e" stroke-width="1.6" stroke-dasharray="6,4"/>')
        parts.append(f'<rect x="{pad_l + 4}" y="{ye - 18:.1f}" width="128" height="17" rx="4" fill="#15803d"/>')
        parts.append(f'<text x="{pad_l + 10}" y="{ye - 6:.1f}" fill="#ffffff" font-size="11" font-weight="700" font-family="monospace">ENTRY {entry:,.2f}</text>')
    if exit_:
        yx = y_price(exit_)
        parts.append(f'<line x1="{pad_l}" y1="{yx:.1f}" x2="{w - pad_r}" y2="{yx:.1f}" stroke="#facc15" stroke-width="1.6" stroke-dasharray="6,4"/>')
        parts.append(f'<rect x="{pad_l + 140}" y="{yx - 18:.1f}" width="124" height="17" rx="4" fill="#a16207"/>')
        parts.append(f'<text x="{pad_l + 146}" y="{yx - 6:.1f}" fill="#ffffff" font-size="11" font-weight="700" font-family="monospace">EXIT {exit_:,.2f}</text>')

    # X축 날짜 눈금 (5개)
    if n >= 2:
        for tick in range(5):
            idx = min(n - 1, int(tick * (n - 1) / 4))
            lbl = candles[idx].time[5:16]
            parts.append(f'<text x="{x_at(idx):.1f}" y="{h - 10}" fill="#64748b" font-size="10.5" font-family="monospace" text-anchor="middle">{lbl}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def render_chart_png(candles: list[Candle], trade: dict) -> bytes | None:
    """matplotlib이 설치되어 있으면 고해상도 PNG 바이트를 생성한다. 없으면 None."""
    try:
        import io
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
    except ImportError:
        return None

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10.5, 6.2), dpi=130, gridspec_kw={"height_ratios": [3.5, 1]}, sharex=True
    )
    fig.patch.set_facecolor("#0f172a")
    for ax in (ax1, ax2):
        ax.set_facecolor("#0f172a")
        ax.tick_params(colors="#94a3b8", labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color("#1e293b")
        ax.grid(color="#1e293b", linestyle="-", linewidth=0.6, alpha=0.8)

    for i, c in enumerate(candles):
        col = "#ef4444" if c.close >= c.open else "#3b82f6"
        ax1.plot([i, i], [c.low, c.high], color=col, linewidth=1.1)
        body_lo = min(c.open, c.close)
        body_h = max((c.high - c.low) * 0.015, abs(c.close - c.open))
        ax1.add_patch(Rectangle((i - 0.33, body_lo), 0.66, body_h, facecolor=col, edgecolor=col, linewidth=0.5))
        ax2.bar(i, c.volume, width=0.66, color=col, alpha=0.45)

    closes = [c.close for c in candles]
    for period, color, lbl in ((5, "#f59e0b", "MA5"), (20, "#a78bfa", "MA20")):
        ma = _sma(closes, period)
        xs = [i for i, v in enumerate(ma) if v is not None]
        ys = [v for v in ma if v is not None]
        if len(xs) >= 2:
            ax1.plot(xs, ys, color=color, linewidth=1.3, label=lbl)

    entry = _num(trade.get("entry_price"))
    exit_ = _num(trade.get("exit_price"))
    if entry:
        ax1.axhline(entry, color="#22c55e", linestyle="--", linewidth=1.4, label=f"ENTRY {entry:,.2f}")
    if exit_:
        ax1.axhline(exit_, color="#facc15", linestyle="--", linewidth=1.4, label=f"EXIT {exit_:,.2f}")

    # 한글 폰트 미설치 리눅스 러너에서도 깨지지 않도록 제목에 영문 티커·수치 우선
    sym_label = trade.get("symbol") or trade.get("name") or "TRADE"
    side = "SHORT" if trade.get("side") == "short" else "LONG"
    pct = trade.get("pnl_pct")
    pct_txt = f" ({'+' if _num(pct) and _num(pct) > 0 else ''}{pct}%)" if pct else ""
    ax1.set_title(f"{sym_label} · {side}{pct_txt}  [{trade.get('trade_date', '')}]", color="#f8fafc", fontsize=12, fontweight="bold", loc="left", pad=10)
    ax1.yaxis.tick_right()
    ax2.yaxis.tick_right()
    ax1.legend(loc="upper left", facecolor="#1e293b", edgecolor="#334155", labelcolor="#e2e8f0", fontsize=8.5)

    n = len(candles)
    ticks = sorted({min(n - 1, int(k * (n - 1) / 5)) for k in range(6)}) if n > 1 else [0]
    ax2.set_xticks(ticks)
    ax2.set_xticklabels([candles[i].time[5:16] for i in ticks], fontsize=8, color="#94a3b8")

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    return buf.getvalue()


def generate_chart_for_trade(repo: Repository, trade: dict, candles: list[Candle] | None = None) -> str | None:
    """단일 매매의 자동 차트를 생성·저장하고 chart_path와 일지를 갱신한다."""
    data = candles if candles is not None else fetch_candles_for_trade(trade)
    if not data:
        return None
    d = trade.get("trade_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    y, m = d[:4], d[5:7]
    safe_sym = re.sub(r"[^\w.\-]", "_", (trade.get("symbol") or trade.get("name") or "trade"))[:24]

    png = render_chart_png(data, trade)
    if png is not None and hasattr(repo.storage, "write_bytes"):
        path = f"charts/{y}/{m}/{trade['id']}_{safe_sym}_auto.png"
        repo.storage.write_bytes(path, png)
    else:
        path = f"charts/{y}/{m}/{trade['id']}_{safe_sym}_auto.svg"
        repo.storage.write_text(path, render_chart_svg(data, trade))

    existing = [p.strip() for p in (trade.get("chart_path") or "").split(";") if p.strip()]
    if path not in existing:
        existing.append(path)
        repo.upsert_trade({"id": trade["id"], "chart_path": ";".join(existing)})
    return path


def generate_missing_charts(data_dir: Path, force: bool = False) -> list[str]:
    """원장에서 자동 차트가 없는 매매들에 대해 일괄 생성한다."""
    repo = Repository(LocalStorage(data_dir))
    created: list[str] = []
    for t in list(repo.trades()):
        paths = [p.strip() for p in (t.get("chart_path") or "").split(";") if p.strip()]
        has_auto = any("_auto." in p for p in paths)
        if has_auto and not force:
            continue
        p = generate_chart_for_trade(repo, t)
        if p:
            created.append(p)
    return created


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-AI 자동 타점 차트 생성기")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_gen = sub.add_parser("generate", help="차트 없는 매매의 자동 캔들차트 생성")
    p_gen.add_argument("--data-dir", required=True, type=Path)
    p_gen.add_argument("--force", action="store_true")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.cmd == "generate":
        created = generate_missing_charts(args.data_dir, force=args.force)
        print(f"Generated {len(created)} chart(s):", ", ".join(created) or "none")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
