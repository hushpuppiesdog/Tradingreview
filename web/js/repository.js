/**
 * 클라이언트 사이드 저장소 + GitHub Contents API 직통신 동기화 엔진.
 *
 * 데이터 구조는 app/repository.py와 100% 동일:
 * - ledger/trades.csv
 * - chats/YYYY/MM/YYYY-MM-DD.json
 * - journal/YYYY/MM/YYYY-MM-DD.md
 * - executions/<source>.csv
 */
import {
  ASSET_CLASSES, ROOMS, STYLES, guessAssetClass, guessStyle, inRoom, roomDefaults, tradeRoom,
} from "./classify.js";
import { matchRoundTrips, parseCsvTable, stringifyCsvTable } from "./csv-import.js";

export const SCHEMA_VERSION = 2;
export const LEDGER_PATH = "ledger/trades.csv";

export const TRADE_FIELDS = [
  "id", "trade_date", "entry_date", "asset_class", "style", "market", "symbol", "name", "side",
  "entry_price", "exit_price", "quantity", "fees", "pnl", "pnl_pct",
  "holding", "setup", "entry_reason", "exit_reason", "emotion",
  "mistakes", "followed_plan", "grade", "lesson", "chart_path", "source", "source_ref", "created_at", "updated_at",
];
export const REVIEW_FIELDS = ["setup", "entry_reason", "exit_reason", "emotion", "grade", "lesson"];
const NUMERIC_FIELDS = new Set(["entry_price", "exit_price", "quantity", "fees", "pnl", "pnl_pct"]);
const EXECUTION_FIELDS = ["source", "exec_id", "time", "symbol", "side", "price", "quantity", "fee", "name", "currency", "market", "asset_class", "multiplier"];

const FILE_PREFIX = "tr_v2_file::";

export function nowIsoLocal() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function todayStr() {
  return nowIsoLocal().slice(0, 10);
}

export function num(v) {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(String(v).replace(/,/g, ""));
  return Number.isFinite(n) ? n : null;
}

export function fmtNum(v) {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(Number(v).toFixed(4));
  return Number.isInteger(n) ? String(n) : String(n);
}

function dayPath(kind, date, ext) {
  const [y, m] = date.split("-");
  return `${kind}/${y}/${m}/${date}.${ext}`;
}

