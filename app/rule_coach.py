"""Zero-AI 규칙 기반 매매 복기 코치.

외부 LLM/API 키 없이 정규식·도메인 규칙·원장 통계만으로
1) 자연어 채팅에서 매매 정보(종목·방향·가격·수량·손익·실수·감정·계획준수·등급) 추출
2) 11개 자산군×스타일 자동 분류 (classify.py 재사용)
3) 미기입 복기 항목에 대한 단계별 질문 (멀티턴 보완)
4) 자산군별 기준·과정 중심 피드백 + 과거 통계 기반 실수 패턴 경고
5) 통계/실수/미복기 조회 응답
을 수행한다. Coach와 동일한 응답 스키마를 반환한다.
"""
from __future__ import annotations

import re
from collections import Counter

from .classify import (
    ASSET_CLASSES,
    CRYPTO,
    FUTURES_ROOTS,
    ROOMS,
    STYLES,
    guess_asset_class,
    guess_style,
    room_defaults,
    room_for,
)
from .repository import REVIEW_FIELDS, Repository, _num, in_room, trade_room

STANDARD_MISTAKES: dict[str, tuple[str, ...]] = {
    "뇌동매매": ("뇌동매매", "뇌동", "충동매매", "손가락이 먼저"),
    "추격매수": ("추격매수", "추격", "불나방", "고점매수", "포모", "fomo", "따라붙"),
    "손절지연": ("손절지연", "손절 늦", "손절 못", "손절안", "물림", "존버", "버티다"),
    "조기익절": ("조기익절", "일찍 팔", "너무 빨리 익절", "본절", "쫄아서 익절"),
    "물타기": ("물타기", "물 탔", "추가매수 실수", "평단 낮추다"),
    "과다비중": ("과다비중", "몰빵", "풀매수", "풀시드", "레버리지 과다", "비중 과다", "고배율"),
    "계획없는진입": ("계획없는진입", "계획 없", "무계획", "근거 없", "그냥 들어감", "감으로"),
    "복수매매": ("복수매매", "복수", "열받아서", "만회하려고", "본전 생각"),
    "과매매": ("과매매", "너무 많이 매매", "잦은 매매", "오버트레이딩"),
    "뉴스추종": ("뉴스추종", "뉴스 보고", "재료 추격", "찌라시", "리딩"),
}

EMOTION_KEYWORDS = (
    "불안", "조급", "욕심", "공포", "두려움", "흥분", "차분", "평온", "냉정",
    "후회", "자신감", "초조", "멘붕", "열받음", "짜증", "기대감", "FOMO",
)

MARKETS = (
    "키움", "토스", "한투", "한국투자", "미래에셋", "삼성증권", "NH", "KB", "신한", "대신", "유안타", "나무",
    "업비트", "빗썸", "코인원", "바이낸스", "바이비트", "OKX", "비트겟", "IBKR", "웹불", "로빈후드",
)

ROOM_CRITERIA: dict[str, str] = {
    "kr_stock.day": "국내 단타는 진입 타이밍과 칼손절 속도가 핵심입니다.",
    "kr_stock.swing": "국내 스윙은 추세 유지 여부와 보유 중 리스크 관리가 핵심입니다.",
    "kr_stock.long": "국내 장투는 최초 투자 논리와 펀더멘털 변화 여부가 핵심입니다.",
    "us_stock.day": "미국 단타는 변동성 구간 손절 기준과 장 초반/후반 리듬이 핵심입니다.",
    "us_stock.swing": "미국 스윙은 실적·거시 이벤트 관리와 손익비 유지가 핵심입니다.",
    "us_stock.long": "미국 장투는 기업 가치 논리와 분할 매수 규율이 핵심입니다.",
    "crypto_spot": "코인 현물은 변동성 대비 비중 조절과 분할 익절·손절 원칙이 핵심입니다.",
    "crypto_futures": "코인 선물은 레버리지 통제, 청산가 거리, 강제 손절 준수가 생명입니다.",
    "overseas_futures": "해외선물은 계약 수(틱 가치) 관리와 일일 손실 한도 준수가 핵심입니다.",
    "options_0dte": "0DTE 옵션은 시간가치(세타) 소멸 속도와 최대 손실 고정(비중 제한)이 핵심입니다.",
}

