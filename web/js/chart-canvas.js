/**
 * 브라우저 내 이미지 경량 압축(PNG/JPEG) 및 코인 캔들차트 Canvas PNG 자동 생성.
 */
import { num } from "./repository.js";

const KR_CRYPTO_MAP = {
  비트코인: "BTC", 이더리움: "ETH", 솔라나: "SOL", 리플: "XRP", 도지: "DOGE",
};

/** 클립보드/파일 이미지를 적정 해상도 PNG DataURL로 변환 (GitHub·로컬 용량 경량화) */
export async function compressImageToDataUrl(blob, maxWidth = 1440) {
  const bitmap = await createImageBitmap(blob);
  const scale = bitmap.width > maxWidth ? maxWidth / bitmap.width : 1;
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(bitmap, 0, 0, w, h);
  bitmap.close?.();
  return canvas.toDataURL("image/png");
}

function resolveBinancePair(trade) {
  const ac = trade.asset_class || "";
  if (ac !== "crypto_spot" && ac !== "crypto_futures") return null;
  const raw = (trade.symbol || trade.name || "").trim();
  if (!raw) return null;
  const base = (KR_CRYPTO_MAP[raw] || raw.toUpperCase()).replace(/(USDT|KRW|USD|PERP|-PERP)$/i, "");
  return { pair: `${base}USDT`, futures: ac === "crypto_futures" };
}

function sma(vals, period) {
  return vals.map((_, i) => {
    if (i + 1 < period) return null;
    let s = 0;
    for (let j = i + 1 - period; j <= i; j++) s += vals[j];
    return s / period;
  });
}

