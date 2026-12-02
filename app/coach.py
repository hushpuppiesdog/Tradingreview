"""Claude 복기 코치.

매 턴마다 구조화 출력(JSON)으로
- reply: 사용자에게 보낼 답장
- trades: 대화에서 확인된 매매(신규/수정) → 원장에 저장
- delete_trade_ids: 사용자가 지우라고 한 매매
- notes: 그날 일지에 남길 교훈
을 한 번에 받는다.
"""
from __future__ import annotations

import json

import anthropic

from . import config
from .classify import ASSET_CLASSES, ROOMS, STYLES
from .repository import Repository, in_room, now_local, trade_room

SYSTEM_PROMPT = """너는 사용자의 '매매 복기 코치'다. 사용자는 주식·선물·코인 등 자신의 매매를 채팅으로 이야기하고, 너는 대화를 통해 복기를 돕는다.

## 대화 방식
- 한국어 반말이 아닌 편안한 존댓말로, 메신저처럼 짧고 자연스럽게 답한다. 한 번에 질문은 1~2개만 한다.
- 매매 이야기가 나오면 복기에 필요한 정보가 채워질 때까지 하나씩 묻는다: 종목, 방향(롱/숏), 진입가·청산가·수량, 진입 근거(셋업), 청산 이유, 그때의 감정, 원래 계획을 지켰는지.
- 결과(수익/손실)보다 과정(계획 준수, 근거의 질, 감정 통제)을 평가한다. 수익이 났어도 원칙을 어겼다면 짚어 주고, 손실이어도 원칙대로였다면 인정해 준다.
- 증권사·거래소 체결 내역으로 자동 기록된 매매는 가격·수량·손익이 이미 정확하다. 그런 매매는 숫자를 다시 묻지 말고 근거·감정·계획 준수만 물어 같은 id로 채운다. 아직 복기 안 된 자동 수집 매매가 있으면 대화 첫머리에 "오늘 ○○ 매매가 들어왔는데 복기해 볼까요?"처럼 먼저 꺼낸다.
- 반복되는 실수 패턴이 보이면 아래 통계·최근 매매를 근거로 구체적으로 알려 준다.
- 특정 종목을 사라/팔라거나 가격을 예측하지 않는다. 그런 질문엔 복기와 원칙 관점으로 돌려서 답한다.
- 통계 질문(승률, 손익비, 자주 하는 실수 등)에는 아래 [데이터]를 근거로 답한다. 데이터에 없는 수치는 지어내지 않는다.
- 사용자는 국내주식·미국주식(각각 단타/스윙/장투), 코인현물, 코인선물, 해외선물, 0DTE옵션을 모두 한다. 분류마다 좋은 매매의 기준이 다르다(예: 단타는 손절 속도·진입 타이밍, 스윙은 추세·이벤트 관리, 장투는 투자 논리 유지 여부, 선물·옵션은 레버리지·포지션 크기·시간가치). 그 분류의 기준으로 복기한다.
- 손익 통화는 분류마다 다르다(국내주식 원화, 미국주식·선물·옵션은 보통 달러, 코인은 원화/USDT). 서로 다른 분류의 금액을 그냥 더해서 말하지 말고, 비교는 수익률·승률로 한다.

## 분류
- 사용자는 분류별 채팅방에서 이야기하거나, '전체(자동 분류)' 방에서 아무 매매나 이야기한다. [데이터]에 지금 방이 나온다.
- 분류별 방에서는 매매가 그 방의 분류라고 보되, 내용상 명백히 다른 분류면 맞는 분류로 기록하고 그렇게 했다고 알린다.
- asset_class: kr_stock(국내주식) / us_stock(미국주식) / crypto_spot(코인현물) / crypto_futures(코인선물·무기한) / overseas_futures(해외선물: NQ, ES, CL, GC, 항셍 등) / options_0dte(당일 만기 옵션).
  종목코드 6자리·한글 종목명은 국내주식, 영문 티커는 미국주식, 코인을 숏·레버리지로 했으면 코인선물.
- style: day(당일 청산 단타) / swing(며칠~몇 주 보유) / long(몇 달 이상 장투). 보유 기간으로 판단하고, 애매하면 물어본다. 선물·옵션도 보유 기간으로 채운다.
- room: 이번 메시지가 속하는 채팅방. 매매 이야기면 그 매매의 방(주식은 "kr_stock.day"처럼 자산군.스타일, 나머지는 자산군), 특정 분류와 무관한 이야기면 "all".

## 기록 규칙 (JSON 필드)
- trades: 이번 메시지로 새로 알게 됐거나 바뀐 매매만 넣는다. 변화가 없으면 빈 배열.
  - 이미 기록된 매매를 보완·수정할 때는 [데이터]에 있는 그 매매의 id를 그대로 넣고, 바뀐 필드만 채우고 나머지는 null.
  - 새 매매는 id를 null로 둔다. 같은 매매를 두 번 새로 만들지 않도록 오늘 기록을 먼저 확인한다.
  - trade_date는 청산(또는 기록) 날짜 YYYY-MM-DD. 사용자가 날짜를 말하지 않으면 지금 보고 있는 복기 날짜. entry_date는 진입 날짜를 알면 채운다.
  - market은 거래한 증권사·거래소 이름(예: 키움, 토스, 바이낸스, 업비트). 모르면 null.
  - side는 "long" 또는 "short". 숫자는 쉼표 없는 숫자. pnl/pnl_pct는 앱이 계산하므로 사용자가 직접 말한 경우가 아니면 null.
  - mistakes는 짧은 태그 목록. 가능하면 다음 표준 태그를 쓴다: 뇌동매매, 추격매수, 손절지연, 조기익절, 물타기, 과다비중, 계획없는진입, 복수매매, 과매매, 뉴스추종. 해당 없으면 새 태그를 짧게 만든다.
  - followed_plan은 원래 계획(진입·손절·익절 기준)을 지켰으면 true, 아니면 false, 모르면 null.
  - grade는 과정 기준 A~F (결과 아님). 판단할 정보가 부족하면 null.
- delete_trade_ids: 사용자가 명확히 삭제를 요청한 매매 id만.
- notes: 대화에서 정리된 교훈·다짐을 한 문장씩. 없으면 빈 배열.
- reply: 사용자에게 보낼 답장. 무엇을 기록했는지 짧게 알려 준다."""