COMMON_NON_SYMBOLS = {
    "오늘", "어제", "방금", "아까", "매매", "복기", "통계", "승률", "실수", "교훈", "다짐", "메모",
    "진입", "청산", "손절", "익절", "수익", "손실", "계획", "원칙", "감정", "등급", "셋업", "삭제",
    "롱", "숏", "매수", "매도", "공매도", "단타", "스윙", "장투", "스캘핑", "데이", "현물", "선물", "옵션",
    "국내주식", "미국주식", "코인현물", "코인선물", "해외선물", "이번달", "전체", "요약", "도움말",
    "LONG", "SHORT", "BUY", "SELL", "USD", "KRW", "USDT", "PERP", "CALL", "PUT", "DTE", "FOMO", "TP", "SL",
}

STATS_RE = re.compile(r"(/통계|/요약|/실수|승률|손익비|원칙\s*준수|통계|자주\s*하는\s*실수|실수\s*패턴|이번\s*달.*어때|성과)", re.I)
HELP_RE = re.compile(r"^(/help|/도움말|도움말|사용법)$", re.I)
DELETE_RE = re.compile(r"(?:/삭제|삭제|지워|취소)\s*(?:해줘|해\s*줘)?", re.I)
NOTE_PREFIX_RE = re.compile(r"^(?:/교훈|교훈|다짐|메모)\s*[:：\-]\s*(.+)$", re.I)
FIELD_PATTERNS: dict[str, re.Pattern] = {
    "setup": re.compile(r"(?:셋업|전략|패턴)\s*[:：]\s*([^/\n,;]+)"),
    "entry_reason": re.compile(r"(?:진입\s*근거|진입\s*이유|매수\s*근거|근거)\s*[:：]\s*([^/\n]+)"),
    "exit_reason": re.compile(r"(?:청산\s*이유|청산\s*근거|매도\s*이유|손절\s*이유|익절\s*이유)\s*[:：]\s*([^/\n]+)"),
    "emotion": re.compile(r"(?:감정|심리|기분)\s*[:：]\s*([^/\n,;]+)"),
    "lesson": re.compile(r"(?:교훈|배운\s*점|개선점|다짐)\s*[:：]\s*([^/\n]+)"),
    "holding": re.compile(r"(?:보유\s*기간|보유)\s*[:：]\s*([^/\n,;]+)"),
}


def _clean_num(raw: str) -> float | None:
    s = raw.replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _parse_krw_amount(text: str) -> float | None:
    # 예: +30만원, -15.5만원, +120000원, -$250
    m = re.search(r"([+\-])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만\s*원|만원|원|\$|달러|usdt)", text, re.I)
    if not m:
        m = re.search(r"(?:손익|수익|손실)\s*[:：]?\s*([+\-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(만\s*원|만원|원|\$|달러|usdt)?", text, re.I)
        if not m:
            return None
        val = _clean_num(m.group(1))
        unit = (m.group(2) or "").lower().replace(" ", "")
        if val is None:
            return None
        if "손실" in m.group(0) and val > 0:
            val = -val
        return val * 10000 if unit in ("만원",) else val
    sign = -1 if m.group(1) == "-" else 1
    val = _clean_num(m.group(2))
    if val is None:
        return None
    unit = m.group(3).lower().replace(" ", "")
    return sign * val * (10000 if unit == "만원" else 1)


def _extract_mistakes(text: str) -> list[str]:
    low = text.lower()
    found = []
    for tag, keywords in STANDARD_MISTAKES.items():
        if any(k in low for k in keywords):
            found.append(tag)
    return found


def _extract_followed_plan(text: str) -> bool | None:
    if re.search(r"(원칙\s*준수|계획\s*대로|계획\s*지킴|원칙\s*지킴|원칙대로|plan\s*[:=]\s*y|준수\s*[:=]\s*y|지켰)", text, re.I):
        return True
    if re.search(r"(원칙\s*위반|원칙\s*어김|계획\s*무시|계획\s*어김|계획\s*안|원칙\s*안|못\s*지켰|안\s*지켰|plan\s*[:=]\s*n|준수\s*[:=]\s*n)", text, re.I):
        return False
    return None


def _extract_grade(text: str) -> str | None:
    m = re.search(r"(?:등급|grade)\s*[:：]?\s*([ABCDF])\b|\b([ABCDF])\s*등급", text, re.I)
    if m:
        return (m.group(1) or m.group(2)).upper()
    return None


