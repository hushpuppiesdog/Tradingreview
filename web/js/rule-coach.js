/**
 * 브라우저 내 Zero-AI 규칙 기반 복기 코치 (app/rule_coach.py와 동일 로직).
 */
import {
  CRYPTO, FUTURES_ROOTS, ROOMS, guessAssetClass, guessStyle, inRoom, roomDefaults, roomFor, tradeRoom,
} from "./classify.js";
import { num } from "./repository.js";

export const STANDARD_MISTAKES = {
  뇌동매매: ["뇌동매매", "뇌동", "충동매매", "손가락이 먼저"],
  추격매수: ["추격매수", "추격", "불나방", "고점매수", "포모", "fomo", "따라붙"],
  손절지연: ["손절지연", "손절 늦", "손절 못", "손절안", "물림", "존버", "버티다"],
  조기익절: ["조기익절", "일찍 팔", "너무 빨리 익절", "본절", "쫄아서 익절"],
  물타기: ["물타기", "물 탔", "추가매수 실수", "평단 낮추다"],
  과다비중: ["과다비중", "몰빵", "풀매수", "풀시드", "레버리지 과다", "비중 과다", "고배율"],
  계획없는진입: ["계획없는진입", "계획 없", "무계획", "근거 없", "그냥 들어감", "감으로"],
  복수매매: ["복수매매", "복수", "열받아서", "만회하려고", "본전 생각"],
  과매매: ["과매매", "너무 많이 매매", "잦은 매매", "오버트레이딩"],
  뉴스추종: ["뉴스추종", "뉴스 보고", "재료 추격", "찌라시", "리딩"],
};

export const EMOTION_KEYWORDS = [
  "불안", "조급", "욕심", "공포", "두려움", "흥분", "차분", "평온", "냉정",
  "후회", "자신감", "초조", "멘붕", "열받음", "짜증", "기대감", "FOMO",
];

const MARKETS = [
  "키움", "토스", "한투", "한국투자", "미래에셋", "삼성증권", "NH", "KB", "신한", "대신", "유안타", "나무",
  "업비트", "빗썸", "코인원", "바이낸스", "바이비트", "OKX", "비트겟", "IBKR", "웹불", "로빈후드",
];

const ROOM_CRITERIA = {
  "kr_stock.day": "국내 단타는 진입 타이밍과 칼손절 속도가 핵심입니다.",
  "kr_stock.swing": "국내 스윙은 추세 유지 여부와 보유 중 리스크 관리가 핵심입니다.",
  "kr_stock.long": "국내 장투는 최초 투자 논리와 펀더멘털 변화 여부가 핵심입니다.",
  "us_stock.day": "미국 단타는 변동성 구간 손절 기준과 장 초반/후반 리듬이 핵심입니다.",
  "us_stock.swing": "미국 스윙은 실적·거시 이벤트 관리와 손익비 유지가 핵심입니다.",
  "us_stock.long": "미국 장투는 기업 가치 논리와 분할 매수 규율이 핵심입니다.",
  crypto_spot: "코인 현물은 변동성 대비 비중 조절과 분할 익절·손절 원칙이 핵심입니다.",
  crypto_futures: "코인 선물은 레버리지 통제, 청산가 거리, 강제 손절 준수가 생명입니다.",
  overseas_futures: "해외선물은 계약 수(틱 가치) 관리와 일일 손실 한도 준수가 핵심입니다.",
  options_0dte: "0DTE 옵션은 시간가치(세타) 소멸 속도와 최대 손실 고정(비중 제한)이 핵심입니다.",
};

const COMMON_NON_SYMBOLS = new Set([
  "오늘", "어제", "방금", "아까", "매매", "복기", "통계", "승률", "실수", "교훈", "다짐", "메모",
  "진입", "청산", "손절", "익절", "수익", "손실", "계획", "원칙", "감정", "등급", "셋업", "삭제",
  "롱", "숏", "매수", "매도", "공매도", "단타", "스윙", "장투", "스캘핑", "데이", "현물", "선물", "옵션",
  "국내주식", "미국주식", "코인현물", "코인선물", "해외선물", "이번달", "전체", "요약", "도움말",
  "LONG", "SHORT", "BUY", "SELL", "USD", "KRW", "USDT", "PERP", "CALL", "PUT", "DTE", "FOMO", "TP", "SL",
]);

