/**
 * 브라우저 내 CSV 파싱·직렬화 및 체결 → 왕복 매매(FIFO) 변환.
 * app/importers/csv_import.py & base.py와 동일 로직.
 */

const EPS = 1e-9;

export const ALIASES = {
  time: ["time", "datetime", "date", "체결시간", "체결일시", "주문일시", "거래일시", "일시", "체결일자", "거래일자", "Date(UTC)", "Time"],
  symbol: ["symbol", "ticker", "code", "종목코드", "코드", "심볼", "마켓", "Pair", "Symbol", "Contract"],
  name: ["name", "종목명", "종목", "코인명", "Name"],
  side: ["side", "type", "매매구분", "구분", "매수매도", "거래종류", "주문구분", "Side", "Type"],
  price: ["price", "체결가", "체결단가", "체결가격", "거래단가", "단가", "Price", "Avg Price"],
  quantity: ["quantity", "qty", "amount", "체결수량", "수량", "거래수량", "Executed", "Quantity", "Filled"],
  fee: ["fee", "commission", "수수료", "Fee", "Commission"],
  currency: ["currency", "통화", "Currency"],
  exec_id: ["exec_id", "id", "trade_id", "체결번호", "주문번호", "Trade ID", "Order ID"],
  asset_class: ["asset_class"],
  multiplier: ["multiplier", "승수", "Multiplier"],
};

const BUY_RE = /^(buy|b|bid|long|매수|현금매수|신용매수|.*매수)$/i;
const SELL_RE = /^(sell|s|ask|short|매도|현금매도|신용매도|.*매도)$/i;

/** RFC-4180 호환 CSV 파서 → 헤더·행 객체 배열 */
export function parseCsvTable(text) {
  const src = (text || "").replace(/^\uFEFF/, "");
  const rows = [];
  let row = [];
  let cell = "";
  let inQuotes = false;

  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (inQuotes) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          cell += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\r" || ch === "\n") {
      if (ch === "\r" && src[i + 1] === "\n") i++;
      row.push(cell);
      cell = "";
      if (row.some((c) => c !== "")) rows.push(row);
      row = [];
    } else {
      cell += ch;
    }
  }
  if (cell !== "" || row.length > 0) {
    row.push(cell);
    if (row.some((c) => c !== "")) rows.push(row);
  }
  if (rows.length === 0) return { headers: [], records: [] };

  const headers = rows[0].map((h) => h.trim());
  const records = rows.slice(1).map((r) => {
    const obj = {};
    headers.forEach((h, idx) => {
      obj[h] = r[idx] !== undefined ? r[idx] : "";
    });
    return obj;
  });
  return { headers, records };
}

/** 객체 배열 → UTF-8 BOM 포함 CSV 문자열 */
export function stringifyCsvTable(fields, rows, withBom = true) {
  const escCell = (v) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [fields.map(escCell).join(",")];
  for (const r of rows) {
    lines.push(fields.map((f) => escCell(r[f])).join(","));
  }
  return (withBom ? "\uFEFF" : "") + lines.join("\n") + "\n";
}

function cleanFloat(v) {
  const s = String(v || "").replace(/[^\d.\-eE]/g, "");
  if (!s || s === "-" || s === ".") return 0;
  const n = Number(s);
  return Number.isFinite(n) ? n : 0;
}

function normalizeTime(v) {
  const s = String(v || "").trim();
  const m1 = s.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?/);
  if (m1) {
    const [, y, mo, d, hh = "00", mm = "00", ss = "00"] = m1;
    return `${y}-${mo.padStart(2, "0")}-${d.padStart(2, "0")}T${hh.padStart(2, "0")}:${mm.padStart(2, "0")}:${ss.padStart(2, "0")}`;
  }
  const m2 = s.match(/^(\d{4})(\d{2})(\d{2})(?:\s*(\d{2})(\d{2})(\d{2}))?$/);
  if (m2) {
    const [, y, mo, d, hh = "00", mm = "00", ss = "00"] = m2;
    return `${y}-${mo}-${d}T${hh}:${mm}:${ss}`;
  }
  const dt = new Date(s);
  if (!Number.isNaN(dt.getTime())) {
    return dt.toISOString().slice(0, 19);
  }
  throw new Error(`날짜 형식을 알 수 없습니다: ${s}`);
}

/** 결정적 32비트 FNV-1a 해시 (동기식 ID 생성용) */
function shortHash(str, len = 7) {
  let h1 = 0x811c9dc5;
  let h2 = 0x01000193;
  for (let i = 0; i < str.length; i++) {
    const c = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (c + i), 0x27d4eb2d) >>> 0;
  }
  return (h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0")).slice(0, len);
}