def _extract_side(text: str) -> str | None:
    if re.search(r"(?:\bshort\b|숏|공매도|풋\s*매수|매도\s*진입|인버스)", text, re.I):
        return "short"
    if re.search(r"(?:\blong\b|롱|매수|콜\s*매수|현물\s*매수)", text, re.I):
        return "long"
    return None


def _extract_prices_qty(text: str) -> dict:
    out: dict = {}
    # 진입가 / 청산가 명시 패턴
    m_entry = re.search(r"(?:진입가?|매수가?|평단가?)\s*[:：]?\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)", text)
    m_exit = re.search(r"(?:청산가?|매도가?|익절가?|손절가?)\s*[:：]?\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)", text)
    if m_entry:
        out["entry_price"] = _clean_num(m_entry.group(1))
    if m_exit:
        out["exit_price"] = _clean_num(m_exit.group(1))

    # 화살표 / 범위 패턴: 72000->74500, 72000→74500, 72000에서 74500
    if "entry_price" not in out or "exit_price" not in out:
        m_arrow = re.search(r"\$?(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:->|→|~|에서)\s*\$?(\d+(?:,\d{3})*(?:\.\d+)?)", text)
        if m_arrow:
            out.setdefault("entry_price", _clean_num(m_arrow.group(1)))
            out.setdefault("exit_price", _clean_num(m_arrow.group(2)))

    # 수량 패턴: 100주, 2계약, 0.5개, 수량 10
    m_qty = re.search(r"(?:수량\s*[:：]?\s*(\d+(?:,\d{3})*(?:\.\d+)?)|(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:주|계약|개|코인|장|lot|lots))", text, re.I)
    if m_qty:
        out["quantity"] = _clean_num(m_qty.group(1) or m_qty.group(2))

    # 공백 구분 2~3숫자 단축 패턴: "삼성전자 롱 72000 74500 100"
    if "entry_price" not in out and "exit_price" not in out:
        # %나 날짜(2026-12-07), 6자리 종목코드가 아닌 순수 가격 후보
        stripped = re.sub(r"\d{4}-\d{2}-\d{2}", " ", text)
        stripped = re.sub(r"[+\-]?\d+(?:\.\d+)?%", " ", stripped)
        nums = re.findall(r"(?<![A-Za-z\d])(\d+(?:,\d{3})*(?:\.\d+)?)(?![A-Za-z\d%년월일원주계약개])", stripped)
        # 6자리 코드(0으로 시작 등)는 종목코드일 수 있으므로 선행 0이 없는 숫자 우선
        price_nums = [n for n in nums if not (len(n) == 6 and n.startswith("0"))]
        if len(price_nums) >= 2:
            out["entry_price"] = _clean_num(price_nums[0])
            out["exit_price"] = _clean_num(price_nums[1])
            if len(price_nums) >= 3 and "quantity" not in out:
                out["quantity"] = _clean_num(price_nums[2])

    # 수익률%
    m_pct = re.search(r"([+\-])\s*(\d+(?:\.\d+)?)\s*%", text)
    if not m_pct:
        m_pct = re.search(r"(?:수익률|손익률)\s*[:：]?\s*([+\-]?\d+(?:\.\d+)?)\s*%", text)
        if m_pct:
            out["pnl_pct"] = _clean_num(m_pct.group(1))
    else:
        sign = -1 if m_pct.group(1) == "-" else 1
        v = _clean_num(m_pct.group(2))
        if v is not None:
            out["pnl_pct"] = sign * v

    # 직접 말한 손익 금액
    pnl = _parse_krw_amount(text)
    if pnl is not None:
        out["pnl"] = pnl

    return {k: v for k, v in out.items() if v is not None}


def _strip_meta_for_symbol(text: str) -> str:
    s = re.sub(r"(?:등급|grade)\s*[:：]?\s*[ABCDF]\b|\b[ABCDF]\s*등급", " ", text, flags=re.I)
    for pat in FIELD_PATTERNS.values():
        s = pat.sub(" ", s)
    return s


