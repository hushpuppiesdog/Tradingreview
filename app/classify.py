"""자산군·매매 스타일 분류와 채팅방 매핑.

- 자산군(asset_class): kr_stock, us_stock, crypto_spot, crypto_futures, overseas_futures, options_0dte
- 스타일(style): day(단타), swing(스윙), long(장투)
- 채팅방(room): 주식은 자산군×스타일, 나머지는 자산군 하나가 방 하나. 'all'은 전체(자동 분류) 방.

Claude가 분류한 값을 우선 쓰고, 비어 있으면 아래 규칙으로 채운다.
나중에 증권사·거래소 체결 내역을 가져올 때도 같은 규칙을 쓴다.
"""
from __future__ import annotations

import re
from datetime import date

ASSET_CLASSES = {
    "kr_stock": "국내주식",
    "us_stock": "미국주식",
    "crypto_spot": "코인현물",
    "crypto_futures": "코인선물",
    "overseas_futures": "해외선물",
    "options_0dte": "0DTE옵션",
}
STYLES = {"day": "단타", "swing": "스윙", "long": "장투"}
STOCK_CLASSES = ("kr_stock", "us_stock")

# 방 순서 = 화면에 보이는 순서
ROOMS: dict[str, str] = {"all": "전체 (자동 분류)"}
for _ac in STOCK_CLASSES:
    for _st, _st_label in STYLES.items():
        ROOMS[f"{_ac}.{_st}"] = f"{ASSET_CLASSES[_ac]} {_st_label}"
for _ac in ("crypto_spot", "crypto_futures", "overseas_futures", "options_0dte"):
    ROOMS[_ac] = ASSET_CLASSES[_ac]

CRYPTO = {
    "BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "DOT", "LINK", "TRX", "BNB", "SUI", "APT",
    "ARB", "OP", "PEPE", "SHIB", "TON", "NEAR", "ATOM", "LTC", "BCH", "ETC", "SEI", "WLD", "HYPE",
    "비트코인", "이더리움", "솔라나", "리플", "도지",
}
FUTURES_ROOTS = {
    "ES", "MES", "NQ", "MNQ", "YM", "MYM", "RTY", "M2K", "CL", "MCL", "NG", "GC", "MGC", "SI", "HG",
    "ZB", "ZN", "ZF", "ZT", "6E", "6J", "6B", "6A", "6C", "HSI", "MHI", "NKD", "FDAX", "FESX",
    "나스닥선물", "S&P선물", "항셍", "크루드", "원유선물", "골드선물",
}
CRYPTO_FUTURES_HINTS = ("PERP", "선물", "FUTURES", "레버리지", "SWAP")
OPTION_HINTS = re.compile(r"(0\s*DTE|제로데이|SPXW|\b\d{2,5}(\.\d+)?\s*[CP]\b|콜옵션|풋옵션|\bCALL\b|\bPUT\b)", re.I)


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[\s/\-_:,()]+", text.upper()) if t}


def guess_asset_class(symbol: str = "", name: str = "", market: str = "", hint: str = "",
                      strict: bool = False) -> str:
    """strict=True면 '한글 종목명이면 국내주식' 같은 약한 추정은 하지 않는다."""
    text = " ".join(x for x in (symbol, name, market, hint) if x)
    if not text:
        return ""
    up = text.upper()
    toks = _tokens(text)
    if OPTION_HINTS.search(text):
        return "options_0dte"
    crypto_tok = {t.removesuffix("USDT").removesuffix("KRW").removesuffix("USD") for t in toks} | toks
    if crypto_tok & CRYPTO or any(k in up for k in ("USDT", "업비트", "바이낸스", "BINANCE", "BYBIT", "빗썸", "OKX", "BITGET")):
        return "crypto_futures" if any(h in up for h in CRYPTO_FUTURES_HINTS) or "BYBIT" in up else "crypto_spot"
    roots = {re.sub(r"[FGHJKMNQUVXZ]\d{1,2}$", "", t) for t in toks}  # NQZ5 → NQ
    if (roots | toks) & FUTURES_ROOTS or "해외선물" in text:
        return "overseas_futures"
    if re.fullmatch(r"\d{6}", symbol.strip()) or any(k in text for k in ("코스피", "코스닥", "KOSPI", "KOSDAQ", "KRX")):
        return "kr_stock"
    if re.fullmatch(r"[A-Za-z]{1,5}(\.[A-Za-z])?", symbol.strip()) or any(k in up for k in ("NASDAQ", "NYSE", "AMEX", "미국", "미주")):
        return "us_stock"
    if not strict and re.search(r"[가-힣]", name or symbol):  # 한글 종목명이면 국내주식으로 본다
        return "kr_stock"
    return ""


def guess_style(holding: str = "", entry_date: str = "", exit_date: str = "") -> str:
    try:
        if entry_date and exit_date:
            days = (date.fromisoformat(exit_date) - date.fromisoformat(entry_date)).days
            return "day" if days <= 0 else "swing" if days <= 30 else "long"
    except ValueError:
        pass
    h = holding or ""
    if re.search(r"(분|시간|당일|데이|스캘|초)", h):
        return "day"
    if re.search(r"(개월|달|년|장기|장투)", h):
        return "long"
    if re.search(r"(일|주|스윙|오버나잇)", h):
        return "swing"
    return ""


def room_for(asset_class: str, style: str) -> str:
    if asset_class in STOCK_CLASSES:
        return f"{asset_class}.{style or 'day'}"
    return asset_class if asset_class in ASSET_CLASSES else "all"


def room_defaults(room: str) -> tuple[str, str]:
    """방에서 말한 매매의 기본 자산군·스타일."""
    if room in STOCK_CLASSES or room == "all":
        return "", ""
    ac, _, st = room.partition(".")
    return (ac if ac in ASSET_CLASSES else ""), (st if st in STYLES else "")


def category_label(asset_class: str, style: str) -> str:
    if not asset_class:
        return "미분류"
    label = ASSET_CLASSES.get(asset_class, asset_class)
    return f"{label} {STYLES[style]}" if style in STYLES else label
