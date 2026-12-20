import { ROOMS, inRoom, tradeRoom } from "./classify.js";
import { compressImageToDataUrl, renderCryptoAutoChartDataUrl } from "./chart-canvas.js";
import { parseExecutionCsv } from "./csv-import.js";
import {
  GitHubRepoStorage, LocalBrowserStorage, Repository, nowIsoLocal, num, todayStr,
} from "./repository.js";
import { RuleCoach, STANDARD_MISTAKES, buildTradeFeedback } from "./rule-coach.js";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtNum = (n) => (n === null || n === undefined || n === "") ? "-" : Number(n).toLocaleString("ko-KR", { maximumFractionDigits: 2 });
const fmtPct = (n) => (n === null || n === undefined || n === "") ? "-" : `${n}%`;
const signCls = (n) => (Number(n) > 0 ? "up" : Number(n) < 0 ? "down" : "");

const GH_CFG_KEY = "tr_v2_gh_config";
const ROOM_KEY = "tr_v2_room";
const SOURCE_KEY = "tr_v2_imp_source";
const PTAB_KEY = "tr_v2_panel_tab";

let storage = new LocalBrowserStorage();
let repo = new Repository(storage);
let coach = new RuleCoach(repo);

let today = todayStr();
let room = localStorage.getItem(ROOM_KEY) || "all";
if (!ROOMS[room]) room = "all";
let scope = "month";
let busy = false;
let dayTradeMap = new Map();
let pendingAttachments = []; // [{ dataUrl, name }]