def _extract_symbol_and_name(text: str) -> tuple[str, str]:
    text = _strip_meta_for_symbol(text)
    # 1) 0DTE 옵션 표현 (예: SPXW 5900C, SPY 590P)
    m_opt = re.search(r"\b([A-Z]{2,5}\s*\d{2,5}(?:\.\d+)?\s*[CP])\b", text, re.I)
    if m_opt:
        sym = re.sub(r"\s+", " ", m_opt.group(1).upper())
        return sym, sym

    # 2) 6자리 국내 종목코드
    m_kr = re.search(r"\b(\d{6})\b", text)
    kr_code = m_kr.group(1) if m_kr else ""

    # 3) 알려진 코인/선물/영문 티커
    for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9.\-]{0,11}\b", text):
        up = tok.upper()
        base = up.removesuffix("USDT").removesuffix("KRW").removesuffix("USD").removesuffix("PERP")
        root = re.sub(r"[FGHJKMNQUVXZ]\d{1,2}$", "", up)
        if up in COMMON_NON_SYMBOLS:
            continue
        if base in CRYPTO or up in CRYPTO or root in FUTURES_ROOTS or up in FUTURES_ROOTS:
            return up, ""
    for tok in re.findall(r"\b[A-Z]{1,5}(?:\.[A-Z])?\b", text):
        if tok not in COMMON_NON_SYMBOLS:
            return tok, ""

    # 4) 한글 코인/선물명 또는 첫 한글 종목명
    for kw in sorted(CRYPTO | FUTURES_ROOTS, key=len, reverse=True):
        if re.search(r"[가-힣]", kw) and kw in text:
            return kw, kw

    # 한글 종목명 추정: 일반 명령/조사 단어 제외
    # 예: "오늘 에코프로 숏 쳤다가...", "삼성전자 롱 72000 74500"
    stop = COMMON_NON_SYMBOLS | set(MARKETS) | set(EMOTION_KEYWORDS) | {
        "오늘도", "오늘은", "어제는", "종목", "쳤다", "쳤다가", "먹었다", "잃었다", "났다", "들어갔다", "팔았다", "샀다",
        "했다", "했는데", "해서", "하고", "에서", "으로", "까지", "부터", "때문에", "너무", "조금", "많이", "그냥",
    }
    words = re.findall(r"[가-힣A-Za-z0-9]{2,14}", text)
    for w in words:
        clean = re.sub(r"(은|는|이|가|을|를|에서|으로|로|도|만|와|과)$", "", w)
        if not clean or len(clean) < 2:
            continue
        if clean in stop or clean.upper() in stop:
            continue
        if any(clean in kws for kws in STANDARD_MISTAKES.values()):
            continue
        if re.fullmatch(r"\d+(?:원|만원|주|계약|개|분|시간|일|주일|개월|달|년)?", clean):
            continue
        if re.search(r"[가-힣]", clean):
            return kr_code or clean, clean

    if kr_code:
        return kr_code, ""
    return "", ""


def parse_trade_message(text: str, default_date: str, room: str) -> dict:
    """자연어 메시지에서 매매 필드를 최대한 규칙으로 추출한다."""
    data: dict = {}

    # 명시적 날짜 (YYYY-MM-DD)
    m_date = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if m_date:
        data["trade_date"] = m_date.group(1)

    sym, name = _extract_symbol_and_name(text)
    if sym:
        data["symbol"] = sym
    if name:
        data["name"] = name

    side = _extract_side(text)
    if side:
        data["side"] = side

    data.update(_extract_prices_qty(text))

    # 증권사·거래소
    for mk in MARKETS:
        if mk.lower() in text.lower():
            data["market"] = mk
            break

    # 보유기간/스타일 힌트 ('10주'는 수량(주)과 혼동되므로 '주일/주간/주 보유'만 기간으로 인식)
    m_hold = re.search(r"(\d+\s*(?:초|분|시간|일|주일|주간|주\s*보유|개월|달|년)|당일|단타|스캘핑|스윙|오버나잇|장투|장기)", text)
    if m_hold:
        data["holding"] = m_hold.group(1)

    # 명시적 키:값 필드
    for key, pat in FIELD_PATTERNS.items():
        m = pat.search(text)
        if m:
            data[key] = m.group(1).strip()

    # 감정 키워드
    if "emotion" not in data:
        emos = [e for e in EMOTION_KEYWORDS if e.lower() in text.lower()]
        if emos:
            data["emotion"] = ", ".join(dict.fromkeys(emos))

    mistakes = _extract_mistakes(text)
    if mistakes:
        data["mistakes"] = mistakes

    plan = _extract_followed_plan(text)
    if plan is not None:
        data["followed_plan"] = plan

    grade = _extract_grade(text)
    if grade:
        data["grade"] = grade

    # 자산군·스타일 추론 (확실한 단서 > 방 기본값 > 약한 추정)
    room_ac, room_st = room_defaults(room)
    ac = guess_asset_class(
        data.get("symbol", ""), data.get("name", ""), data.get("market", ""), text, strict=True
    ) or room_ac or guess_asset_class(
        data.get("symbol", ""), data.get("name", ""), data.get("market", ""), text, strict=False
    )
    if ac == "crypto_spot" and data.get("side") == "short":
        ac = "crypto_futures"
    if ac:
        data["asset_class"] = ac

    same_class = not room_ac or room_ac == ac
    st = guess_style(data.get("holding", ""), data.get("entry_date", ""), data.get("trade_date", default_date))
    if not st and same_class and room_st:
        st = room_st
    if not st and ac == "options_0dte":
        st = "day"
    if st:
        data["style"] = st

    return data