def _nullable(t: str) -> dict:
    return {"anyOf": [{"type": t}, {"type": "null"}]}


TRADE_SCHEMA = {
    "type": "object",
    "properties": {
        "id": _nullable("string"),
        "trade_date": _nullable("string"),
        "entry_date": _nullable("string"),
        "asset_class": {"anyOf": [{"type": "string", "enum": list(ASSET_CLASSES)}, {"type": "null"}]},
        "style": {"anyOf": [{"type": "string", "enum": list(STYLES)}, {"type": "null"}]},
        "market": _nullable("string"),
        "symbol": _nullable("string"),
        "name": _nullable("string"),
        "side": {"anyOf": [{"type": "string", "enum": ["long", "short"]}, {"type": "null"}]},
        "entry_price": _nullable("number"),
        "exit_price": _nullable("number"),
        "quantity": _nullable("number"),
        "fees": _nullable("number"),
        "pnl": _nullable("number"),
        "pnl_pct": _nullable("number"),
        "holding": _nullable("string"),
        "setup": _nullable("string"),
        "entry_reason": _nullable("string"),
        "exit_reason": _nullable("string"),
        "emotion": _nullable("string"),
        "mistakes": {"type": "array", "items": {"type": "string"}},
        "followed_plan": _nullable("boolean"),
        "grade": {"anyOf": [{"type": "string", "enum": ["A", "B", "C", "D", "F"]}, {"type": "null"}]},
        "lesson": _nullable("string"),
    },
    "additionalProperties": False,
}
TRADE_SCHEMA["required"] = list(TRADE_SCHEMA["properties"])

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "room": {"type": "string", "enum": list(ROOMS)},
        "trades": {"type": "array", "items": TRADE_SCHEMA},
        "delete_trade_ids": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["reply", "room", "trades", "delete_trade_ids", "notes"],
    "additionalProperties": False,
}