const STATS_RE = /(\/통계|\/요약|\/실수|승률|손익비|원칙\s*준수|통계|자주\s*하는\s*실수|실수\s*패턴|이번\s*달.*어때|성과)/i;
const HELP_RE = /^(\/help|\/도움말|도움말|사용법)$/i;
const UNREVIEWED_RE = /^(\/미복기|미복기|미복기\s*보기)$/i;
const NOTE_PREFIX_RE = /^(?:\/교훈|교훈|다짐|메모)\s*[:：\-]\s*(.+)$/i;

const FIELD_PATTERNS = {
  setup: /(?:셋업|전략|패턴)\s*[:：]\s*([^/\n,;]+)/,
  entry_reason: /(?:진입\s*근거|진입\s*이유|매수\s*근거|근거)\s*[:：]\s*([^/\n]+)/,
  exit_reason: /(?:청산\s*이유|청산\s*근거|매도\s*이유|손절\s*이유|익절\s*이유)\s*[:：]\s*([^/\n]+)/,
  emotion: /(?:감정|심리|기분)\s*[:：]\s*([^/\n,;]+)/,
  lesson: /(?:교훈|배운\s*점|개선점|다짐)\s*[:：]\s*([^/\n]+)/,
  holding: /(?:보유\s*기간|보유)\s*[:：]\s*([^/\n,;]+)/,
};

function cleanNum(raw) {
  const n = Number(String(raw || "").replace(/,/g, "").trim());
  return Number.isFinite(n) ? n : null;
}

function extractAmount(text) {
  const m = text.match(/([+\-])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만\s*원|만원|원|\$|달러|usdt)/i);
  if (m) {
    const sign = m[1] === "-" ? -1 : 1;
    const val = cleanNum(m[2]);
    if (val === null) return null;
    const unit = m[3].toLowerCase().replace(/\s+/g, "");
    return sign * val * (unit === "만원" ? 10000 : 1);
  }
  const m2 = text.match(/(?:손익|수익|손실)\s*[:：]?\s*([+\-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(만\s*원|만원|원|\$|달러|usdt)?/i);
  if (m2) {
    let val = cleanNum(m2[1]);
    if (val === null) return null;
    if (m2[0].includes("손실") && val > 0) val = -val;
    const unit = (m2[2] || "").toLowerCase().replace(/\s+/g, "");
    return unit === "만원" ? val * 10000 : val;
  }
  return null;
}

function extractPricesQty(text) {
  const out = {};
  const mEntry = text.match(/(?:진입가?|매수가?|평단가?)\s*[:：]?\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)/);
  const mExit = text.match(/(?:청산가?|매도가?|익절가?|손절가?)\s*[:：]?\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)/);
  if (mEntry) out.entry_price = cleanNum(mEntry[1]);
  if (mExit) out.exit_price = cleanNum(mExit[1]);

  if (out.entry_price === undefined || out.exit_price === undefined) {
    const mArrow = text.match(/\$?(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:->|→|~|에서)\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)/);
    if (mArrow) {
      if (out.entry_price === undefined) out.entry_price = cleanNum(mArrow[1]);
      if (out.exit_price === undefined) out.exit_price = cleanNum(mArrow[2]);
    }
  }

  const mQty = text.match(/(?:수량\s*[:：]?\s*(\d+(?:,\d{3})*(?:\.\d+)?)|(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:주|계약|개|코인|장|lot|lots))/i);
  if (mQty) out.quantity = cleanNum(mQty[1] || mQty[2]);

  if (out.entry_price === undefined && out.exit_price === undefined) {
    const stripped = text.replace(/\d{4}-\d{2}-\d{2}/g, " ").replace(/[+\-]?\d+(?:\.\d+)?%/g, " ");
    const nums = [...stripped.matchAll(/(?:^|[\s,])(\d+(?:,\d{3})*(?:\.\d+)?)(?=$|[\s,])/g)]
      .map((m) => m[1])
      .filter((n) => !(n.length === 6 && n.startsWith("0")));
    if (nums.length >= 2) {
      out.entry_price = cleanNum(nums[0]);
      out.exit_price = cleanNum(nums[1]);
      if (nums.length >= 3 && out.quantity === undefined) out.quantity = cleanNum(nums[2]);
    }
  }

  const mPct = text.match(/([+\-])\s*(\d+(?:\.\d+)?)\s*%/);
  if (mPct) {
    const v = cleanNum(mPct[2]);
    if (v !== null) out.pnl_pct = (mPct[1] === "-" ? -1 : 1) * v;
  } else {
    const mPct2 = text.match(/(?:수익률|손익률)\s*[:：]?\s*([+\-]?\d+(?:\.\d+)?)\s*%/);
    if (mPct2) out.pnl_pct = cleanNum(mPct2[1]);
  }

  const pnl = extractAmount(text);
  if (pnl !== null) out.pnl = pnl;

  return Object.fromEntries(Object.entries(out).filter(([, v]) => v !== null && v !== undefined));
}