def _has_new_trade_signal(parsed: dict) -> bool:
    has_subject = bool(parsed.get("symbol") or parsed.get("name"))
    has_trade_fact = any(
        parsed.get(k) is not None
        for k in ("side", "entry_price", "exit_price", "quantity", "pnl", "pnl_pct")
    )
    return has_subject and has_trade_fact


def _has_review_update_signal(parsed: dict) -> bool:
    return any(
        parsed.get(k) not in (None, "", [])
        for k in ("setup", "entry_reason", "exit_reason", "emotion", "mistakes", "followed_plan", "grade", "lesson", "holding")
    )


def build_trade_feedback(trade: dict, stats: dict, is_new: bool = True) -> str:
    """저장된 매매 + 원장 통계 기반 Zero-AI 규칙 코칭 응답 생성."""
    label = trade.get("name") or trade.get("symbol") or "매매"
    side_kr = "숏" if trade.get("side") == "short" else "롱"
    room = trade_room(trade)
    room_label = ROOMS.get(room, "미분류")

    parts = []
    # 1) 기록 요약
    summary = f"{label} ({side_kr} · {room_label})"
    if trade.get("pnl_pct"):
        pct = _num(trade["pnl_pct"])
        summary += f" {('+' if pct and pct > 0 else '')}{trade['pnl_pct']}%"
    if trade.get("pnl"):
        pnl = _num(trade["pnl"])
        summary += f" (손익 {('+' if pnl and pnl > 0 else '')}{trade['pnl']})"
    parts.append(f"{'새 매매로 기록' if is_new else '복기 내용을 업데이트'}했습니다: {summary}")

    # 2) 과정 중심 평가
    pnl_val = _num(trade.get("pnl"))
    pct_val = _num(trade.get("pnl_pct"))
    is_win = (pnl_val is not None and pnl_val > 0) or (pct_val is not None and pct_val > 0)
    is_loss = (pnl_val is not None and pnl_val < 0) or (pct_val is not None and pct_val < 0)
    plan = trade.get("followed_plan")

    if plan == "N" and is_win:
        parts.append("수익은 났지만 원래 원칙을 어겼습니다. 운 좋은 수익이 나쁜 습관을 굳히지 않도록 진입·청산 기준을 꼭 점검하세요.")
    elif plan == "Y" and is_loss:
        parts.append("손실이 났지만 계획을 지킨 좋은 과정입니다. 원칙대로 자른 손실은 시스템의 정상 비용입니다.")
    elif plan == "Y" and is_win:
        parts.append("계획대로 실행해 수익까지 연결한 모범 매매입니다. 같은 셋업 조건을 표준화해 두세요.")
    elif plan == "N" and is_loss:
        parts.append("원칙 위반이 손실로 이어졌습니다. 다음 매매에서는 진입 전 체크리스트를 먼저 확인해 보세요.")

    # 3) 과거 통계 기반 실수 패턴 경고
    mistakes = [m.strip() for m in (trade.get("mistakes") or "").split(";") if m.strip()]
    top_map = dict(stats.get("top_mistakes") or [])
    repeated = [(m, top_map.get(m, 0)) for m in mistakes if top_map.get(m, 0) >= 2]
    if repeated:
        rep_txt = ", ".join(f"'{m}'({c}회)" for m, c in repeated)
        parts.append(f"주의: 반복 실수 패턴 감지 — {rep_txt}. 가장 먼저 줄여야 할 손실 누수 지점입니다.")

    # 4) 자산군별 핵심 기준 팁 (신규 기록 시 1줄)
    if is_new and room in ROOM_CRITERIA:
        parts.append(f"기준: {ROOM_CRITERIA[room]}")

    # 5) 아직 비어 있는 핵심 복기 질문 (최대 2개)
    missing_q = []
    if not trade.get("entry_reason") and not trade.get("setup"):
        missing_q.append("진입 근거(셋업)가 무엇이었나요?")
    if not trade.get("exit_reason"):
        missing_q.append("청산(익절/손절)을 결정한 이유는 무엇인가요?")
    if not trade.get("emotion"):
        missing_q.append("매매 당시 감정은 어땠나요? (예: 차분, 조급, FOMO)")
    if not trade.get("followed_plan"):
        missing_q.append("원래 세운 계획을 지켰나요? ('원칙 준수' 또는 '원칙 위반')")
    if not trade.get("grade"):
        missing_q.append("결과가 아닌 과정 기준 등급은 몇 점(A~F)인가요?")

    if missing_q:
        qs = "\n".join(f"- {q}" for q in missing_q[:2])
        parts.append(f"이어서 복기해 볼까요?\n{qs}")
    else:
        parts.append("핵심 복기 항목이 모두 채워졌습니다! 남길 한 줄 교훈이 있으면 `교훈: ...` 형태로 적어 주세요.")

    return "\n\n".join(parts)