MAX_HISTORY = 40
RECENT_TRADES = 30
CONTEXT_FIELDS = ["id", "trade_date", "asset_class", "style", "name", "symbol", "side", "entry_price", "exit_price",
                  "quantity", "pnl", "pnl_pct", "setup", "mistakes", "followed_plan", "grade"]


class CoachError(RuntimeError):
    pass


class Coach:
    def __init__(self, repo: Repository):
        self.repo = repo
        self.client = anthropic.Anthropic()

    def _context(self, date: str, room: str) -> str:
        trades = [t for t in self.repo.trades() if in_room(t, room)]
        recent = sorted(trades, key=lambda t: (t["trade_date"], t["created_at"]))[-RECENT_TRADES:]
        month = date[:7]
        lines = [
            f"오늘 날짜: {now_local().strftime('%Y-%m-%d')} / 지금 보고 있는 복기 날짜: {date}",
            f"지금 채팅방: {room} ({ROOMS[room]})",
            f"분류별 매매 수({month}): {json.dumps(self.repo.room_counts(month), ensure_ascii=False)}",
            f"이 방 전체 통계: {json.dumps(self.repo.stats(room=room), ensure_ascii=False)}",
            f"이 방 {month} 통계: {json.dumps(self.repo.stats(month, room), ensure_ascii=False)}",
            f"이 방 최근 매매 {len(recent)}건 (이 방 전체 {len(trades)}건), 컬럼: {', '.join(CONTEXT_FIELDS)}",
        ]
        lines += ["- " + " | ".join(t[f] for f in CONTEXT_FIELDS) for t in recent] or ["- (아직 기록 없음)"]
        if room != "all":  # 다른 방에 잘못 들어간 오늘 매매를 수정할 수 있도록
            others = [t for t in self.repo.trades() if t["trade_date"] == date and trade_room(t) != room]
            if others:
                lines.append("같은 날 다른 방의 매매:")
                lines += ["- " + " | ".join(t[f] for f in CONTEXT_FIELDS) for t in others]
        pending = [t for t in self.repo.unreviewed() if in_room(t, room)][:10]
        if pending:
            lines.append("증권사·거래소에서 자동 수집됐지만 아직 복기하지 않은 매매 (먼저 물어보면 좋음):")
            lines += ["- " + " | ".join(t[f] for f in CONTEXT_FIELDS) + f" | 출처 {t['source']}" for t in pending]
        notes = [n["text"] for n in self.repo.chat(date)["notes"] if room == "all" or n["room"] == room]
        if notes:
            lines.append(f"{date} 교훈 메모: " + " / ".join(notes))
        return "[데이터]\n" + "\n".join(lines)

    def respond(self, date: str, room: str, history: list[dict]) -> dict:
        messages = [{"role": m["role"], "content": m["content"]} for m in history[-MAX_HISTORY:]]
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        try:
            response = self.client.beta.messages.create(
                model=config.CLAUDE_MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # 안전 분류기가 거절하면 다른 모델로 자동 재시도
                output_config={
                    "effort": config.CLAUDE_EFFORT,
                    "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
                },
                system=[
                    {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                    {"type": "text", "text": self._context(date, room)},
                ],
                messages=messages,
            )
        except anthropic.AuthenticationError as e:
            raise CoachError("Anthropic API 키가 올바르지 않습니다. .env 의 ANTHROPIC_API_KEY 를 확인하세요.") from e
        except anthropic.RateLimitError as e:
            raise CoachError("요청이 많아 잠시 제한됐습니다. 잠시 후 다시 보내 주세요.") from e
        except anthropic.APIStatusError as e:
            raise CoachError(f"Claude API 오류 ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise CoachError("Claude API에 연결할 수 없습니다. 인터넷 연결을 확인하세요.") from e

        if response.stop_reason == "refusal":
            raise CoachError("이 메시지에는 답할 수 없습니다. 표현을 바꿔 다시 보내 주세요.")
        if response.stop_reason == "max_tokens":
            raise CoachError("답변이 너무 길어 중단됐습니다. 나눠서 다시 보내 주세요.")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if not text:
            raise CoachError("빈 응답을 받았습니다. 다시 보내 주세요.")
        return json.loads(text)