function resolveHeaders(headers) {
  const norm = new Map(headers.map((h) => [h.trim().toLowerCase(), h]));
  const found = {};
  for (const [key, names] of Object.entries(ALIASES)) {
    for (const n of names) {
      if (norm.has(n.toLowerCase())) {
        found[key] = norm.get(n.toLowerCase());
        break;
      }
    }
  }
  const missing = ["time", "symbol", "side", "price", "quantity"].filter((k) => !found[k]);
  if (missing.length) {
    throw new Error(`CSV에서 필수 열을 찾지 못했습니다: ${missing.join(", ")} (헤더: ${headers.join(", ")})`);
  }
  return found;
}

export function parseExecutionCsv(text, source, market = "", assetClass = "") {
  const { headers, records } = parseCsvTable(text);
  const cols = resolveHeaders(headers);
  const out = [];
  records.forEach((row, i) => {
    const get = (k) => (cols[k] ? String(row[cols[k]] || "").trim() : "");
    const sideRaw = get("side");
    const side = BUY_RE.test(sideRaw) ? "buy" : SELL_RE.test(sideRaw) ? "sell" : "";
    const sym = get("symbol");
    if (!side || !sym) return;
    const execId = get("exec_id") || shortHash(`${Object.values(row).join("|")}|${i}`, 12);
    out.push({
      source,
      exec_id: execId,
      time: normalizeTime(get("time")),
      symbol: sym,
      side,
      price: cleanFloat(get("price")),
      quantity: Math.abs(cleanFloat(get("quantity"))),
      fee: Math.abs(cleanFloat(get("fee"))),
      name: get("name"),
      currency: get("currency"),
      market,
      asset_class: get("asset_class") || assetClass,
      multiplier: cleanFloat(get("multiplier")) || 1.0,
    });
  });
  return out;
}

function vwap(execs, qtys) {
  const total = qtys.reduce((a, b) => a + b, 0);
  if (!total) return 0;
  let sum = 0;
  for (let i = 0; i < execs.length; i++) sum += execs[i].price * qtys[i];
  return sum / total;
}

function episodeToTrade(ep) {
  const first = ep.opens[0];
  const last = ep.closes[ep.closes.length - 1];
  const qty = ep.closeQty.reduce((a, b) => a + b, 0);
  const entry = vwap(ep.opens, ep.openQty);
  const exit = vwap(ep.closes, ep.closeQty);
  const mult = first.multiplier || 1.0;

  let fees = 0;
  const allE = [...ep.opens, ...ep.closes];
  const allQ = [...ep.openQty, ...ep.closeQty];
  for (let i = 0; i < allE.length; i++) {
    if (allE[i].quantity) fees += (allE[i].fee * allQ[i]) / allE[i].quantity;
  }

  const pnl = (exit - entry) * qty * mult * ep.direction - fees;
  const tradeId = "x" + shortHash(`${first.source}|${first.symbol}|${first.exec_id}`, 7);
  const refs = [...new Set(allE.map((e) => e.exec_id))];
  return {
    id: tradeId,
    source: first.source,
    source_ref: refs.join(";"),
    trade_date: last.time.slice(0, 10),
    entry_date: first.time.slice(0, 10),
    asset_class: first.asset_class || "",
    market: first.market || "",
    symbol: first.symbol,
    name: first.name || "",
    side: ep.direction > 0 ? "long" : "short",
    entry_price: Number(entry.toFixed(8)),
    exit_price: Number(exit.toFixed(8)),
    quantity: Number(qty.toFixed(8)),
    fees: Number(fees.toFixed(8)),
    pnl: Number(pnl.toFixed(8)),
    pnl_pct: entry ? Number((((exit - entry) / entry) * 100 * ep.direction).toFixed(2)) : "",
    holding: "",
  };
}

export function matchRoundTrips(executions) {
  const sorted = [...executions].sort((a, b) =>
    a.time === b.time ? String(a.exec_id).localeCompare(String(b.exec_id)) : a.time.localeCompare(b.time)
  );
  const byKey = new Map();
  for (const e of sorted) {
    const k = `${e.source}::${e.symbol}`;
    if (!byKey.has(k)) byKey.set(k, []);
    byKey.get(k).push(e);
  }

  const trades = [];
  let openPositions = 0;
  for (const execs of byKey.values()) {
    let pos = 0;
    let ep = null;
    for (const e of execs) {
      const sign = e.side === "buy" ? 1 : -1;
      let remaining = e.quantity;
      while (remaining > EPS) {
        if (!ep || Math.abs(pos) < EPS) {
          ep = { direction: sign, opens: [], openQty: [], closes: [], closeQty: [] };
        }
        if (sign === ep.direction) {
          ep.opens.push(e);
          ep.openQty.push(remaining);
          pos += sign * remaining;
          remaining = 0;
        } else {
          const q = Math.min(remaining, Math.abs(pos));
          ep.closes.push(e);
          ep.closeQty.push(q);
          pos += sign * q;
          remaining -= q;
          if (Math.abs(pos) < EPS) {
            trades.push(episodeToTrade(ep));
            pos = 0;
            ep = null;
          }
        }
      }
    }
    if (Math.abs(pos) > EPS) openPositions++;
  }
  return { trades, openPositions };
}
