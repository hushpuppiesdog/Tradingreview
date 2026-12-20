import assert from "node:assert/strict";
import test from "node:test";

import { guessAssetClass, guessStyle, roomFor } from "../web/js/classify.js";
import { matchRoundTrips, parseExecutionCsv } from "../web/js/csv-import.js";
import { Repository } from "../web/js/repository.js";
import { RuleCoach, parseTradeMessage } from "../web/js/rule-coach.js";

class MemoryStorage {
  constructor() {
    this.files = new Map();
  }
  async readText(path) {
    return this.files.has(path) ? this.files.get(path) : null;
  }
  async writeText(path, text) {
    this.files.set(path, text);
  }
  async readDataUrl(path) {
    return this.files.has(path) ? this.files.get(path) : null;
  }
  async writeDataUrl(path, dataUrl) {
    this.files.set(path, dataUrl);
  }
  location() {
    return "memory";
  }
}

test("classify asset classes and rooms", () => {
  assert.equal(guessAssetClass("005930", "삼성전자"), "kr_stock");
  assert.equal(guessAssetClass("NVDA"), "us_stock");
  assert.equal(guessAssetClass("BTCUSDT", "", "바이낸스"), "crypto_spot");
  assert.equal(guessAssetClass("BTCUSDT", "", "바이낸스 선물"), "crypto_futures");
  assert.equal(guessAssetClass("NQZ5"), "overseas_futures");
  assert.equal(guessAssetClass("SPXW 5900C"), "options_0dte");
  assert.equal(guessStyle("", "2026-12-01", "2026-12-07"), "swing");
  assert.equal(roomFor("us_stock", "day"), "us_stock.day");
});

test("parse execution CSV and FIFO round-trip matching", () => {
  const csv = [
    "체결일시,종목코드,종목명,매매구분,체결가,체결수량,수수료",
    "2026-12-07 09:05:00,005930,삼성전자,매수,72000,100,1000",
    "2026-12-07 10:15:00,005930,삼성전자,매도,74500,100,1000",
  ].join("\n");
  const execs = parseExecutionCsv(csv, "csv-키움", "키움");
  assert.equal(execs.length, 2);
  const { trades, openPositions } = matchRoundTrips(execs);
  assert.equal(openPositions, 0);
  assert.equal(trades.length, 1);
  assert.equal(trades[0].pnl, 248000);
  assert.equal(trades[0].side, "long");
});

test("RuleCoach + Repository end-to-end flow without AI", async () => {
  const storage = new MemoryStorage();
  const repo = new Repository(storage);
  const coach = new RuleCoach(repo);

  const parsed = parseTradeMessage("삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수 등급 A", "2026-12-07", "all");
  assert.equal(parsed.name, "삼성전자");
  assert.equal(parsed.asset_class, "kr_stock");
  assert.equal(parsed.grade, "A");

  const r1 = await coach.respond("2026-12-07", "all", [
    { role: "user", content: "NVDA 롱 130 136.5 10주 근거: 돌파 원칙 준수" },
  ]);
  assert.equal(r1.trades.length, 1);
  assert.equal(r1.room, "us_stock.day");
  const saved = await repo.upsertTrade(r1.trades[0], "all");
  assert.equal(saved.pnl, "65");

  const r2 = await coach.respond("2026-12-07", "all", [
    { role: "user", content: "BTC 숏 -2.5% 손절지연 원칙 위반" },
  ]);
  assert.equal(r2.room, "crypto_futures");
  await repo.upsertTrade(r2.trades[0], "all");

  const st = await repo.stats("2026-12", "all");
  assert.equal(st.trades, 2);
  assert.equal(st.plan_adherence, 50);
  assert.equal(st.plan_y_win_rate, 100);
  assert.equal(st.plan_n_win_rate, 0);

  const rStats = await coach.respond("2026-12-07", "all", [{ role: "user", content: "/통계" }]);
  assert.match(rStats.reply, /통계 요약/);
  assert.match(rStats.reply, /원칙 효과/);

  assert.ok(storage.files.has("ledger/trades.csv"));
  assert.ok(storage.files.has("journal/2026/12/2026-12-07.md"));

  // 차트 사진 저장 및 일지 마크다운 자동 임베드 검증
  const chartPath = await repo.saveChartImage("2026-12-07", "NVDA_manual", "data:image/png;base64,iVBORw0KGgo=");
  assert.match(chartPath, /^charts\/2026\/12\/NVDA_manual_/);
  await repo.upsertTrade({ id: saved.id, chart_path: chartPath }, "all");
  const journal = storage.files.get("journal/2026/12/2026-12-07.md");
  assert.ok(journal.includes(`../../../${chartPath}`));
  assert.equal(await repo.loadChartDataUrl(chartPath), "data:image/png;base64,iVBORw0KGgo=");
});

test("Repository.restoreTrade undoes a delete with identical fields", async () => {
  const repo = new Repository(new MemoryStorage());
  const t = await repo.upsertTrade({
    trade_date: "2026-12-20", symbol: "005930", name: "삼성전자", side: "long",
    entry_price: 72000, exit_price: 74500, qty: 100, lesson: "돌파 원칙",
  });
  const snapshot = { ...t };
  assert.equal(await repo.deleteTrade(t.id), true);
  assert.equal((await repo.trades()).length, 0);

  const restored = await repo.restoreTrade(snapshot);
  assert.equal(restored.id, t.id);
  const list = await repo.trades();
  assert.equal(list.length, 1);
  assert.deepEqual({ ...list[0] }, snapshot);
  assert.match(await repo.storage.readText("ledger/trades.csv"), /삼성전자/);

  // 이미 존재하는 id는 중복 복구하지 않는다
  assert.equal(await repo.restoreTrade(snapshot), null);
  assert.equal((await repo.trades()).length, 1);
});