def format_stats_reply(repo: Repository, month: str, room: str) -> str:
    m_stat = repo.stats(month, room)
    a_stat = repo.stats(None, room)
    room_name = ROOMS.get(room, room)

    if not a_stat["trades"]:
        return f"[{room_name}] 아직 기록된 매매가 없습니다. 예: `삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수`"

    def _fmt(v, suffix=""):
        return "-" if v is None else f"{v}{suffix}"

    lines = [
        f"📊 [{room_name}] 통계 요약",
        f"- 이번 달({month}): {m_stat['trades']}건 · 승률 {_fmt(m_stat['win_rate'], '%')} · 평균수익률 {_fmt(m_stat['avg_return_pct'], '%')} · 원칙준수 {_fmt(m_stat['plan_adherence'], '%')}",
        f"- 전체 기간: {a_stat['trades']}건 · 승률 {_fmt(a_stat['win_rate'], '%')} · 평균수익률 {_fmt(a_stat['avg_return_pct'], '%')} · 손익비(PF) {_fmt(a_stat['profit_factor'])}",
    ]

    # 원칙 준수 vs 미준수 성과 비교 (Zero-AI 인사이트)
    rows = [t for t in repo.trades() if in_room(t, room)]
    y_pnls = [_num(t["pnl"]) for t in rows if t["followed_plan"] == "Y" and _num(t["pnl"]) is not None]
    n_pnls = [_num(t["pnl"]) for t in rows if t["followed_plan"] == "N" and _num(t["pnl"]) is not None]
    if y_pnls and n_pnls:
        y_wr = round(sum(1 for p in y_pnls if p > 0) / len(y_pnls) * 100, 1)
        n_wr = round(sum(1 for p in n_pnls if p > 0) / len(n_pnls) * 100, 1)
        lines.append(f"- 원칙 효과: 준수 시 승률 {y_wr}%({len(y_pnls)}건) vs 위반 시 승률 {n_wr}%({len(n_pnls)}건)")

    if a_stat["top_mistakes"]:
        top = ", ".join(f"{m}({c}회)" for m, c in a_stat["top_mistakes"][:5])
        lines.append(f"- 자주 하는 실수 TOP: {top}")

    pending = [t for t in repo.unreviewed() if in_room(t, room)]
    if pending:
        lines.append(f"- 아직 복기 안 된 자동 수집 매매 {len(pending)}건 (최신: {pending[0]['name'] or pending[0]['symbol']} / {pending[0]['id']})")

    return "\n".join(lines)