/** Binance 공개 CORS API로 코인 캔들을 받아 브라우저 Canvas에서 타점 차트 PNG 생성 */
export async function renderCryptoAutoChartDataUrl(trade) {
  const info = resolveBinancePair(trade);
  if (!info) {
    throw new Error("브라우저 즉시 자동 차트는 코인 종목에서 지원됩니다. 주식·선물은 GitHub Actions 자동 차트 동기화를 실행하거나 Ctrl+V로 캡처를 붙여 넣어 주세요.");
  }
  const endMs = Date.parse(`${trade.trade_date || new Date().toISOString().slice(0, 10)}T23:59:59Z`) + 86400000;
  const startMs = endMs - 4 * 86400000;
  const baseUrl = info.futures
    ? "https://fapi.binance.com/fapi/v1/klines"
    : "https://api.binance.com/api/v3/klines";
  const url = `${baseUrl}?symbol=${encodeURIComponent(info.pair)}&interval=1h&startTime=${startMs}&endTime=${Math.min(endMs, Date.now())}&limit=80`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`시세 조회 실패 (${info.pair}: HTTP ${res.status})`);
  const rows = await res.json();
  if (!Array.isArray(rows) || rows.length < 3) throw new Error(`캔들 데이터가 부족합니다 (${info.pair})`);

  const candles = rows.map((r) => ({
    time: new Date(Number(r[0])).toISOString().slice(5, 16).replace("T", " "),
    open: Number(r[1]), high: Number(r[2]), low: Number(r[3]), close: Number(r[4]), vol: Number(r[5]),
  }));

  const W = 960;
  const H = 560;
  const padL = 24;
  const padR = 92;
  const padT = 62;
  const padB = 34;
  const priceH = 365;
  const volTop = padT + priceH + 14;
  const volH = H - volTop - padB;
  const plotW = W - padL - padR;

  const entry = num(trade.entry_price);
  const exit = num(trade.exit_price);
  const highs = candles.map((c) => c.high).concat([entry, exit].filter(Boolean));
  const lows = candles.map((c) => c.low).concat([entry, exit].filter(Boolean));
  let hi = Math.max(...highs);
  let lo = Math.min(...lows);
  const rawSpan = (hi - lo) || (hi * 0.02) || 1;
  hi += rawSpan * 0.08;
  lo -= rawSpan * 0.08;
  const span = hi - lo;
  const maxVol = Math.max(...candles.map((c) => c.vol), 1);

  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = "#0f172a";
  ctx.fillRect(0, 0, W, H);

  const yPrice = (p) => padT + ((hi - p) / span) * priceH;
  const step = plotW / candles.length;
  const cw = Math.max(2, Math.min(13, step * 0.65));
  const xAt = (i) => padL + (i + 0.5) * step;

  // 타이틀
  const side = trade.side === "short" ? "SHORT" : "LONG";
  const pct = trade.pnl_pct ? ` (${Number(trade.pnl_pct) > 0 ? "+" : ""}${trade.pnl_pct}%)` : "";
  ctx.fillStyle = "#f8fafc";
  ctx.font = "700 18px 'Malgun Gothic', sans-serif";
  ctx.fillText(`${trade.name || trade.symbol || info.pair} · ${side}${pct}`, padL, 30);
  ctx.fillStyle = "#94a3b8";
  ctx.font = "12px 'Malgun Gothic', sans-serif";
  ctx.fillText(`${trade.trade_date || ""} · ${info.pair} 1H · MA5(노랑) / MA20(보라)`, padL, 48);

  // 그리드
  ctx.strokeStyle = "#1e293b";
  ctx.lineWidth = 1;
  ctx.font = "11px monospace";
  for (let g = 0; g < 5; g++) {
    const p = lo + span * (g / 4);
    const y = yPrice(p);
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(p.toLocaleString("en-US", { maximumFractionDigits: 2 }), W - padR + 8, y + 4);
  }

  // 캔들 & 거래량 (상승 빨강 / 하락 파랑)
  candles.forEach((c, i) => {
    const x = xAt(i);
    const col = c.close >= c.open ? "#ef4444" : "#3b82f6";
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(x, yPrice(c.high));
    ctx.lineTo(x, yPrice(c.low));
    ctx.stroke();

    const yo = yPrice(c.open);
    const yc = yPrice(c.close);
    ctx.fillStyle = col;
    ctx.fillRect(x - cw / 2, Math.min(yo, yc), cw, Math.max(1.5, Math.abs(yc - yo)));

    const vh = (c.vol / maxVol) * volH;
    ctx.globalAlpha = 0.4;
    ctx.fillRect(x - cw / 2, volTop + volH - vh, cw, Math.max(1, vh));
    ctx.globalAlpha = 1;
  });

  // MA5 / MA20
  const closes = candles.map((c) => c.close);
  for (const [period, color] of [[5, "#f59e0b"], [20, "#a78bfa"]]) {
    const ma = sma(closes, period);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    let started = false;
    ma.forEach((v, i) => {
      if (v === null) return;
      if (!started) { ctx.moveTo(xAt(i), yPrice(v)); started = true; }
      else ctx.lineTo(xAt(i), yPrice(v));
    });
    ctx.stroke();
  }

  // 진입 / 청산 타점 선
  const drawLevel = (price, color, bg, label, offsetX) => {
    if (!price) return;
    const y = yPrice(price);
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = bg;
    ctx.fillRect(padL + offsetX, y - 19, 134, 17);
    ctx.fillStyle = "#fff";
    ctx.font = "700 11px monospace";
    ctx.fillText(`${label} ${price.toLocaleString("en-US", { maximumFractionDigits: 2 })}`, padL + offsetX + 6, y - 7);
  };
  drawLevel(entry, "#22c55e", "#15803d", "ENTRY", 4);
  drawLevel(exit, "#facc15", "#a16207", "EXIT", 146);

  // X축 날짜
  ctx.fillStyle = "#64748b";
  ctx.font = "10.5px monospace";
  ctx.textAlign = "center";
  for (let t = 0; t < 5; t++) {
    const idx = Math.min(candles.length - 1, Math.floor((t * (candles.length - 1)) / 4));
    ctx.fillText(candles[idx].time, xAt(idx), H - 10);
  }
  return canvas.toDataURL("image/png");
}