function stripMetaForSymbol(text) {
  let s = text.replace(/(?:등급|grade)\s*[:：]?\s*[ABCDF]\b|\b[ABCDF]\s*등급/gi, " ");
  for (const pat of Object.values(FIELD_PATTERNS)) {
    s = s.replace(pat, " ");
  }
  return s;
}

function extractSymbolAndName(rawText) {
  const text = stripMetaForSymbol(rawText);
  const mOpt = text.match(/\b([A-Z]{2,5}\s*\d{2,5}(?:\.\d+)?\s*[CP])\b/i);
  if (mOpt) {
    const s = mOpt[1].toUpperCase().replace(/\s+/g, " ");
    return [s, s];
  }
  const mKr = text.match(/\b(\d{6})\b/);
  const krCode = mKr ? mKr[1] : "";

  for (const m of text.matchAll(/\b[A-Za-z][A-Za-z0-9.\-]{0,11}\b/g)) {
    const up = m[0].toUpperCase();
    if (COMMON_NON_SYMBOLS.has(up)) continue;
    const base = up.replace(/(USDT|KRW|USD|PERP)$/i, "");
    const root = up.replace(/[FGHJKMNQUVXZ]\d{1,2}$/, "");
    if (CRYPTO.has(base) || CRYPTO.has(up) || FUTURES_ROOTS.has(root) || FUTURES_ROOTS.has(up)) {
      return [up, ""];
    }
  }
  for (const m of text.matchAll(/\b[A-Z]{1,5}(?:\.[A-Z])?\b/g)) {
    if (!COMMON_NON_SYMBOLS.has(m[0])) return [m[0], ""];
  }

  const krSpecial = [...CRYPTO, ...FUTURES_ROOTS].filter((k) => /[가-힣]/.test(k)).sort((a, b) => b.length - a.length);
  for (const kw of krSpecial) {
    if (text.includes(kw)) return [kw, kw];
  }

  const stop = new Set([
    ...COMMON_NON_SYMBOLS, ...MARKETS, ...EMOTION_KEYWORDS,
    "오늘도", "오늘은", "어제는", "종목", "쳤다", "쳤다가", "먹었다", "잃었다", "났다", "들어갔다", "팔았다", "샀다",
    "했다", "했는데", "해서", "하고", "에서", "으로", "까지", "부터", "때문에", "너무", "조금", "많이", "그냥",
  ]);
  const mistakeWords = Object.values(STANDARD_MISTAKES).flat();
  for (const m of text.matchAll(/[가-힣A-Za-z0-9]{2,14}/g)) {
    const clean = m[0].replace(/(은|는|이|가|을|를|에서|으로|로|도|만|와|과)$/, "");
    if (clean.length < 2) continue;
    if (stop.has(clean) || stop.has(clean.toUpperCase())) continue;
    if (mistakeWords.some((k) => k === clean.toLowerCase())) continue;
    if (/^\d+(?:원|만원|주|계약|개|분|시간|일|주일|개월|달|년)?$/.test(clean)) continue;
    if (/[가-힣]/.test(clean)) return [krCode || clean, clean];
  }
  return krCode ? [krCode, ""] : ["", ""];
}