function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function base64ToUtf8(b64) {
  const bin = atob((b64 || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder("utf-8").decode(bytes);
}

function mimeForPath(path) {
  const low = String(path || "").toLowerCase();
  if (low.endsWith(".png")) return "image/png";
  if (low.endsWith(".jpg") || low.endsWith(".jpeg")) return "image/jpeg";
  if (low.endsWith(".webp")) return "image/webp";
  if (low.endsWith(".svg")) return "image/svg+xml";
  return "application/octet-stream";
}

/** 로컬 브라우저 저장소 (토큰 없이 즉시 사용) */
export class LocalBrowserStorage {
  async readText(path) {
    return localStorage.getItem(FILE_PREFIX + path);
  }
  async writeText(path, text) {
    localStorage.setItem(FILE_PREFIX + path, text);
  }
  async readDataUrl(path) {
    const raw = localStorage.getItem(FILE_PREFIX + path);
    if (!raw) return null;
    if (raw.startsWith("data:")) return raw;
    if (path.toLowerCase().endsWith(".svg")) return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(raw)}`;
    return `data:${mimeForPath(path)};base64,${raw}`;
  }
  async writeDataUrl(path, dataUrl) {
    localStorage.setItem(FILE_PREFIX + path, dataUrl);
  }
  listPaths() {
    const out = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(FILE_PREFIX)) out.push(k.slice(FILE_PREFIX.length));
    }
    return out.sort();
  }
  location() {
    return "브라우저 로컬 저장소 (오프라인 모드)";
  }
}

/** GitHub Contents API 직통신 저장소 (Private 데이터 리포지토리 권장) */
export class GitHubRepoStorage {
  constructor({ owner, repo, branch = "main", token }) {
    this.owner = owner.trim();
    this.repo = repo.trim();
    this.branch = (branch || "main").trim();
    this.token = token.trim();
    this._shaCache = new Map();
    this._localMirror = new LocalBrowserStorage();
  }

  _headers() {
    return {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${this.token}`,
      "X-GitHub-Api-Version": "2022-11-28",
    };
  }

  _url(path) {
    const encoded = path.split("/").map(encodeURIComponent).join("/");
    return `https://api.github.com/repos/${encodeURIComponent(this.owner)}/${encodeURIComponent(this.repo)}/contents/${encoded}`;
  }

  async verifyRepo() {
    const res = await fetch(
      `https://api.github.com/repos/${encodeURIComponent(this.owner)}/${encodeURIComponent(this.repo)}`,
      { headers: this._headers() }
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.message || `리포지토리 접근 실패 (HTTP ${res.status})`);
    }
    const info = await res.json();
    return {
      fullName: info.full_name,
      isPrivate: Boolean(info.private),
      defaultBranch: info.default_branch || "main",
      permissions: info.permissions || {},
    };
  }

  async readText(path) {
    const res = await fetch(`${this._url(path)}?ref=${encodeURIComponent(this.branch)}`, {
      headers: this._headers(),
      cache: "no-store",
    });
    if (res.status === 404) {
      this._shaCache.delete(path);
      return null;
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.message || `GitHub 읽기 실패 (${path}: HTTP ${res.status})`);
    }
    const data = await res.json();
    this._shaCache.set(path, data.sha);
    const text = base64ToUtf8(data.content);
    await this._localMirror.writeText(path, text);
    return text;
  }

  async writeText(path, text, message = `chore(review): update ${path}`) {
    await this._localMirror.writeText(path, text);
    const attempt = async (retry) => {
      let sha = this._shaCache.get(path);
      if (!sha) {
        const probe = await fetch(`${this._url(path)}?ref=${encodeURIComponent(this.branch)}`, {
          headers: this._headers(),
          cache: "no-store",
        });
        if (probe.ok) {
          const info = await probe.json();
          sha = info.sha;
        }
      }
      const body = {
        message,
        content: utf8ToBase64(text),
        branch: this.branch,
      };
      if (sha) body.sha = sha;

      const res = await fetch(this._url(path), {
        method: "PUT",
        headers: { ...this._headers(), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (res.status === 409 && retry) {
        this._shaCache.delete(path);
        return attempt(false);
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.message || `GitHub 커밋 실패 (${path}: HTTP ${res.status})`);
      }
      const saved = await res.json();
      if (saved.content?.sha) this._shaCache.set(path, saved.content.sha);
    };
    await attempt(true);
  }

  async readDataUrl(path) {
    const cached = await this._localMirror.readDataUrl(path);
    if (cached) return cached;
    const res = await fetch(`${this._url(path)}?ref=${encodeURIComponent(this.branch)}`, {
      headers: this._headers(),
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (data.sha) this._shaCache.set(path, data.sha);
    const cleanB64 = (data.content || "").replace(/\s+/g, "");
    const url = `data:${mimeForPath(path)};base64,${cleanB64}`;
    try {
      await this._localMirror.writeDataUrl(path, url);
    } catch {
      // localStorage 용량 초과 시 원격만 유지
    }
    return url;
  }

  async writeDataUrl(path, dataUrl, message = `chore(chart): add ${path}`) {
    try {
      await this._localMirror.writeDataUrl(path, dataUrl);
    } catch {
      // 대용량 이미지 로컬 캐시 실패는 무시하고 GitHub 업로드 진행
    }
    const b64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
    const attempt = async (retry) => {
      let sha = this._shaCache.get(path);
      if (!sha) {
        const probe = await fetch(`${this._url(path)}?ref=${encodeURIComponent(this.branch)}`, {
          headers: this._headers(),
          cache: "no-store",
        });
        if (probe.ok) sha = (await probe.json()).sha;
      }
      const body = { message, content: b64, branch: this.branch };
      if (sha) body.sha = sha;
      const res = await fetch(this._url(path), {
        method: "PUT",
        headers: { ...this._headers(), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (res.status === 409 && retry) {
        this._shaCache.delete(path);
        return attempt(false);
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.message || `GitHub 이미지 커밋 실패 (${path}: HTTP ${res.status})`);
      }
      const saved = await res.json();
      if (saved.content?.sha) this._shaCache.set(path, saved.content.sha);
    };
    await attempt(true);
  }

  location() {
    return `GitHub: ${this.owner}/${this.repo} (${this.branch})`;
  }
}

function classifyTrade(t, room = null) {
  if (!ASSET_CLASSES[t.asset_class]) t.asset_class = "";
  if (!STYLES[t.style]) t.style = "";
  const [roomAc, roomSt] = roomDefaults(room || "all");
  if (!t.asset_class) {
    t.asset_class =
      guessAssetClass(t.symbol, t.name, t.market, t.holding, true)
      || roomAc
      || guessAssetClass(t.symbol, t.name, t.market, t.holding, false);
    if (t.asset_class === "crypto_spot" && t.side === "short") t.asset_class = "crypto_futures";
  }
  if (!t.style) {
    const sameClass = !roomAc || roomAc === t.asset_class;
    t.style = (sameClass ? roomSt : "") || guessStyle(t.holding, t.entry_date, t.trade_date);
    if (!t.style && t.asset_class === "options_0dte") t.style = "day";
  }
}

export class Repository {
  constructor(storage) {
    this.storage = storage;
    this._trades = null;
    this._chatCache = new Map();
  }

  invalidate() {
    this._trades = null;
    this._chatCache.clear();
  }

  async trades() {
    if (this._trades === null) {
      const text = await this.storage.readText(LEDGER_PATH);
      const { records } = text ? parseCsvTable(text) : { records: [] };
      this._trades = records.map((r) => {
        const row = {};
        for (const f of TRADE_FIELDS) row[f] = r[f] || "";
        return row;
      });
      let migrated = false;
      for (const t of this._trades) {
        if (!t.asset_class) {
          classifyTrade(t);
          if (t.asset_class) migrated = true;
        }
      }
      if (migrated) await this._saveLedger();
    }
    return this._trades;
  }

  async _saveLedger() {
    const rows = [...(await this.trades())].sort((a, b) =>
      a.trade_date === b.trade_date
        ? a.created_at.localeCompare(b.created_at)
        : a.trade_date.localeCompare(b.trade_date)
    );
    const csv = stringifyCsvTable(TRADE_FIELDS, rows, true);
    await this.storage.writeText(LEDGER_PATH, csv, "chore(ledger): update trades.csv");
  }

  static normalize(data, base) {
    const t = { ...base };
    for (const k of TRADE_FIELDS) {
      if (k === "id" || k === "created_at" || k === "updated_at") continue;
      let v = data[k];
      if (v === null || v === undefined || v === "") continue;
      if (Array.isArray(v)) v = v.map((x) => String(x).trim()).filter(Boolean).join(";");
      if (typeof v === "boolean") v = v ? "Y" : "N";
      if (NUMERIC_FIELDS.has(k)) v = fmtNum(num(v));
      t[k] = String(v).trim();
    }
    if (t.side) {
      const low = t.side.toLowerCase();
      t.side = ["short", "숏", "공매도", "sell", "put"].includes(low) ? "short" : "long";
    }
    const entry = num(t.entry_price);
    const exit = num(t.exit_price);
    const qty = num(t.quantity);
    const fees = num(t.fees) || 0;
    if (entry && exit) {
      const dir = t.side === "short" ? -1 : 1;
      if (!t.pnl && qty) t.pnl = fmtNum((exit - entry) * qty * dir - fees);
      if (!t.pnl_pct) t.pnl_pct = fmtNum(Number((((exit - entry) / entry) * 100 * dir).toFixed(2)));
    }
    return t;
  }

  async _upsertInMemory(data, room = null, keepId = false) {
    const ts = nowIsoLocal();
    const list = await this.trades();
    const existing = data.id ? list.find((x) => x.id === data.id) : null;
    if (existing) {
      const before = JSON.stringify(existing);
      Object.assign(existing, Repository.normalize(data, existing));
      classifyTrade(existing, room);
      if (JSON.stringify(existing) !== before) existing.updated_at = ts;
      return { trade: existing, created: false };
    }
    const base = Object.fromEntries(TRADE_FIELDS.map((f) => [f, ""]));
    const randId = Math.random().toString(16).slice(2, 10).padEnd(8, "0");
    base.id = keepId && data.id ? data.id : randId;
    base.trade_date = todayStr();
    base.created_at = ts;
    base.source = "chat";
    const result = Repository.normalize(data, base);
    classifyTrade(result, room);
    result.updated_at = ts;
    list.push(result);
    return { trade: result, created: true };
  }

  async upsertTrade(data, room = null) {
    const { trade } = await this._upsertInMemory(data, room, false);
    await this._saveLedger();
    await this.renderJournal(trade.trade_date);
    return trade;
  }

  async saveChartImage(date, nameHint, dataUrl) {
    const [y, m] = (date || todayStr()).split("-");
    const safe = String(nameHint || "chart").replace(/[^\w.\-가-힣]/g, "_").slice(0, 32);
    const stamp = Date.now().toString(36).slice(-5);
    const path = `charts/${y}/${m}/${safe}_${stamp}.png`;
    await this.storage.writeDataUrl(path, dataUrl, `chore(chart): save ${path}`);
    return path;
  }

  async loadChartDataUrl(path) {
    if (!path) return null;
    if (path.startsWith("data:") || path.startsWith("http")) return path;
    return this.storage.readDataUrl ? this.storage.readDataUrl(path) : null;
  }

  async deleteTrade(tradeId) {
    const list = await this.trades();
    const idx = list.findIndex((t) => t.id === tradeId);
    if (idx < 0) return false;
    const [removed] = list.splice(idx, 1);
    await this._saveLedger();
    await this.renderJournal(removed.trade_date);
    return true;
  }

  /** 삭제 되돌리기: 삭제 직전 매매 객체를 같은 id·필드 그대로 원장에 다시 넣는다. */
  async restoreTrade(trade) {
    if (!trade?.id) return null;
    const list = await this.trades();
    if (list.some((t) => t.id === trade.id)) return null;
    const restored = Object.fromEntries(TRADE_FIELDS.map((f) => [f, trade[f] ?? ""]));
    list.push(restored);
    await this._saveLedger();
    await this.renderJournal(restored.trade_date);
    return restored;
  }

  async unreviewed(limit = 20) {
    const list = await this.trades();
    return list
      .filter((t) => t.source && t.source !== "chat" && !REVIEW_FIELDS.some((f) => t[f]))
      .sort((a, b) => b.trade_date.localeCompare(a.trade_date))
      .slice(0, limit);
  }

  async ingestExecutions(source, executions) {
    const safeName = source.replace(/[^\w.\-가-힣]/g, "_");
    const path = `executions/${safeName}.csv`;
    const prevText = await this.storage.readText(path);
    const prev = prevText ? parseCsvTable(prevText).records.map((r) => ({
      ...r,
      price: Number(r.price || 0),
      quantity: Number(r.quantity || 0),
      fee: Number(r.fee || 0),
      multiplier: Number(r.multiplier || 1) || 1,
    })) : [];
    const seen = new Set(prev.map((e) => `${e.source}:${e.exec_id}`));
    const fresh = executions.filter((e) => !seen.has(`${e.source}:${e.exec_id}`));
    const merged = [...prev, ...fresh];
    if (fresh.length) {
      await this.storage.writeText(path, stringifyCsvTable(EXECUTION_FIELDS, merged, true), `chore(exec): import ${safeName}`);
    }
    const { trades: matched, openPositions } = matchRoundTrips(merged);
    let added = 0;
    let updated = 0;
    const touchedDates = new Set();
    for (const raw of matched) {
      const clean = {};
      for (const [k, v] of Object.entries(raw)) {
        if (v !== null && v !== undefined && !REVIEW_FIELDS.includes(k)) clean[k] = v;
      }
      const before = (await this.trades()).find((t) => t.id === clean.id);
      const snap = before ? JSON.stringify(before) : null;
      const { trade, created } = await this._upsertInMemory(clean, null, true);
      if (created) added++;
      else if (snap !== JSON.stringify(trade)) updated++;
      else continue;
      touchedDates.add(trade.trade_date);
    }
    if (touchedDates.size) {
      await this._saveLedger();
      for (const d of touchedDates) await this.renderJournal(d);
    }
    return { new_executions: fresh.length, added, updated, open_positions: openPositions };
  }

  async chat(date) {
    if (this._chatCache.has(date)) return this._chatCache.get(date);
    const text = await this.storage.readText(dayPath("chats", date, "json"));
    let obj;
    if (text) {
      obj = JSON.parse(text);
      obj.messages = (obj.messages || []).map((m) => ({ room: "all", ...m }));
      obj.notes = (obj.notes || []).map((n) => (typeof n === "string" ? { room: "all", text: n } : n));
    } else {
      obj = { schema: SCHEMA_VERSION, date, messages: [], notes: [] };
    }
    this._chatCache.set(date, obj);
    return obj;
  }

  async saveChat(chat) {
    chat.schema = SCHEMA_VERSION;
    this._chatCache.set(chat.date, chat);
    await this.storage.writeText(
      dayPath("chats", chat.date, "json"),
      JSON.stringify(chat, null, 2),
      `chore(chat): save ${chat.date}`
    );
    await this.renderJournal(chat.date, chat);
  }

  async renderJournal(date, chatObj = null) {
    const chat = chatObj || (await this.chat(date));
    const dayTrades = (await this.trades()).filter((t) => t.trade_date === date);
    if (!dayTrades.length && !chat.notes.length) return;
    const total = dayTrades.reduce((acc, t) => acc + (num(t.pnl) || 0), 0);
    const lines = [
      `# ${date} 매매 복기`,
      "",
      `- 매매 수: ${dayTrades.length}`,
      `- 실현 손익 합계(통화 혼합): ${fmtNum(total)}`,
      "",
    ];
    const order = Object.keys(ROOMS);
    const groups = new Map();
    for (const t of dayTrades) {
      const r = tradeRoom(t);
      if (!groups.has(r)) groups.set(r, []);
      groups.get(r).push(t);
    }
    const notesByRoom = new Map();
    for (const n of chat.notes) {
      const r = n.room || "all";
      if (!notesByRoom.has(r)) notesByRoom.set(r, []);
      notesByRoom.get(r).push(n.text);
    }
    const roomKeys = [...new Set([...groups.keys(), ...notesByRoom.keys()])].sort(
      (a, b) => order.indexOf(a) - order.indexOf(b)
    );
    for (const r of roomKeys) {
      const rows = groups.get(r) || [];
      lines.push(`## ${ROOMS[r] || r}`, "");
      if (rows.length) {
        const sum = rows.reduce((a, t) => a + (num(t.pnl) || 0), 0);
        lines.push(`- 손익 합계: ${fmtNum(sum)}`, "");
        lines.push("| 종목 | 방향 | 진입 | 청산 | 수량 | 손익 | 수익률% | 셋업 | 실수 | 원칙준수 | 등급 |");
        lines.push("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |");
        for (const t of rows) {
          lines.push("| " + [
            t.name || t.symbol, t.side, t.entry_price, t.exit_price, t.quantity,
            t.pnl, t.pnl_pct, t.setup, t.mistakes, t.followed_plan, t.grade,
          ].join(" | ") + " |");
        }
        lines.push("");
        for (const t of rows) {
          const detail = [`### ${t.name || t.symbol} (${t.id})`];
          for (const [label, key] of [["진입 근거", "entry_reason"], ["청산 이유", "exit_reason"], ["감정", "emotion"], ["교훈", "lesson"]]) {
            if (t[key]) detail.push(`- ${label}: ${t[key]}`);
          }
          const charts = (t.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
          for (const cp of charts) {
            const rel = cp.startsWith("http") || cp.startsWith("../") ? cp : `../../../${cp}`;
            detail.push("", `![${t.name || t.symbol} 차트](${rel})`);
          }
          if (detail.length > 1) lines.push(...detail, "");
        }
      }
      const rNotes = notesByRoom.get(r);
      if (rNotes?.length) {
        lines.push("**교훈**", "", ...rNotes.map((n) => `- ${n}`), "");
      }
    }
    await this.storage.writeText(dayPath("journal", date, "md"), lines.join("\n"), `chore(journal): render ${date}`);
  }

  async roomCounts(month = null) {
    const counts = { all: 0 };
    for (const t of await this.trades()) {
      if (month && !t.trade_date.startsWith(month)) continue;
      const r = tradeRoom(t);
      counts[r] = (counts[r] || 0) + 1;
      counts.all += 1;
    }
    return counts;
  }

  async stats(month = null, room = "all") {
    const rows = (await this.trades()).filter(
      (t) => (!month || t.trade_date.startsWith(month)) && inRoom(t, room)
    );
    const pnls = rows.map((t) => num(t.pnl)).filter((v) => v !== null);
    const wins = pnls.filter((p) => p > 0);
    const losses = pnls.filter((p) => p < 0);
    const rates = rows.map((t) => num(t.pnl_pct)).filter((v) => v !== null);

    // 손익 금액이 없어도 수익률%가 있으면 승패 집계에 활용하는 보조 지표
    const outcomes = rows
      .map((t) => (num(t.pnl) !== null ? num(t.pnl) : num(t.pnl_pct)))
      .filter((v) => v !== null);
    const outcomeWins = outcomes.filter((v) => v > 0);

    const mistakeMap = new Map();
    const byCat = new Map();
    for (const t of rows) {
      for (const m of (t.mistakes || "").split(";").map((x) => x.trim()).filter(Boolean)) {
        mistakeMap.set(m, (mistakeMap.get(m) || 0) + 1);
      }
      const cat = ROOMS[tradeRoom(t)] || "미분류";
      if (!byCat.has(cat)) byCat.set(cat, { count: 0, pnl: 0 });
      const c = byCat.get(cat);
      c.count += 1;
      c.pnl += num(t.pnl) || 0;
    }

    const plan = rows.filter((t) => t.followed_plan === "Y" || t.followed_plan === "N");
    const planY = plan.filter((t) => t.followed_plan === "Y");
    const planN = plan.filter((t) => t.followed_plan === "N");
    const winRateOf = (arr) => {
      const vals = arr.map((t) => (num(t.pnl) !== null ? num(t.pnl) : num(t.pnl_pct))).filter((v) => v !== null);
      return vals.length ? Number(((vals.filter((v) => v > 0).length / vals.length) * 100).toFixed(1)) : null;
    };

    const sum = (arr) => arr.reduce((a, b) => a + b, 0);
    const totalWin = sum(wins);
    const totalLoss = sum(losses);

    return {
      period: month || "전체",
      room: room || "all",
      trades: rows.length,
      win_rate: pnls.length
        ? Number(((wins.length / pnls.length) * 100).toFixed(1))
        : outcomes.length
          ? Number(((outcomeWins.length / outcomes.length) * 100).toFixed(1))
          : null,
      total_pnl: Number(sum(pnls).toFixed(2)),
      avg_return_pct: rates.length ? Number((sum(rates) / rates.length).toFixed(2)) : null,
      avg_win: wins.length ? Number((totalWin / wins.length).toFixed(2)) : null,
      avg_loss: losses.length ? Number((totalLoss / losses.length).toFixed(2)) : null,
      profit_factor: losses.length ? Number((totalWin / -totalLoss).toFixed(2)) : null,
      plan_adherence: plan.length ? Number(((planY.length / plan.length) * 100).toFixed(1)) : null,
      plan_y_win_rate: winRateOf(planY),
      plan_n_win_rate: winRateOf(planN),
      plan_y_count: planY.length,
      plan_n_count: planN.length,
      top_mistakes: [...mistakeMap.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5),
      by_category: [...byCat.entries()].map(([category, v]) => ({
        category,
        count: v.count,
        pnl: Number(v.pnl.toFixed(2)),
      })),
    };
  }

  async exportCsv() {
    const rows = await this.trades();
    return stringifyCsvTable(TRADE_FIELDS, rows, true);
  }
}