/* ---------- 토스트 알림 (alert 대체) ---------- */
function toast(message, { type = "", action = null, timeout = 4000 } = {}) {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast${type ? ` ${type}` : ""}`;
  el.setAttribute("role", type === "error" ? "alert" : "status");
  const msg = document.createElement("span");
  msg.textContent = message;
  el.appendChild(msg);
  const close = () => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 200);
  };
  if (action) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = action.label;
    b.addEventListener("click", async () => {
      b.disabled = true;
      close();
      await action.run();
    });
    el.appendChild(b);
  }
  box.appendChild(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  setTimeout(close, timeout);
}

/* ---------- 우측 패널 탭 ---------- */
function setPanelTab(name) {
  if (!document.querySelector(`.ppane[data-pane="${name}"]`)) name = "day";
  document.querySelectorAll(".ptab").forEach((b) => {
    const on = b.dataset.ptab === name;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", String(on));
  });
  document.querySelectorAll(".ppane").forEach((p) => { p.hidden = p.dataset.pane !== name; });
  localStorage.setItem(PTAB_KEY, name);
}

/* ---------- 날짜 이동 ---------- */
function shiftDate(days) {
  const cur = $("#date").value || today;
  const [y, m, d] = cur.split("-").map(Number);
  const dt = new Date(y, m - 1, d + days);
  const pad = (n) => String(n).padStart(2, "0");
  $("#date").value = `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`;
  refreshAll();
}

function closeTopOverlay() {
  if ($("#imgLightbox").classList.contains("open")) {
    $("#imgLightbox").classList.remove("open");
    return true;
  }
  const open = [...document.querySelectorAll(".modal-backdrop.open")].pop();
  if (open) {
    open.classList.remove("open");
    return true;
  }
  if ($("#panel").classList.contains("open")) {
    $("#panel").classList.remove("open");
    return true;
  }
  return false;
}

function openLightbox(src) {
  if (!src) return;
  $("#lightboxImg").src = src;
  $("#imgLightbox").classList.add("open");
}

function renderPendingAttachments() {
  const bar = $("#attachPreview");
  if (!pendingAttachments.length) {
    bar.classList.remove("has");
    bar.innerHTML = "";
    return;
  }
  bar.classList.add("has");
  bar.innerHTML = pendingAttachments.map((a, idx) =>
    `<div class="attach-item"><img src="${a.dataUrl}" alt="${esc(a.name)}"><button type="button" data-rm-att="${idx}" title="제거">×</button></div>`
  ).join("");
}

async function queueImageFiles(fileList) {
  for (const file of fileList) {
    if (!file || !file.type?.startsWith("image/")) continue;
    const dataUrl = await compressImageToDataUrl(file);
    pendingAttachments.push({ dataUrl, name: file.name || "chart.png" });
  }
  renderPendingAttachments();
}

function hydrateChartThumbs(container) {
  container.querySelectorAll("img[data-chart-path]").forEach(async (img) => {
    const p = img.dataset.chartPath;
    const url = await repo.loadChartDataUrl(p);
    if (url) {
      img.src = url;
    } else {
      img.alt = `차트 로드 대기 (${p})`;
    }
  });
}

function loadGhConfig() {
  try {
    return JSON.parse(localStorage.getItem(GH_CFG_KEY) || "null");
  } catch {
    return null;
  }
}

function initStorageFromConfig() {
  const cfg = loadGhConfig();
  if (cfg && cfg.owner && cfg.repo && cfg.token) {
    storage = new GitHubRepoStorage(cfg);
    repo = new Repository(storage);
    coach = new RuleCoach(repo);
    $("#syncDot").className = "dot ok";
    $("#syncLabel").textContent = `${cfg.owner}/${cfg.repo}`;
  } else {
    storage = new LocalBrowserStorage();
    repo = new Repository(storage);
    coach = new RuleCoach(repo);
    $("#syncDot").className = "dot";
    $("#syncLabel").textContent = "로컬 모드 (GitHub 연결)";
  }
  $("#foot").textContent = `저장 위치: ${storage.location()} · 코치: Zero-AI 규칙 엔진`;
}

function scrollEnd() {
  const log = $("#log");
  log.scrollTop = log.scrollHeight;
}

function bubble(role, text, ts = "", badge = "", attachments = []) {
  const d = document.createElement("div");
  d.className = `msg ${role}`;
  if (badge) {
    const b = document.createElement("span");
    b.className = "badge";
    b.textContent = badge;
    d.appendChild(b);
  }
  if (text) d.appendChild(document.createTextNode(text));
  if (attachments && attachments.length) {
    const box = document.createElement("div");
    box.className = "msg-charts";
    for (const att of attachments) {
      const img = document.createElement("img");
      img.className = "chart-thumb";
      img.alt = "첨부 차트";
      if (att.startsWith("data:") || att.startsWith("http")) {
        img.src = att;
      } else {
        img.dataset.chartPath = att;
      }
      box.appendChild(img);
    }
    d.appendChild(box);
  }
  if (ts) {
    const s = document.createElement("span");
    s.className = "ts";
    s.textContent = ts.slice(11, 16);
    d.appendChild(s);
  }
  $("#log").appendChild(d);
  hydrateChartThumbs(d);
}

function savedNote(saved, deleted) {
  const parts = [];
  for (const t of saved) {
    const move = room !== "all" && tradeRoom(t) !== room ? ` → ${ROOMS[tradeRoom(t)]}` : "";
    parts.push(`${t.name || t.symbol}${t.pnl_pct ? ` (${t.pnl_pct}%)` : ""}${move}`);
  }
  if (parts.length) {
    const d = document.createElement("div");
    d.className = "saved";
    d.textContent = `💾 원장 반영: ${parts.join(", ")}`;
    $("#log").appendChild(d);
  }
  if (deleted.length) {
    const d = document.createElement("div");
    d.className = "saved";
    d.textContent = `🗑 삭제됨: ${deleted.join(", ")}`;
    $("#log").appendChild(d);
  }
}

async function loadRooms() {
  const month = ($("#date").value || today).slice(0, 7);
  const counts = await repo.roomCounts(month);
  const item = (id) => {
    const label = ROOMS[id];
    const cnt = counts[id] || 0;
    return `<button class="room${id === room ? " on" : ""}" data-room="${id}" type="button"><span>${esc(label)}</span><span class="cnt">${cnt || ""}</span></button>`;
  };
  const stockKr = ["kr_stock.day", "kr_stock.swing", "kr_stock.long"].map(item).join("");
  const stockUs = ["us_stock.day", "us_stock.swing", "us_stock.long"].map(item).join("");
  const other = ["crypto_spot", "crypto_futures", "overseas_futures", "options_0dte"].map(item).join("");

  $("#rooms").innerHTML = item("all")
    + '<div class="group">국내주식</div>' + stockKr
    + '<div class="group">미국주식</div>' + stockUs
    + '<div class="group">코인 · 선물 · 옵션</div>' + other;
  $("#chips").innerHTML = Object.keys(ROOMS).map(item).join("");
  $("#roomTitle").textContent = ROOMS[room] || "매매 복기";
}

function renderDay(trades, notes) {
  $("#dayTitle").textContent = `${$("#date").value} 매매 (${trades.length})`;
  $("#dayCnt").textContent = trades.length ? String(trades.length) : "";
  dayTradeMap = new Map(trades.map((t) => [t.id, t]));
  $("#trades").innerHTML = trades.length
    ? trades.map((t) => {
        const pnl = t.pnl ? fmtNum(t.pnl) : t.pnl_pct ? `${t.pnl_pct}%` : "";
        const meta = [
          room === "all" ? ROOMS[tradeRoom(t)] : "",
          t.side === "short" ? "숏" : "롱",
          t.setup,
          t.followed_plan ? `원칙:${t.followed_plan}` : "",
          t.grade ? `등급:${t.grade}` : "",
        ].filter(Boolean).join(" · ");
        const tags = (t.mistakes || "").split(";").filter(Boolean).map((m) => `<span class="tag">${esc(m)}</span>`).join("");
        const charts = (t.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
        const chartHtml = charts.length
          ? `<div class="trade-charts">${charts.map((cp) => `<img class="chart-thumb" data-chart-path="${esc(cp)}" alt="차트">`).join("")}</div>`
          : "";
        const canAuto = t.asset_class === "crypto_spot" || t.asset_class === "crypto_futures";
        return `<div class="trade">
          <div class="top">
            <span>${esc(t.name || t.symbol || "(종목 미정)")}</span>
            <span class="${signCls(t.pnl || t.pnl_pct)}">${esc(pnl)}</span>
          </div>
          <div class="sub">${esc(meta)}</div>
          ${tags}
          ${chartHtml}
          <div class="actions">
            <button class="btn sm" data-edit="${esc(t.id)}" type="button">복기/수정</button>
            ${canAuto ? `<button class="btn sm" data-autochart="${esc(t.id)}" type="button">📈 자동 차트</button>` : ""}
            <button class="btn sm" data-del="${esc(t.id)}" type="button">삭제</button>
          </div>
        </div>`;
      }).join("")
    : '<div class="sub">기록된 매매가 없습니다.</div>';
  hydrateChartThumbs($("#trades"));

  $("#notes").innerHTML = notes.length
    ? notes.map((n) => `<li>${esc(n.text)}</li>`).join("")
    : '<li class="sub" style="list-style:none">없음</li>';
}

async function loadDay() {
  const d = $("#date").value || today;
  const chat = await repo.chat(d);
  const allTrades = await repo.trades();
  const show = (r) => room === "all" || r === room;
  const msgs = chat.messages.filter((m) => show(m.room));
  const notes = chat.notes.filter((n) => show(n.room));
  const dayTrades = allTrades.filter((t) => t.trade_date === d && inRoom(t, room));
  const allDayIdx = Object.fromEntries(allTrades.filter((t) => t.trade_date === d).map((t) => [t.id, t]));

  const log = $("#log");
  log.innerHTML = "";
  if (!msgs.length) {
    const label = room === "all" ? "아무 매매나 편하게 적어 주세요" : `[${ROOMS[room]}] 매매를 이야기해 주세요`;
    log.innerHTML = `<div class="empty">
      <b>${esc(label)}</b><br><br>
      외부 AI API 없이 브라우저에서 즉시 분류·손익 계산·복기 질문까지 동작합니다.<br>
      <code>삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수</code><br>
      <code>BTC 숏 -2.5% 손절지연 감정: 조급</code>
    </div>`;
  } else {
    for (const m of msgs) {
      const badge = room === "all" && m.room && m.room !== "all" ? (ROOMS[m.room] || "") : "";
      bubble(m.role, m.content, m.ts, badge, m.attachments || []);
      if (m.saved_trade_ids?.length || m.deleted_trade_ids?.length) {
        savedNote((m.saved_trade_ids || []).map((id) => allDayIdx[id]).filter(Boolean), m.deleted_trade_ids || []);
      }
    }
  }
  renderDay(dayTrades, notes);
  scrollEnd();
}

async function loadStats() {
  const month = ($("#date").value || today).slice(0, 7);
  const s = await repo.stats(scope === "month" ? month : null, room);
  $("#statTitle").textContent = `${ROOMS[room]} 통계`;
  const k = (l, v, c = "") => `<div class="kpi"><small>${l}</small><b class="${c}">${v}</b></div>`;
  const isMoney = room !== "all";
  $("#kpis").innerHTML =
    k("매매 수", s.trades)
    + k("승률", fmtPct(s.win_rate))
    + k("평균 수익률", fmtPct(s.avg_return_pct), signCls(s.avg_return_pct))
    + k("원칙 준수율", fmtPct(s.plan_adherence))
    + (isMoney
      ? k("실현 손익", fmtNum(s.total_pnl), signCls(s.total_pnl))
        + k("손익비(PF)", s.profit_factor ?? "-")
        + k("평균 수익", fmtNum(s.avg_win), "up")
        + k("평균 손실", fmtNum(s.avg_loss), "down")
      : "");

  if (s.plan_y_count || s.plan_n_count) {
    const yWr = s.plan_y_win_rate ?? 0;
    const nWr = s.plan_n_win_rate ?? 0;
    $("#planCompare").innerHTML = `<div class="plan-compare">
      <strong>원칙 준수 효과 (승률 비교)</strong>
      <div class="bar-row"><span class="sub" style="width:68px">준수(${s.plan_y_count})</span><div class="bar-track"><div class="bar-fill" style="width:${yWr}%"></div></div><span>${s.plan_y_win_rate ?? "-"}%</span></div>
      <div class="bar-row"><span class="sub" style="width:68px">위반(${s.plan_n_count})</span><div class="bar-track"><div class="bar-fill bad" style="width:${nWr}%"></div></div><span>${s.plan_n_win_rate ?? "-"}%</span></div>
    </div>`;
  } else {
    $("#planCompare").innerHTML = "";
  }

  $("#catBox").style.display = room === "all" ? "" : "none";
  $("#cats").innerHTML = s.by_category.length
    ? s.by_category.map((c) => `<div class="cat"><span>${esc(c.category)}</span><span>${c.count}건 · <span class="${signCls(c.pnl)}">${fmtNum(c.pnl)}</span></span></div>`).join("")
    : '<div class="sub">없음</div>';

  $("#mistakes").innerHTML = s.top_mistakes.length
    ? s.top_mistakes.map(([m, c]) => `<span class="tag">${esc(m)} ${c}</span>`).join("")
    : '<div class="sub">없음</div>';
}

async function refreshAll() {
  await Promise.all([loadRooms(), loadDay(), loadStats()]);
}

async function send(text) {
  if (busy) return;
  const attached = [...pendingAttachments];
  if (!text && !attached.length) return;
  busy = true;
  $("#send").disabled = true;
  pendingAttachments = [];
  renderPendingAttachments();

  const d = $("#date").value || today;
  if ($("#log").querySelector(".empty")) $("#log").innerHTML = "";
  bubble("user", text || "(차트 사진 첨부)", nowIsoLocal(), "", attached.map((a) => a.dataUrl));
  scrollEnd();

  try {
    const chat = await repo.chat(d);
    const savedChartPaths = [];
    for (let i = 0; i < attached.length; i++) {
      const p = await repo.saveChartImage(d, `manual_${i + 1}`, attached[i].dataUrl);
      savedChartPaths.push(p);
    }

    let res;
    if (text) {
      const userMsgTmp = { role: "user", content: text, ts: nowIsoLocal(), room };
      const history = chat.messages.filter((m) => room === "all" || m.room === room).concat([userMsgTmp]);
      res = await coach.respond(d, room, history);
    } else {
      res = { reply: "", room, trades: [], delete_trade_ids: [], notes: [] };
    }

    const saved = [];
    for (let i = 0; i < res.trades.length; i++) {
      const clean = Object.fromEntries(Object.entries(res.trades[i]).filter(([, v]) => v !== null && v !== undefined));
      clean.trade_date = clean.trade_date || d;
      if (i === 0 && savedChartPaths.length) {
        const prevTrade = clean.id ? (await repo.trades()).find((x) => x.id === clean.id) : null;
        const oldPaths = (prevTrade?.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
        clean.chart_path = [...new Set([...oldPaths, ...savedChartPaths])].join(";");
      }
      saved.push(await repo.upsertTrade(clean, room));
    }

    // 텍스트 없이(또는 일반 코멘트와 함께) 차트 사진만 올린 경우 오늘 최신 매매에 자동 연결
    if (!saved.length && savedChartPaths.length) {
      const dayList = (await repo.trades()).filter((t) => t.trade_date === d && inRoom(t, room));
      const latest = dayList[dayList.length - 1];
      if (latest) {
        const oldPaths = (latest.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
        const merged = [...new Set([...oldPaths, ...savedChartPaths])].join(";");
        saved.push(await repo.upsertTrade({ id: latest.id, chart_path: merged }, room));
        if (!res.reply) {
          res.reply = `차트 사진 ${savedChartPaths.length}장을 [${latest.name || latest.symbol}] 매매와 ${d} 복기 일지에 연결했습니다.`;
        }
      } else if (!res.reply) {
        res.reply = `차트 사진 ${savedChartPaths.length}장을 charts/ 폴더에 저장했습니다. 종목과 진입·청산가를 함께 적어 주시면 원장에 자동 연결됩니다.`;
      }
    }

    const deleted = [];
    for (const id of res.delete_trade_ids) {
      if (await repo.deleteTrade(id)) deleted.push(id);
    }

    let turnRoom = room;
    if (room === "all") {
      turnRoom = saved.length ? tradeRoom(saved[0]) : res.room;
      if (!ROOMS[turnRoom]) turnRoom = "all";
    }
    const userMsg = {
      role: "user",
      content: text || "(차트 사진 첨부)",
      ts: nowIsoLocal(),
      room: turnRoom,
      ...(savedChartPaths.length ? { attachments: savedChartPaths } : {}),
    };
    const known = new Set(chat.notes.map((n) => n.text));
    for (const n of res.notes) {
      if (n && !known.has(n)) chat.notes.push({ room: turnRoom, text: n });
    }
    chat.messages.push(userMsg, {
      role: "assistant",
      content: res.reply,
      room: turnRoom,
      ts: nowIsoLocal(),
      saved_trade_ids: saved.map((t) => t.id),
      deleted_trade_ids: deleted,
    });
    await repo.saveChat(chat);

    if (room === "all" && turnRoom !== "all") {
      const b = document.createElement("span");
      b.className = "badge";
      b.textContent = ROOMS[turnRoom];
      [...$("#log").querySelectorAll(".msg.user")].pop()?.prepend(b);
    }
    bubble("assistant", res.reply, nowIsoLocal());
    savedNote(saved, deleted);
    await Promise.all([loadRooms(), loadStats()]);
    const dayTrades = (await repo.trades()).filter((t) => t.trade_date === d && inRoom(t, room));
    const dayNotes = chat.notes.filter((n) => room === "all" || n.room === room);
    renderDay(dayTrades, dayNotes);
  } catch (e) {
    const err = document.createElement("div");
    err.className = "saved";
    err.textContent = `⚠ 저장 오류: ${e.message}`;
    $("#log").appendChild(err);
  } finally {
    busy = false;
    $("#send").disabled = false;
    scrollEnd();
    $("#input").focus();
  }
}

/* ---------- 빠른 입력 / 복기 수정 모달 ---------- */
function initMistakeChips() {
  $("#tfMistakes").innerHTML = Object.keys(STANDARD_MISTAKES)
    .map((m) => `<span class="chip-check" data-mistake="${esc(m)}">${esc(m)}</span>`)
    .join("");
}

function openTradeModal(trade = null) {
  $("#tradeModalTitle").textContent = trade ? `매매 복기 · 수정 (${trade.id})` : "빠른 매매 입력 · 복기";
  $("#tfId").value = trade?.id || "";
  $("#tfDate").value = trade?.trade_date || $("#date").value || today;
  $("#tfEntryDate").value = trade?.entry_date || "";
  $("#tfSymbol").value = trade?.symbol || "";
  $("#tfName").value = trade?.name || "";
  $("#tfSide").value = trade?.side || "long";
  $("#tfMarket").value = trade?.market || "";
  $("#tfAsset").value = trade?.asset_class || "";
  $("#tfStyle").value = trade?.style || "";
  $("#tfEntry").value = trade?.entry_price || "";
  $("#tfExit").value = trade?.exit_price || "";
  $("#tfQty").value = trade?.quantity || "";
  $("#tfFees").value = trade?.fees || "";
  $("#tfPnl").value = trade?.pnl || "";
  $("#tfPnlPct").value = trade?.pnl_pct || "";
  $("#tfSetup").value = trade?.setup || "";
  $("#tfEmotion").value = trade?.emotion || "";
  $("#tfEntryReason").value = trade?.entry_reason || "";
  $("#tfExitReason").value = trade?.exit_reason || "";
  $("#tfLesson").value = trade?.lesson || "";
  $("#tfChartFile").value = "";
  $("#tfChartHint").textContent = trade?.chart_path
    ? `현재 연결된 차트: ${trade.chart_path}`
    : "첨부한 차트는 charts/YYYY/MM/ 에 저장되고 일지(.md)에 자동 삽입됩니다.";

  const mSet = new Set((trade?.mistakes || "").split(";").map((s) => s.trim()).filter(Boolean));
  $("#tfMistakes").querySelectorAll(".chip-check").forEach((el) => {
    el.classList.toggle("on", mSet.has(el.dataset.mistake));
  });
  $("#tfPlanGroup").querySelectorAll(".chip-check").forEach((el) => {
    el.classList.toggle("on", trade?.followed_plan === el.dataset.plan);
  });
  $("#tfGradeGroup").querySelectorAll(".chip-check").forEach((el) => {
    el.classList.toggle("on", trade?.grade === el.dataset.grade);
  });
  updateTradePreview();
  $("#tradeModal").classList.add("open");
}

function updateTradePreview() {
  const e = num($("#tfEntry").value);
  const x = num($("#tfExit").value);
  const q = num($("#tfQty").value);
  const fee = num($("#tfFees").value) || 0;
  const dir = $("#tfSide").value === "short" ? -1 : 1;
  if (e && x) {
    const pct = (((x - e) / e) * 100 * dir).toFixed(2);
    const pnl = q ? ((x - e) * q * dir - fee).toFixed(2) : null;
    $("#tfPreview").textContent = `예상 수익률: ${Number(pct) > 0 ? "+" : ""}${pct}%${pnl !== null ? ` · 예상 손익: ${fmtNum(pnl)}` : ""}`;
  } else {
    $("#tfPreview").textContent = "진입가·청산가를 입력하면 수익률과 손익이 자동 계산됩니다.";
  }
}

$("#tradeForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const id = $("#tfId").value.trim();
  const sym = $("#tfSymbol").value.trim();
  const name = $("#tfName").value.trim();
  if (!sym && !name) return toast("종목코드 또는 종목명을 입력해 주세요.", { type: "error" });

  const mistakes = [...$("#tfMistakes").querySelectorAll(".chip-check.on")].map((el) => el.dataset.mistake);
  const planEl = $("#tfPlanGroup .chip-check.on");
  const gradeEl = $("#tfGradeGroup .chip-check.on");
  const data = {
    ...(id ? { id } : {}),
    trade_date: $("#tfDate").value || $("#date").value || today,
    entry_date: $("#tfEntryDate").value,
    symbol: sym,
    name,
    side: $("#tfSide").value,
    market: $("#tfMarket").value.trim(),
    asset_class: $("#tfAsset").value,
    style: $("#tfStyle").value,
    entry_price: $("#tfEntry").value,
    exit_price: $("#tfExit").value,
    quantity: $("#tfQty").value,
    fees: $("#tfFees").value,
    pnl: $("#tfPnl").value,
    pnl_pct: $("#tfPnlPct").value,
    setup: $("#tfSetup").value.trim(),
    emotion: $("#tfEmotion").value.trim(),
    entry_reason: $("#tfEntryReason").value.trim(),
    exit_reason: $("#tfExitReason").value.trim(),
    mistakes,
    followed_plan: planEl ? planEl.dataset.plan === "Y" : undefined,
    grade: gradeEl ? gradeEl.dataset.grade : "",
    lesson: $("#tfLesson").value.trim(),
  };

  try {
    const files = [...($("#tfChartFile").files || [])];
    if (files.length) {
      const existingTrade = id ? (await repo.trades()).find((x) => x.id === id) : null;
      const paths = (existingTrade?.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
      for (const f of files) {
        const dUrl = await compressImageToDataUrl(f);
        const cp = await repo.saveChartImage(data.trade_date, `${sym || name || "trade"}_manual`, dUrl);
        paths.push(cp);
      }
      data.chart_path = [...new Set(paths)].join(";");
    }
    const saved = await repo.upsertTrade(data, room);
    const tRoom = tradeRoom(saved);
    const stats = await repo.stats(null, tRoom);
    const feedback = buildTradeFeedback(saved, stats, !id);
    const chat = await repo.chat(saved.trade_date);
    if (saved.lesson && !chat.notes.some((n) => n.text === saved.lesson)) {
      chat.notes.push({ room: tRoom, text: saved.lesson });
    }
    chat.messages.push({
      role: "assistant",
      content: feedback,
      room: tRoom,
      ts: nowIsoLocal(),
      saved_trade_ids: [saved.id],
      deleted_trade_ids: [],
    });
    await repo.saveChat(chat);
    $("#tradeModal").classList.remove("open");
    $("#date").value = saved.trade_date;
    await refreshAll();
  } catch (e) {
    toast(`저장 실패: ${e.message}`, { type: "error" });
  }
});

/* ---------- GitHub Private 데이터 리포지토리 연결 모달 ---------- */
function openSyncModal() {
  const cfg = loadGhConfig() || {};
  $("#ghOwner").value = cfg.owner || "";
  $("#ghRepo").value = cfg.repo || "";
  $("#ghBranch").value = cfg.branch || "main";
  $("#ghToken").value = cfg.token || "";
  $("#syncStatusBox").innerHTML = "";
  $("#syncModal").classList.add("open");
}

$("#syncForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const cfg = {
    owner: $("#ghOwner").value.trim(),
    repo: $("#ghRepo").value.trim(),
    branch: $("#ghBranch").value.trim() || "main",
    token: $("#ghToken").value.trim(),
  };
  const box = $("#syncStatusBox");
  box.innerHTML = '<div class="alert">GitHub 리포지토리 연결 확인 중…</div>';
  try {
    const gh = new GitHubRepoStorage(cfg);
    const info = await gh.verifyRepo();
    localStorage.setItem(GH_CFG_KEY, JSON.stringify(cfg));
    initStorageFromConfig();
    await refreshAll();
    if (!info.isPrivate) {
      box.innerHTML = `<div class="alert warn">⚠ 연결됨(${esc(info.fullName)}) — 하지만 이 리포지토리는 <strong>Public</strong>입니다! 개인 매매 기록 보호를 위해 별도 <strong>Private</strong> 리포지토리 사용을 강력 권장합니다.</div>`;
    } else {
      box.innerHTML = `<div class="alert ok">✅ Private 리포지토리(<strong>${esc(info.fullName)}</strong>) 연결 및 불러오기 완료!</div>`;
    }
  } catch (e) {
    box.innerHTML = `<div class="alert warn">⚠ 연결 실패: ${esc(e.message)}</div>`;
  }
});

$("#syncPushLocalBtn").addEventListener("click", async () => {
  const cfg = loadGhConfig();
  if (!cfg) return toast("먼저 위 입력칸을 채워 '연결 확인 & 불러오기'를 완료해 주세요.", { type: "error" });
  const box = $("#syncStatusBox");
  box.innerHTML = '<div class="alert">로컬 데이터를 GitHub으로 업로드하는 중…</div>';
  try {
    const local = new LocalBrowserStorage();
    const gh = new GitHubRepoStorage(cfg);
    const paths = local.listPaths();
    if (!paths.length) {
      box.innerHTML = '<div class="alert">업로드할 로컬 데이터가 없습니다.</div>';
      return;
    }
    for (const p of paths) {
      const txt = await local.readText(p);
      if (txt === null) continue;
      if (txt.startsWith("data:image/")) {
        await gh.writeDataUrl(p, txt, `chore(sync): upload ${p}`);
      } else {
        await gh.writeText(p, txt, `chore(sync): upload ${p}`);
      }
    }
    repo.invalidate();
    await refreshAll();
    box.innerHTML = `<div class="alert ok">✅ 로컬 파일 ${paths.length}건을 GitHub(${esc(cfg.owner)}/${esc(cfg.repo)})에 커밋했습니다!</div>`;
  } catch (e) {
    box.innerHTML = `<div class="alert warn">⚠ 업로드 실패: ${esc(e.message)}</div>`;
  }
});

$("#syncDisconnectBtn").addEventListener("click", async () => {
  localStorage.removeItem(GH_CFG_KEY);
  initStorageFromConfig();
  await refreshAll();
  $("#syncModal").classList.remove("open");
  toast("GitHub 연결을 해제했습니다. 이제 이 브라우저(로컬 모드)에 저장됩니다.");
});

/* ---------- CSV 체결 내역 가져오기 ---------- */
$("#impSource").value = localStorage.getItem(SOURCE_KEY) || "";
$("#impBtn").addEventListener("click", async () => {
  const file = $("#impFile").files[0];
  const source = $("#impSource").value.trim();
  if (!source) return ($("#impMsg").textContent = "증권사·거래소 이름을 먼저 적어 주세요.");
  if (!file) return ($("#impMsg").textContent = "CSV 파일을 골라 주세요.");
  localStorage.setItem(SOURCE_KEY, source);

  const buf = await file.arrayBuffer();
  let text = new TextDecoder("utf-8", { fatal: false }).decode(buf);
  if (text.includes("\uFFFD")) text = new TextDecoder("euc-kr").decode(buf);

  $("#impMsg").textContent = "체결 내역 분석 및 저장 중…";
  try {
    const execs = parseExecutionCsv(text, `csv-${source}`, source);
    if (!execs.length) throw new Error("매수/매도 체결 행을 찾지 못했습니다.");
    const r = await repo.ingestExecutions(`csv-${source}`, execs);
    $("#impMsg").textContent =
      `${execs.length}행 읽음 · 새 체결 ${r.new_executions}건 → 새 매매 ${r.added}건, 갱신 ${r.updated}건`
      + (r.open_positions ? `, 보유 중 ${r.open_positions}종목` : "");
    $("#impFile").value = "";
    await refreshAll();
  } catch (e) {
    $("#impMsg").textContent = `⚠ ${e.message}`;
  }
});

/* ---------- 내보내기 / 백업·복원 ---------- */
function downloadFile(name, content, mime) {
  const blob = new Blob([content], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

$("#exportCsvBtn").addEventListener("click", async () => {
  const csv = await repo.exportCsv();
  downloadFile(`trades_${today}.csv`, csv, "text/csv;charset=utf-8");
  toast("trades.csv 파일을 내려받았습니다.", { type: "ok" });
});

$("#exportJsonBtn").addEventListener("click", () => {
  const local = new LocalBrowserStorage();
  const dump = {};
  for (const p of local.listPaths()) dump[p] = localStorage.getItem("tr_v2_file::" + p);
  downloadFile(`tradingreview_backup_${today}.json`, JSON.stringify(dump, null, 2), "application/json");
  toast(`로컬 데이터 ${Object.keys(dump).length}건을 백업 파일로 내려받았습니다.`, { type: "ok" });
});

$("#importJsonBtn").addEventListener("click", () => $("#importJsonFile").click());
$("#importJsonFile").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    const dump = JSON.parse(await f.text());
    for (const [p, v] of Object.entries(dump)) {
      if (typeof v === "string") await storage.writeText(p, v, `chore(restore): ${p}`);
    }
    repo.invalidate();
    await refreshAll();
    toast(`백업 파일 ${Object.keys(dump).length}건을 복원했습니다.`, { type: "ok" });
  } catch (err) {
    toast(`복원 실패: ${err.message}`, { type: "error" });
  }
  e.target.value = "";
});

/* ---------- 공통 이벤트 바인딩 ---------- */
$("#form").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("#input").value.trim();
  if (!text && !pendingAttachments.length) return;
  $("#input").value = "";
  $("#input").style.height = "";
  send(text);
});
$("#attachBtn").addEventListener("click", () => $("#chatImgInput").click());
$("#attachChipBtn").addEventListener("click", () => $("#chatImgInput").click());
$("#chatImgInput").addEventListener("change", async (e) => {
  await queueImageFiles([...(e.target.files || [])]);
  e.target.value = "";
});
$("#attachPreview").addEventListener("click", (e) => {
  const idx = e.target.dataset?.rmAtt;
  if (idx !== undefined) {
    pendingAttachments.splice(Number(idx), 1);
    renderPendingAttachments();
  }
});
$("#input").addEventListener("paste", async (e) => {
  const items = [...(e.clipboardData?.items || [])];
  const imgs = items.filter((it) => it.type.startsWith("image/")).map((it) => it.getAsFile()).filter(Boolean);
  if (imgs.length) {
    e.preventDefault();
    await queueImageFiles(imgs);
  }
});
const chatSection = $(".chat");
chatSection.addEventListener("dragover", (e) => { e.preventDefault(); chatSection.classList.add("drag-over"); });
chatSection.addEventListener("dragleave", () => chatSection.classList.remove("drag-over"));
chatSection.addEventListener("drop", async (e) => {
  e.preventDefault();
  chatSection.classList.remove("drag-over");
  if (e.dataTransfer?.files?.length) await queueImageFiles([...e.dataTransfer.files]);
});
document.addEventListener("click", (e) => {
  if (e.target.classList?.contains("chart-thumb") && e.target.src) {
    openLightbox(e.target.src);
  }
});
$("#imgLightbox").addEventListener("click", () => $("#imgLightbox").classList.remove("open"));
$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#form").requestSubmit();
  }
});
$("#input").addEventListener("input", () => {
  const el = $("#input");
  el.style.height = "";
  el.style.height = el.scrollHeight + "px";
});

$("#date").addEventListener("change", refreshAll);
$("#todayBtn").addEventListener("click", () => { $("#date").value = today; refreshAll(); });
$("#panelBtn").addEventListener("click", () => $("#panel").classList.toggle("open"));
$("#quickAddBtn").addEventListener("click", () => openTradeModal(null));
$("#syncOpenBtn").addEventListener("click", openSyncModal);
$("#syncOpenBtn2").addEventListener("click", openSyncModal);
$("#pullNowBtn").addEventListener("click", async () => {
  repo.invalidate();
  try {
    await refreshAll();
    toast(`${storage.location()}에서 최신 데이터를 불러왔습니다.`, { type: "ok" });
  } catch (e) {
    toast(`동기화 실패: ${e.message}`, { type: "error" });
  }
});
$("#prevDayBtn").addEventListener("click", () => shiftDate(-1));
$("#nextDayBtn").addEventListener("click", () => shiftDate(1));
$("#shortcutBtn").addEventListener("click", () => $("#helpModal").classList.add("open"));
document.querySelectorAll(".ptab").forEach((b) => {
  b.addEventListener("click", () => setPanelTab(b.dataset.ptab));
});

document.addEventListener("keydown", (e) => {
  if (e.isComposing) return;
  if (e.key === "Escape") {
    if (closeTopOverlay()) e.preventDefault();
    return;
  }
  const t = e.target;
  const typing = t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  const modalOpen = !!document.querySelector(".modal-backdrop.open");
  if (e.altKey && !e.ctrlKey && !e.metaKey && !modalOpen) {
    const k = e.key.toLowerCase();
    if (e.key === "ArrowLeft") { e.preventDefault(); shiftDate(-1); }
    else if (e.key === "ArrowRight") { e.preventDefault(); shiftDate(1); }
    else if (k === "n" || k === "ㅜ") { e.preventDefault(); openTradeModal(null); }
    else if (k === "t" || k === "ㅅ") { e.preventDefault(); $("#date").value = today; refreshAll(); }
    return;
  }
  if (typing || modalOpen || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); $("#input").focus(); }
  else if (e.key === "?") { e.preventDefault(); $("#helpModal").classList.add("open"); }
});

for (const el of [$("#rooms"), $("#chips")]) {
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-room]");
    if (!b || busy) return;
    room = b.dataset.room;
    localStorage.setItem(ROOM_KEY, room);
    refreshAll();
  });
}

document.querySelectorAll(".tabs .btn").forEach((b) => {
  b.addEventListener("click", () => {
    scope = b.dataset.scope;
    document.querySelectorAll(".tabs .btn").forEach((x) => x.classList.toggle("on", x === b));
    loadStats();
  });
});

document.querySelectorAll(".qchip").forEach((b) => {
  b.addEventListener("click", () => {
    if (b.dataset.cmd) {
      send(b.dataset.cmd);
    } else if (b.dataset.insert) {
      const inp = $("#input");
      inp.value = (inp.value ? inp.value + " " : "") + b.dataset.insert;
      inp.focus();
    }
  });
});

$("#trades").addEventListener("click", async (e) => {
  const editId = e.target.dataset?.edit;
  if (editId && dayTradeMap.has(editId)) {
    openTradeModal(dayTradeMap.get(editId));
    return;
  }
  const autoId = e.target.dataset?.autochart;
  if (autoId && dayTradeMap.has(autoId)) {
    const btn = e.target;
    const t = dayTradeMap.get(autoId);
    btn.disabled = true;
    btn.textContent = "생성 중…";
    try {
      const dataUrl = await renderCryptoAutoChartDataUrl(t);
      const cp = await repo.saveChartImage(t.trade_date, `${t.id}_${t.symbol || "crypto"}_auto`, dataUrl);
      const oldPaths = (t.chart_path || "").split(";").map((s) => s.trim()).filter(Boolean);
      await repo.upsertTrade({ id: t.id, chart_path: [...new Set([...oldPaths, cp])].join(";") }, room);
      await refreshAll();
    } catch (err) {
      toast(`자동 차트 생성 실패: ${err.message}`, { type: "error" });
      btn.disabled = false;
      btn.textContent = "📈 자동 차트";
    }
    return;
  }
  const delId = e.target.dataset?.del;
  if (delId && dayTradeMap.has(delId)) {
    const removed = { ...dayTradeMap.get(delId) };
    const label = removed.name || removed.symbol || "매매";
    try {
      await repo.deleteTrade(delId);
      await refreshAll();
    } catch (err) {
      toast(`삭제 실패: ${err.message}`, { type: "error" });
      return;
    }
    toast(`[${label}] 매매를 삭제했습니다.`, {
      timeout: 8000,
      action: {
        label: "되돌리기",
        run: async () => {
          try {
            await repo.restoreTrade(removed);
            await refreshAll();
            toast(`[${label}] 매매를 복구했습니다.`, { type: "ok" });
          } catch (err) {
            toast(`복구 실패: ${err.message}`, { type: "error" });
          }
        },
      },
    });
  }
});

$("#tfMistakes").addEventListener("click", (e) => {
  const c = e.target.closest(".chip-check");
  if (c) c.classList.toggle("on");
});
$("#tfPlanGroup").addEventListener("click", (e) => {
  const c = e.target.closest(".chip-check");
  if (!c) return;
  const was = c.classList.contains("on");
  $("#tfPlanGroup").querySelectorAll(".chip-check").forEach((x) => x.classList.remove("on"));
  if (!was) c.classList.add("on");
});
$("#tfGradeGroup").addEventListener("click", (e) => {
  const c = e.target.closest(".chip-check");
  if (!c) return;
  const was = c.classList.contains("on");
  $("#tfGradeGroup").querySelectorAll(".chip-check").forEach((x) => x.classList.remove("on"));
  if (!was) c.classList.add("on");
});
for (const id of ["#tfEntry", "#tfExit", "#tfQty", "#tfFees", "#tfSide"]) {
  $(id).addEventListener("input", updateTradePreview);
}
document.querySelectorAll("[data-close]").forEach((btn) => {
  btn.addEventListener("click", () => $(`#${btn.dataset.close}`).classList.remove("open"));
});
document.querySelectorAll(".modal-backdrop").forEach((bg) => {
  bg.addEventListener("click", (e) => {
    if (e.target === bg) bg.classList.remove("open");
  });
});

/* ---------- 초기화 ---------- */
initMistakeChips();
setPanelTab(localStorage.getItem(PTAB_KEY) || "day");
$("#date").value = today;
initStorageFromConfig();
refreshAll().catch((e) => {
  $("#log").innerHTML = `<div class="empty">초기화 오류: ${esc(e.message)}</div>`;
});
$("#input").focus();