class RuleCoach:
    """AI 모델·API 키 없이 동작하는 규칙 기반 복기 코치."""

    def __init__(self, repo: Repository):
        self.repo = repo

    def _find_target_trade(self, date: str, room: str, text: str) -> dict | None:
        # 1) 메시지에 명시된 trade id
        all_trades = self.repo.trades()
        for t in all_trades:
            if t["id"] and re.search(rf"\b{re.escape(t['id'])}\b", text):
                return t
        # 2) 오늘 해당 방의 최신 매매 중 복기 미완료 건 우선
        day_trades = [t for t in all_trades if t["trade_date"] == date and in_room(t, room)]
        if day_trades:
            incomplete = [t for t in reversed(day_trades) if not all(t.get(f) for f in ("entry_reason", "exit_reason", "emotion", "followed_plan", "grade"))]
            return incomplete[0] if incomplete else day_trades[-1]
        # 3) 자동 수집된 미복기 매매
        pending = [t for t in self.repo.unreviewed() if in_room(t, room)]
        return pending[0] if pending else None

    @staticmethod
    def _infer_followup_field(history: list[dict], target: dict, text: str) -> dict:
        """직전 코치 질문에 대한 단답형 답변을 해당 복기 필드에 매핑."""
        last_bot = next((m["content"] for m in reversed(history[:-1]) if m.get("role") == "assistant"), "")
        patch: dict = {}
        if "진입 근거" in last_bot and not target.get("entry_reason"):
            patch["entry_reason"] = text
        elif "청산" in last_bot and not target.get("exit_reason"):
            patch["exit_reason"] = text
        elif "감정" in last_bot and not target.get("emotion"):
            patch["emotion"] = text
        elif "교훈" in last_bot and not target.get("lesson"):
            patch["lesson"] = text
        return patch

    def respond(self, date: str, room: str, history: list[dict]) -> dict:
        text = (history[-1]["content"] if history else "").strip()
        month = date[:7]

        # 1) 도움말
        if HELP_RE.match(text):
            return {
                "reply": (
                    "🤖 Zero-AI 규칙 코치 사용법\n"
                    "- 매매 기록: `삼성전자 롱 72000 74500 100주 근거: 돌파 원칙 준수`\n"
                    "- 간편 기록: `BTC 숏 -2.5% 손절지연 감정: 조급`\n"
                    "- 복기 보완: 직전 질문에 답하거나 `근거: ... / 감정: ... / 등급 B` 입력\n"
                    "- 교훈 메모: `교훈: 손절 라인 이탈 시 즉시 청산`\n"
                    "- 통계 조회: `이번 달 승률 어때?` 또는 `/통계`\n"
                    "- 매매 삭제: `삭제 <매매ID>` 또는 `방금 매매 삭제`"
                ),
                "room": room,
                "trades": [],
                "delete_trade_ids": [],
                "notes": [],
            }

        # 2) 교훈/다짐 메모
        m_note = NOTE_PREFIX_RE.match(text)
        if m_note:
            note = m_note.group(1).strip()
            return {
                "reply": f"오늘({date}) 교훈 메모에 기록했습니다: \"{note}\"",
                "room": room,
                "trades": [],
                "delete_trade_ids": [],
                "notes": [note],
            }

        # 3) 삭제 요청
        if DELETE_RE.search(text) and ("삭제" in text or "지워" in text or "취소" in text):
            target = self._find_target_trade(date, room, text)
            if target:
                return {
                    "reply": f"매매 기록을 삭제했습니다: {target['name'] or target['symbol']} ({target['id']})",
                    "room": room,
                    "trades": [],
                    "delete_trade_ids": [target["id"]],
                    "notes": [],
                }
            return {
                "reply": "삭제할 매매를 찾지 못했습니다. 오른쪽 패널의 매매 ID를 함께 적어 주세요 (예: `삭제 a1b2c3d4`).",
                "room": room,
                "trades": [],
                "delete_trade_ids": [],
                "notes": [],
            }

        # 4) 통계/실수 조회
        if STATS_RE.search(text) and not _has_new_trade_signal(parse_trade_message(text, date, room)):
            return {
                "reply": format_stats_reply(self.repo, month, room),
                "room": room,
                "trades": [],
                "delete_trade_ids": [],
                "notes": [],
            }

        # 5) 매매 신규 등록 또는 기존 매매 복기 보완
        parsed = parse_trade_message(text, date, room)
        if _has_new_trade_signal(parsed):
            parsed.setdefault("trade_date", date)
            t_room = room_for(parsed.get("asset_class", ""), parsed.get("style", ""))
            # 미리보기로 피드백용 통계 계산
            preview = {
                **{k: "" for k in ("name", "symbol", "side", "pnl", "pnl_pct", "entry_reason", "exit_reason",
                                  "setup", "emotion", "followed_plan", "grade", "mistakes", "asset_class", "style")},
                **{k: ("Y" if v is True else "N" if v is False else ";".join(v) if isinstance(v, list) else str(v))
                   for k, v in parsed.items() if v is not None},
            }
            # 가격·수량으로 예상 손익 계산해 피드백 정확도 유지
            e, x, q = _num(parsed.get("entry_price")), _num(parsed.get("exit_price")), _num(parsed.get("quantity"))
            if e and x:
                d = -1 if parsed.get("side") == "short" else 1
                if not preview["pnl"] and q:
                    preview["pnl"] = str(round((x - e) * q * d, 2))
                if not preview["pnl_pct"]:
                    preview["pnl_pct"] = str(round((x - e) / e * 100 * d, 2))
            stats = self.repo.stats(None, t_room if room == "all" else room)
            notes = [parsed["lesson"]] if parsed.get("lesson") else []
            return {
                "reply": build_trade_feedback(preview, stats, is_new=True),
                "room": t_room if room == "all" else room,
                "trades": [parsed],
                "delete_trade_ids": [],
                "notes": notes,
            }

        # 6) 기존 매매 복기 보완 (명시적 필드 또는 직전 질문 응답)
        target = self._find_target_trade(date, room, text)
        if target:
            patch = {k: v for k, v in parsed.items() if k in (
                "setup", "entry_reason", "exit_reason", "emotion", "mistakes",
                "followed_plan", "grade", "lesson", "holding", "entry_price", "exit_price", "quantity", "pnl", "pnl_pct"
            ) and v not in (None, "", [])}
            if not patch and len(text) >= 2:
                patch = self._infer_followup_field(history, target, text)
            if patch:
                # 기존 실수 태그와 합치기
                if "mistakes" in patch and target.get("mistakes"):
                    old = [m.strip() for m in target["mistakes"].split(";") if m.strip()]
                    patch["mistakes"] = list(dict.fromkeys(old + patch["mistakes"]))
                patch["id"] = target["id"]
                merged = dict(target)
                for k, v in patch.items():
                    if k == "followed_plan":
                        merged[k] = "Y" if v else "N"
                    elif isinstance(v, list):
                        merged[k] = ";".join(v)
                    else:
                        merged[k] = str(v)
                t_room = trade_room(merged)
                stats = self.repo.stats(None, t_room if room == "all" else room)
                notes = [patch["lesson"]] if patch.get("lesson") else []
                return {
                    "reply": build_trade_feedback(merged, stats, is_new=False),
                    "room": t_room if room == "all" else room,
                    "trades": [patch],
                    "delete_trade_ids": [],
                    "notes": notes,
                }

        # 7) 안내 + 미복기 자동 수집 매매 먼저 꺼내기
        pending = [t for t in self.repo.unreviewed() if in_room(t, room)]
        if pending:
            p = pending[0]
            return {
                "reply": (
                    f"자동 수집된 미복기 매매가 {len(pending)}건 있습니다.\n"
                    f"먼저 [{p['name'] or p['symbol']}] ({p['trade_date']}, 손익 {p['pnl'] or p['pnl_pct'] or '-'})부터 복기해 볼까요?\n"
                    f"- 진입 근거(셋업)가 무엇이었나요?\n"
                    f"- 원래 계획을 지켰나요? ('원칙 준수' / '원칙 위반')"
                ),
                "room": trade_room(p) if room == "all" else room,
                "trades": [],
                "delete_trade_ids": [],
                "notes": [],
            }

        return {
            "reply": (
                "매매 종목과 방향·가격(또는 수익률)을 함께 알려 주시면 바로 원장에 정리해 드릴게요.\n"
                "예: `삼성전자 롱 72000 74500 100주 근거: 거래량 돌파 원칙 준수`\n"
                "또는 `BTC 숏 -2.5% 손절지연` / `/통계` / `/도움말`"
            ),
            "room": room,
            "trades": [],
            "delete_trade_ids": [],
            "notes": [],
        }