export function parseTradeMessage(text, defaultDate, room) {
  const data = {};
  const mDate = text.match(/\b(20\d{2}-\d{2}-\d{2})\b/);
  if (mDate) data.trade_date = mDate[1];

  const [sym, name] = extractSymbolAndName(text);
  if (sym) data.symbol = sym;
  if (name) data.name = name;

  if (/(?:\bshort\b|숏|공매도|풋\s*매수|매도\s*진입|인버스)/i.test(text)) data.side = "short";
  else if (/(?:\blong\b|롱|매수|콜\s*매수|현물\s*매수)/i.test(text)) data.side = "long";

  Object.assign(data, extractPricesQty(text));

  const low = text.toLowerCase();
  for (const mk of MARKETS) {
    if (low.includes(mk.toLowerCase())) {
      data.market = mk;
      break;
    }
  }
  const mHold = text.match(/(\d+\s*(?:초|분|시간|일|주일|주간|주\s*보유|개월|달|년)|당일|단타|스캘핑|스윙|오버나잇|장투|장기)/);
  if (mHold) data.holding = mHold[1];

  for (const [key, pat] of Object.entries(FIELD_PATTERNS)) {
    const m = text.match(pat);
    if (m) data[key] = m[1].trim();
  }
  if (!data.emotion) {
    const emos = EMOTION_KEYWORDS.filter((e) => low.includes(e.toLowerCase()));
    if (emos.length) data.emotion = [...new Set(emos)].join(", ");
  }

  const mistakes = Object.entries(STANDARD_MISTAKES)
    .filter(([, kws]) => kws.some((k) => low.includes(k)))
    .map(([tag]) => tag);
  if (mistakes.length) data.mistakes = mistakes;

  if (/(원칙\s*준수|계획\s*대로|계획\s*지킴|원칙\s*지킴|원칙대로|plan\s*[:=]\s*y|준수\s*[:=]\s*y|지켰)/i.test(text)) {
    data.followed_plan = true;
  } else if (/(원칙\s*위반|원칙\s*어김|계획\s*무시|계획\s*어김|계획\s*안|원칙\s*안|못\s*지켰|안\s*지켰|plan\s*[:=]\s*n|준수\s*[:=]\s*n)/i.test(text)) {
    data.followed_plan = false;
  }

  const mGrade = text.match(/(?:등급|grade)\s*[:：]?\s*([ABCDF])\b|\b([ABCDF])\s*등급/i);
  if (mGrade) data.grade = (mGrade[1] || mGrade[2]).toUpperCase();

  const [roomAc, roomSt] = roomDefaults(room);
  let ac = guessAssetClass(data.symbol || "", data.name || "", data.market || "", text, true)
    || roomAc
    || guessAssetClass(data.symbol || "", data.name || "", data.market || "", text, false);
  if (ac === "crypto_spot" && data.side === "short") ac = "crypto_futures";
  if (ac) data.asset_class = ac;

  const sameClass = !roomAc || roomAc === ac;
  let st = guessStyle(data.holding || "", data.entry_date || "", data.trade_date || defaultDate);
  if (!st && sameClass && roomSt) st = roomSt;
  if (!st && ac === "options_0dte") st = "day";
  if (st) data.style = st;

  return data;
}

function hasNewTradeSignal(parsed) {
  const hasSubject = Boolean(parsed.symbol || parsed.name);
  const hasFact = ["side", "entry_price", "exit_price", "quantity", "pnl", "pnl_pct"].some(
    (k) => parsed[k] !== undefined && parsed[k] !== null && parsed[k] !== ""
  );
  return hasSubject && hasFact;
}

