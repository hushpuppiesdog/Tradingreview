/**
 * 자산군·매매 스타일 분류 및 11개 채팅방 매핑 (app/classify.py와 동일 규칙).
 */
export const ASSET_CLASSES = {
  kr_stock: "국내주식",
  us_stock: "미국주식",
  crypto_spot: "코인현물",
  crypto_futures: "코인선물",
  overseas_futures: "해외선물",
  options_0dte: "0DTE옵션",
};

export const STYLES = {
  day: "단타",
  swing: "스윙",
  long: "장투",
};

export const STOCK_CLASSES = ["kr_stock", "us_stock"];

export const ROOMS = { all: "전체 (자동 분류)" };
for (const ac of STOCK_CLASSES) {
  for (const [st, stLabel] of Object.entries(STYLES)) {
    ROOMS[`${ac}.${st}`] = `${ASSET_CLASSES[ac]} ${stLabel}`;
  }
}
for (const ac of ["crypto_spot", "crypto_futures", "overseas_futures", "options_0dte"]) {
  ROOMS[ac] = ASSET_CLASSES[ac];
}

export const CRYPTO = new Set([
  "BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "DOT", "LINK", "TRX", "BNB", "SUI", "APT",
  "ARB", "OP", "PEPE", "SHIB", "TON", "NEAR", "ATOM", "LTC", "BCH", "ETC", "SEI", "WLD", "HYPE",
  "비트코인", "이더리움", "솔라나", "리플", "도지",
]);

export const FUTURES_ROOTS = new Set([
  "ES", "MES", "NQ", "MNQ", "YM", "MYM", "RTY", "M2K", "CL", "MCL", "NG", "GC", "MGC", "SI", "HG",
  "ZB", "ZN", "ZF", "ZT", "6E", "6J", "6B", "6A", "6C", "HSI", "MHI", "NKD", "FDAX", "FESX",
  "나스닥선물", "S&P선물", "항셍", "크루드", "원유선물", "골드선물",
]);

const CRYPTO_FUTURES_HINTS = ["PERP", "선물", "FUTURES", "레버리지", "SWAP"];
const OPTION_HINTS = /(0\s*DTE|제로데이|SPXW|\b\d{2,5}(\.\d+)?\s*[CP]\b|콜옵션|풋옵션|\bCALL\b|\bPUT\b)/i;

function tokens(text) {
  return new Set(text.toUpperCase().split(/[\s/\-_:,()]+/).filter(Boolean));
}

function stripSuffix(str, suffix) {
  return str.endsWith(suffix) ? str.slice(0, -suffix.length) : str;
}

export function guessAssetClass(symbol = "", name = "", market = "", hint = "", strict = false) {
  const text = [symbol, name, market, hint].filter(Boolean).join(" ");
  if (!text) return "";
  const up = text.toUpperCase();
  const toks = tokens(text);

  if (OPTION_HINTS.test(text)) return "options_0dte";

  const cryptoTok = new Set(toks);
  for (const t of toks) {
    cryptoTok.add(stripSuffix(stripSuffix(stripSuffix(t, "USDT"), "KRW"), "USD"));
  }
  const hasCrypto = [...cryptoTok].some((t) => CRYPTO.has(t))
    || ["USDT", "업비트", "바이낸스", "BINANCE", "BYBIT", "빗썸", "OKX", "BITGET"].some((k) => up.includes(k));
  if (hasCrypto) {
    return (CRYPTO_FUTURES_HINTS.some((h) => up.includes(h)) || up.includes("BYBIT"))
      ? "crypto_futures"
      : "crypto_spot";
  }

  const roots = new Set(toks);
  for (const t of toks) roots.add(t.replace(/[FGHJKMNQUVXZ]\d{1,2}$/, ""));
  if ([...roots].some((r) => FUTURES_ROOTS.has(r)) || text.includes("해외선물")) {
    return "overseas_futures";
  }

  const sym = (symbol || "").trim();
  if (/^\d{6}$/.test(sym) || ["코스피", "코스닥", "KOSPI", "KOSDAQ", "KRX"].some((k) => text.includes(k))) {
    return "kr_stock";
  }
  if (/^[A-Za-z]{1,5}(\.[A-Za-z])?$/.test(sym) || ["NASDAQ", "NYSE", "AMEX", "미국", "미주"].some((k) => up.includes(k))) {
    return "us_stock";
  }
  if (!strict && /[가-힣]/.test(name || symbol || "")) {
    return "kr_stock";
  }
  return "";
}

export function guessStyle(holding = "", entryDate = "", exitDate = "") {
  if (entryDate && exitDate) {
    const d1 = Date.parse(entryDate);
    const d2 = Date.parse(exitDate);
    if (!Number.isNaN(d1) && !Number.isNaN(d2)) {
      const days = Math.round((d2 - d1) / 86400000);
      return days <= 0 ? "day" : days <= 30 ? "swing" : "long";
    }
  }
  const h = holding || "";
  if (/(분|시간|당일|데이|스캘|초)/.test(h)) return "day";
  if (/(개월|달|년|장기|장투)/.test(h)) return "long";
  if (/(일|주|스윙|오버나잇)/.test(h)) return "swing";
  return "";
}

export function roomFor(assetClass, style) {
  if (STOCK_CLASSES.includes(assetClass)) return `${assetClass}.${style || "day"}`;
  return ASSET_CLASSES[assetClass] ? assetClass : "all";
}

export function roomDefaults(room) {
  if (STOCK_CLASSES.includes(room) || room === "all" || !room) return ["", ""];
  const [ac, st = ""] = room.split(".");
  return [ASSET_CLASSES[ac] ? ac : "", STYLES[st] ? st : ""];
}

export function tradeRoom(t) {
  return roomFor(t.asset_class || "", t.style || "");
}

export function inRoom(t, room) {
  return !room || room === "all" || tradeRoom(t) === room;
}

export function categoryLabel(assetClass, style) {
  if (!assetClass) return "미분류";
  const label = ASSET_CLASSES[assetClass] || assetClass;
  return STYLES[style] ? `${label} ${STYLES[style]}` : label;
}
