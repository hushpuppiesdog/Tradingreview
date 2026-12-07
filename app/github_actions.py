"""GitHub Actions용 Zero-AI 자동화 CLI.

1) ingest-issue: GitHub Issue Form 본문을 파싱해 매매 원장·일지에 반영하고
   규칙 기반 복기 코멘트 마크다운을 출력한다.
2) generate-report: 원장(ledger/trades.csv)을 분석해 reports/summary.md를 생성한다.

사용 예:
  python -m app.github_actions ingest-issue --data-dir ./data --body-file issue.md --comment-out comment.md
  python -m app.github_actions generate-report --data-dir ./data --out ./data/reports/summary.md
"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from pathlib import Path

from .classify import ASSET_CLASSES, ROOMS, STYLES
from .repository import Repository, _fmt_num, _num, today_str, trade_room
from .rule_coach import build_trade_feedback, format_stats_reply
from .storage import LocalStorage

ASSET_LABEL_TO_CODE = {v: k for k, v in ASSET_CLASSES.items()}
STYLE_LABEL_TO_CODE = {v: k for k, v in STYLES.items()}

ISSUE_LABEL_MAP = {
    "매매 날짜": "trade_date",
    "진입 날짜": "entry_date",
    "자산군": "asset_class",
    "매매 스타일": "style",
    "증권사 / 거래소": "market",
    "종목코드 / 티커": "symbol",
    "종목명": "name",
    "방향": "side",
    "진입가": "entry_price",
    "청산가": "exit_price",
    "수량": "quantity",
    "수수료": "fees",
    "손익 금액 (선택)": "pnl",
    "수익률 % (선택)": "pnl_pct",
    "보유 기간": "holding",
    "셋업 / 전략": "setup",
    "진입 근거": "entry_reason",
    "청산 이유": "exit_reason",
    "당시 감정": "emotion",
    "실수 태그": "mistakes",
    "원래 계획 준수 여부": "followed_plan",
    "과정 등급 (A~F)": "grade",
    "한 줄 교훈": "lesson",
}


def parse_issue_form(body: str) -> dict:
    """GitHub Issue Form(### 라벨\\n\\n값) 마크다운을 trade dict로 변환한다."""
    sections = re.split(r"^###\s+", body.strip(), flags=re.M)
    raw: dict[str, str] = {}
    for sec in sections:
        if not sec.strip():
            continue
        lines = sec.splitlines()
        heading = lines[0].strip()
        val = "\n".join(lines[1:]).strip()
        if val in ("", "_No response_", "자동 분류", "선택 안 함"):
            continue
        raw[heading] = val

    data: dict = {}
    for label, key in ISSUE_LABEL_MAP.items():
        if label not in raw:
            continue
        v = raw[label]
        if key == "asset_class":
            # 예: "국내주식 (kr_stock)" 또는 "국내주식"
            m = re.search(r"\(([a-z0-9_]+)\)", v)
            data[key] = m.group(1) if m else ASSET_LABEL_TO_CODE.get(v, v)
        elif key == "style":
            m = re.search(r"\(([a-z0-9_]+)\)", v)
            data[key] = m.group(1) if m else STYLE_LABEL_TO_CODE.get(v, v)
        elif key == "side":
            data[key] = "short" if any(k in v.lower() for k in ("short", "숏", "매도")) else "long"
        elif key == "followed_plan":
            if any(k in v.lower() for k in ("지킴", "준수", "yes", "y")):
                data[key] = True
            elif any(k in v.lower() for k in ("어김", "위반", "no", "n")):
                data[key] = False
        elif key == "mistakes":
            # 체크박스 리스트(- [X] 뇌동매매) 또는 쉼표/세미콜론 구분 텍스트 모두 지원
            checked = re.findall(r"-\s*\[[xX]\]\s*(.+)", v)
            if checked:
                data[key] = [c.strip() for c in checked]
            elif not re.search(r"-\s*\[\s\]", v):
                data[key] = [x.strip() for x in re.split(r"[,;\n]+", v) if x.strip()]
        elif key == "grade":
            m = re.search(r"\b([ABCDF])\b", v.upper())
            if m:
                data[key] = m.group(1)
        else:
            data[key] = v

    data.setdefault("trade_date", today_str())
    data["source"] = "github-issue"
    return data


def ingest_issue(data_dir: Path, body: str, issue_number: str = "") -> tuple[dict, str]:
    repo = Repository(LocalStorage(data_dir))
    parsed = parse_issue_form(body)
    if issue_number:
        parsed["source_ref"] = f"issue-{issue_number}"
    if not parsed.get("symbol") and not parsed.get("name"):
        raise ValueError("이슈 본문에서 종목코드 또는 종목명을 찾지 못했습니다.")

    saved = repo.upsert_trade(parsed)
    if saved.get("lesson"):
        chat = repo.chat(saved["trade_date"])
        known = {n["text"] for n in chat["notes"]}
        if saved["lesson"] not in known:
            chat["notes"].append({"room": trade_room(saved), "text": saved["lesson"]})
            repo.save_chat(chat)

    room = trade_room(saved)
    stats = repo.stats(None, room)
    feedback = build_trade_feedback(saved, stats, is_new=True)
    month_summary = format_stats_reply(repo, saved["trade_date"][:7], room)

    comment = "\n".join([
        "### ✅ 매매 원장 및 복기 일지 자동 반영 완료 (Zero-AI)",
        "",
        f"- **매매 ID**: `{saved['id']}`",
        f"- **분류 방**: `{ROOMS.get(room, room)}`",
        f"- **원장 경로**: `ledger/trades.csv` / `journal/{saved['trade_date'][:4]}/{saved['trade_date'][5:7]}/{saved['trade_date']}.md`",
        "",
        "#### 🧭 규칙 기반 복기 피드백",
        feedback,
        "",
        "---",
        month_summary,
    ])
    return saved, comment


def _streaks(trades: list[dict]) -> tuple[int, int]:
    max_win = max_loss = cur_win = cur_loss = 0
    for t in sorted(trades, key=lambda x: (x["trade_date"], x["created_at"])):
        p = _num(t.get("pnl"))
        if p is None:
            p = _num(t.get("pnl_pct"))
        if p is None or p == 0:
            continue
        if p > 0:
            cur_win += 1
            cur_loss = 0
            max_win = max(max_win, cur_win)
        else:
            cur_loss += 1
            cur_win = 0
            max_loss = max(max_loss, cur_loss)
    return max_win, max_loss


def generate_report_markdown(data_dir: Path) -> str:
    repo = Repository(LocalStorage(data_dir))
    trades = repo.trades()
    st = repo.stats()

    def fmt(v, suffix=""):
        return "-" if v is None else f"{v}{suffix}"

    lines = [
        "# 📊 매매 복기 자동 리포트 (Zero-AI)",
        "",
        f"> 마지막 갱신: {today_str()} · 외부 AI API 없이 GitHub Actions로 자동 집계",
        "",
        "## 1. 전체 핵심 지표",
        "",
        "| 지표 | 값 |",
        "| --- | --- |",
        f"| 총 매매 수 | {st['trades']}건 |",
        f"| 승률 | {fmt(st['win_rate'], '%')} |",
        f"| 평균 수익률 | {fmt(st['avg_return_pct'], '%')} |",
        f"| 원칙 준수율 | {fmt(st['plan_adherence'], '%')} |",
        f"| 손익비 (PF) | {fmt(st['profit_factor'])} |",
    ]

    max_w, max_l = _streaks(trades)
    if max_w or max_l:
        lines.append(f"| 최대 연승 / 최대 연패 | {max_w}연승 / {max_l}연패 |")

    # 원칙 준수 효과 분석
    y_rows = [t for t in trades if t["followed_plan"] == "Y" and (_num(t["pnl"]) is not None or _num(t["pnl_pct"]) is not None)]
    n_rows = [t for t in trades if t["followed_plan"] == "N" and (_num(t["pnl"]) is not None or _num(t["pnl_pct"]) is not None)]
    if y_rows or n_rows:
        def wr(rows):
            vals = [_num(t["pnl"]) if _num(t["pnl"]) is not None else _num(t["pnl_pct"]) for t in rows]
            vals = [v for v in vals if v is not None]
            return f"{round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1)}%" if vals else "-"

        lines += [
            "",
            "## 2. 원칙 준수 효과 분석",
            "",
            "| 구분 | 매매 수 | 승률 |",
            "| --- | --- | --- |",
            f"| 원칙 준수 (Y) | {len(y_rows)}건 | {wr(y_rows)} |",
            f"| 원칙 위반 (N) | {len(n_rows)}건 | {wr(n_rows)} |",
        ]

    # 분류별 성과
    if st["by_category"]:
        lines += [
            "",
            "## 3. 자산군·스타일별 성과",
            "",
            "| 분류 | 매매 수 | 실현 손익(원화/달러 혼재 주의) |",
            "| --- | --- | --- |",
        ]
        for c in sorted(st["by_category"], key=lambda x: x["count"], reverse=True):
            lines.append(f"| {c['category']} | {c['count']}건 | {_fmt_num(c['pnl'])} |")

    # 월별 추이
    by_month: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        if t["trade_date"]:
            by_month[t["trade_date"][:7]].append(t)
    if by_month:
        lines += [
            "",
            "## 4. 월별 추이",
            "",
            "| 월 | 매매 수 | 승률 | 평균 수익률 | 원칙 준수율 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for m in sorted(by_month.keys(), reverse=True)[:12]:
            ms = repo.stats(m)
            lines.append(
                f"| {m} | {ms['trades']}건 | {fmt(ms['win_rate'], '%')} | {fmt(ms['avg_return_pct'], '%')} | {fmt(ms['plan_adherence'], '%')} |"
            )

    # 자주 하는 실수 TOP 5
    lines += ["", "## 5. 자주 하는 실수 TOP 5", ""]
    if st["top_mistakes"]:
        for m, c in st["top_mistakes"]:
            lines.append(f"- **{m}**: {c}회")
    else:
        lines.append("- 기록된 실수 태그가 없습니다.")

    # 미복기 자동 수집 매매
    pending = repo.unreviewed(10)
    if pending:
        lines += ["", f"## 6. 미복기 자동 수집 매매 ({len(pending)}건)", ""]
        for p in pending:
            lines.append(f"- `{p['trade_date']}` **{p['name'] or p['symbol']}** (`{p['id']}`) · 출처 `{p['source']}` · 손익 `{p['pnl'] or p['pnl_pct'] or '-'}`")

    # 최근 10건
    recent = sorted(trades, key=lambda x: (x["trade_date"], x["created_at"]), reverse=True)[:10]
    if recent:
        lines += [
            "",
            "## 7. 최근 매매 10건",
            "",
            "| 날짜 | 분류 | 종목 | 방향 | 수익률% | 원칙 | 등급 | 실수 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for t in recent:
            lines.append(
                f"| {t['trade_date']} | {ROOMS.get(trade_room(t), '-')} | {t['name'] or t['symbol']} | {t['side']} | {t['pnl_pct'] or '-'} | {t['followed_plan'] or '-'} | {t['grade'] or '-'} | {t['mistakes'] or '-'} |"
            )

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TradingReview GitHub Actions CLI (Zero-AI)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_iss = sub.add_parser("ingest-issue", help="GitHub Issue Form 본문을 원장/일지에 반영")
    p_iss.add_argument("--data-dir", required=True, type=Path)
    p_iss.add_argument("--body-file", required=True, type=Path)
    p_iss.add_argument("--issue-number", default="")
    p_iss.add_argument("--comment-out", type=Path)

    p_rep = sub.add_parser("generate-report", help="원장 기반 자동 통계 리포트 생성")
    p_rep.add_argument("--data-dir", required=True, type=Path)
    p_rep.add_argument("--out", required=True, type=Path)

    args = parser.parse_args(argv)
    if args.cmd == "ingest-issue":
        body = args.body_file.read_text(encoding="utf-8")
        _, comment = ingest_issue(args.data_dir, body, args.issue_number)
        if args.comment_out:
            args.comment_out.parent.mkdir(parents=True, exist_ok=True)
            args.comment_out.write_text(comment, encoding="utf-8")
        else:
            print(comment)
        return 0

    if args.cmd == "generate-report":
        md = generate_report_markdown(args.data_dir)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