export function buildTradeFeedback(trade, stats, isNew = true) {
  const label = trade.name || trade.symbol || "매매";
  const sideKr = trade.side === "short" ? "숏" : "롱";
  const room = tradeRoom(trade);
  const roomLabel = ROOMS[room] || "미분류";

  const parts = [];
  let summary = `${label} (${sideKr} · ${roomLabel})`;
  if (trade.pnl_pct !== "" && trade.pnl_pct !== undefined) {
    const p = num(trade.pnl_pct);
    summary += ` ${p > 0 ? "+" : ""}${trade.pnl_pct}%`;
  }
  if (trade.pnl !== "" && trade.pnl !== undefined) {
    const p = num(trade.pnl);
    summary += ` (손익 ${p > 0 ? "+" : ""}${trade.pnl})`;
  }
  parts.push(`${isNew ? "새 매매로 기록" : "복기 내용을 업데이트"}했습니다: ${summary}`);

  const pnlVal = num(trade.pnl);
  const pctVal = num(trade.pnl_pct);
  const isWin = (pnlVal !== null && pnlVal > 0) || (pctVal !== null && pctVal > 0);
  const isLoss = (pnlVal !== null && pnlVal < 0) || (pctVal !== null && pctVal < 0);
  const plan = trade.followed_plan;

  if (plan === "N" && isWin) {
    parts.push("수익은 났지만 원래 원칙을 어겼습니다. 운 좋은 수익이 나쁜 습관을 굳히지 않도록 기준을 꼭 점검하세요.");
  } else if (plan === "Y" && isLoss) {
    parts.push("손실이 났지만 계획을 지킨 좋은 과정입니다. 원칙대로 자른 손실은 시스템의 정상 비용입니다.");
  } else if (plan === "Y" && isWin) {
    parts.push("계획대로 실행해 수익까지 연결한 모범 매매입니다. 같은 셋업 조건을 표준화해 두세요.");
  } else if (plan === "N" && isLoss) {
    parts.push("원칙 위반이 손실로 이어졌습니다. 다음 매매 진입 전 체크리스트를 먼저 확인해 보세요.");
  }

  const mistakes = (trade.mistakes || "").split(";").map((s) => s.trim()).filter(Boolean);
  const topMap = new Map(stats.top_mistakes || []);
  const repeated = mistakes.map((m) => [m, topMap.get(m) || 0]).filter(([, c]) => c >= 2);
  if (repeated.length) {
    parts.push(`주의: 반복 실수 패턴 감지 — ${repeated.map(([m, c]) => `'${m}'(${c}회)`).join(", ")}.`);
  }

  if (isNew && ROOM_CRITERIA[room]) {
    parts.push(`기준: ${ROOM_CRITERIA[room]}`);
  }

  const qs = [];
  if (!trade.entry_reason && !trade.setup) qs.push("진입 근거(셋업)가 무엇이었나요?");
  if (!trade.exit_reason) qs.push("청산(익절/손절)을 결정한 이유는 무엇인가요?");
  if (!trade.emotion) qs.push("매매 당시 감정은 어땠나요? (예: 차분, 조급, FOMO)");
  if (!trade.followed_plan) qs.push("원래 세운 계획을 지켰나요? ('원칙 준수' 또는 '원칙 위반')");
  if (!trade.grade) qs.push("결과가 아닌 과정 기준 등급은 몇 점(A~F)인가요?");

  if (qs.length) {
    parts.push("이어서 복기해 볼까요?\n" + qs.slice(0, 2).map((q) => `- ${q}`).join("\n"));
  } else {
    parts.push("핵심 복기 항목이 모두 채워졌습니다! 남길 교훈이 있으면 `교훈: ...` 형태로 적어 주세요.");
  }
  return parts.join("\n\n");
}

export class RuleCoach {
  constructor(repo) {
    this.repo = repo;
  }

  async _findTarget(date, room, text) {
    const all = await this.repo.trades();
    const byId = all.find((t) => t.id && new RegExp(`\\b${t.id}\\b`).test(text));
    if (byId) return byId;
    const dayTrades = all.filter((t) => t.trade_date === date && inRoom(t, room));
    if (dayTrades.length) {
      const inc = [...dayTrades].reverse().find(
        (t) => !t.entry_reason || !t.exit_reason || !t.emotion || !t.followed_plan || !t.grade
      );
      return inc || dayTrades[dayTrades.length - 1];
    }
    const pending = (await this.repo.unreviewed()).filter((t) => inRoom(t, room));
    return pending[0] || null;
  }

  _inferFollowup(history, target, text) {
    const lastBot = [...history.slice(0, -1)].reverse().find((m) => m.role === "assistant")?.content || "";
    const patch = {};
    if (lastBot.includes("진입 근거") && !target.entry_reason) patch.entry_reason = text;
    else if (lastBot.includes("청산") && !target.exit_reason) patch.exit_reason = text;
    else if (lastBot.includes("감정") && !target.emotion) patch.emotion = text;
    else if (lastBot.includes("교훈") && !target.lesson) patch.lesson = text;
    return patch;
  }

  async _statsReply(month, room) {
    const mStat = await this.repo.stats(month, room);
    const aStat = await this.repo.stats(null, room);
    const roomName = ROOMS[room] || room;
    if (!aStat.trades) {
      return `[${roomName}] 아직 기록된 매매가 없습니다. 예: \`삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수\``;
    }
    const f = (v, s = "") => (v === null || v === undefined ? "-" : `${v}${s}`);
    const lines = [
      `📊 [${roomName}] 통계 요약`,
      `- 이번 달(${month}): ${mStat.trades}건 · 승률 ${f(mStat.win_rate, "%")} · 평균수익률 ${f(mStat.avg_return_pct, "%")} · 원칙준수 ${f(mStat.plan_adherence, "%")}`,
      `- 전체 기간: ${aStat.trades}건 · 승률 ${f(aStat.win_rate, "%")} · 평균수익률 ${f(aStat.avg_return_pct, "%")} · 손익비(PF) ${f(aStat.profit_factor)}`,
    ];
    if (aStat.plan_y_count && aStat.plan_n_count) {
      lines.push(`- 원칙 효과: 준수 시 승률 ${f(aStat.plan_y_win_rate, "%")}(${aStat.plan_y_count}건) vs 위반 시 승률 ${f(aStat.plan_n_win_rate, "%")}(${aStat.plan_n_count}건)`);
    }
    if (aStat.top_mistakes.length) {
      lines.push(`- 자주 하는 실수 TOP: ${aStat.top_mistakes.map(([m, c]) => `${m}(${c}회)`).join(", ")}`);
    }
    return lines.join("\n");
  }

  async respond(date, room, history) {
    const text = (history[history.length - 1]?.content || "").trim();
    const month = date.slice(0, 7);

    if (HELP_RE.test(text)) {
      return {
        reply: [
          "🤖 Zero-AI 규칙 코치 사용법 (비용 0원 · 100% 브라우저 실행)",
          "- 매매 기록: `삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수`",
          "- 간편 기록: `BTC 숏 -2.5% 손절지연 감정: 조급`",
          "- 복기 보완: 코치 질문에 그대로 답하거나 `근거: ... / 감정: ... / 등급 B`",
          "- 교훈 메모: `교훈: 손절 라인 이탈 시 즉시 청산`",
          "- 통계 조회: `/통계` 또는 `이번 달 승률 어때?`",
          "- 매매 삭제: `삭제 <매매ID>` 또는 `방금 매매 삭제`",
        ].join("\n"),
        room, trades: [], delete_trade_ids: [], notes: [],
      };
    }

    if (UNREVIEWED_RE.test(text)) {
      const pending = (await this.repo.unreviewed()).filter((t) => inRoom(t, room));
      if (!pending.length) {
        return { reply: "미복기 자동 수집 매매가 없습니다.", room, trades: [], delete_trade_ids: [], notes: [] };
      }
      const list = pending.slice(0, 5).map((p) => `- [${p.trade_date}] ${p.name || p.symbol} (${p.id}) · 손익 ${p.pnl || p.pnl_pct || "-"}`).join("\n");
      return {
        reply: `자동 수집된 미복기 매매 ${pending.length}건입니다:\n${list}\n\n우측 패널에서 '복기' 버튼을 누르거나 바로 진입 근거를 적어 주세요.`,
        room: room === "all" ? tradeRoom(pending[0]) : room,
        trades: [], delete_trade_ids: [], notes: [],
      };
    }

    const mNote = text.match(NOTE_PREFIX_RE);
    if (mNote) {
      const note = mNote[1].trim();
      return { reply: `오늘(${date}) 교훈 메모에 기록했습니다: "${note}"`, room, trades: [], delete_trade_ids: [], notes: [note] };
    }

    if (/(?:\/삭제|삭제|지워|취소)/.test(text)) {
      const target = await this._findTarget(date, room, text);
      if (target) {
        return {
          reply: `매매 기록을 삭제했습니다: ${target.name || target.symbol} (${target.id})`,
          room, trades: [], delete_trade_ids: [target.id], notes: [],
        };
      }
      return {
        reply: "삭제할 매매를 찾지 못했습니다. 오른쪽 패널의 매매 ID를 함께 적어 주세요.",
        room, trades: [], delete_trade_ids: [], notes: [],
      };
    }

    const parsed = parseTradeMessage(text, date, room);
    if (STATS_RE.test(text) && !hasNewTradeSignal(parsed)) {
      return { reply: await this._statsReply(month, room), room, trades: [], delete_trade_ids: [], notes: [] };
    }

    if (hasNewTradeSignal(parsed)) {
      parsed.trade_date = parsed.trade_date || date;
      const tRoom = roomFor(parsed.asset_class || "", parsed.style || "");
      const preview = {
        name: "", symbol: "", side: "long", pnl: "", pnl_pct: "", entry_reason: "", exit_reason: "",
        setup: "", emotion: "", followed_plan: "", grade: "", mistakes: "", asset_class: "", style: "",
        ...Object.fromEntries(
          Object.entries(parsed).map(([k, v]) => [
            k,
            typeof v === "boolean" ? (v ? "Y" : "N") : Array.isArray(v) ? v.join(";") : String(v),
          ])
        ),
      };
      const e = num(parsed.entry_price);
      const x = num(parsed.exit_price);
      const q = num(parsed.quantity);
      if (e && x) {
        const d = parsed.side === "short" ? -1 : 1;
        if (!preview.pnl && q) preview.pnl = String(Number(((x - e) * q * d).toFixed(2)));
        if (!preview.pnl_pct) preview.pnl_pct = String(Number((((x - e) / e) * 100 * d).toFixed(2)));
      }
      const stats = await this.repo.stats(null, room === "all" ? tRoom : room);
      const notes = parsed.lesson ? [parsed.lesson] : [];
      return {
        reply: buildTradeFeedback(preview, stats, true),
        room: room === "all" ? tRoom : room,
        trades: [parsed],
        delete_trade_ids: [],
        notes,
      };
    }

    const target = await this._findTarget(date, room, text);
    if (target) {
      const updateKeys = [
        "setup", "entry_reason", "exit_reason", "emotion", "mistakes",
        "followed_plan", "grade", "lesson", "holding", "entry_price", "exit_price", "quantity", "pnl", "pnl_pct",
      ];
      let patch = {};
      for (const k of updateKeys) {
        if (parsed[k] !== undefined && parsed[k] !== "" && !(Array.isArray(parsed[k]) && !parsed[k].length)) {
          patch[k] = parsed[k];
        }
      }
      if (!Object.keys(patch).length && text.length >= 2) {
        patch = this._inferFollowup(history, target, text);
      }
      if (Object.keys(patch).length) {
        if (patch.mistakes && target.mistakes) {
          const old = target.mistakes.split(";").map((s) => s.trim()).filter(Boolean);
          patch.mistakes = [...new Set([...old, ...patch.mistakes])];
        }
        patch.id = target.id;
        const merged = { ...target };
        for (const [k, v] of Object.entries(patch)) {
          merged[k] = typeof v === "boolean" ? (v ? "Y" : "N") : Array.isArray(v) ? v.join(";") : String(v);
        }
        const tRoom = tradeRoom(merged);
        const stats = await this.repo.stats(null, room === "all" ? tRoom : room);
        const notes = patch.lesson ? [patch.lesson] : [];
        return {
          reply: buildTradeFeedback(merged, stats, false),
          room: room === "all" ? tRoom : room,
          trades: [patch],
          delete_trade_ids: [],
          notes,
        };
      }
    }

    return {
      reply: [
        "종목과 방향·가격(또는 수익률)을 적어 주시면 Zero-AI 코치가 즉시 분류·기록해 드립니다.",
        "예: `삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수`",
        "또는 상단 **+ 빠른 입력** 버튼이나 `/통계`, `/도움말`을 눌러 보세요.",
      ].join("\n"),
      room, trades: [], delete_trade_ids: [], notes: [],
    };
  }
}
