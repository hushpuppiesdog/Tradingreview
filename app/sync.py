"""체결 내역 수집 → 드라이브 저장 → 매매로 묶기 → 원장 반영.

흐름 (CSV 업로드든 API 연동이든 동일):
  1) 체결(Execution)을 출처별 `executions/<출처>.csv` 에 중복 없이 누적
  2) 그 출처의 전체 체결로 왕복 매매를 다시 계산 (결정적 id → 몇 번 돌려도 같은 결과)
  3) 원장에 반영. 분류(자산군·스타일)는 원장 쪽 규칙이 자동으로 채움
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading

from . import config
from .importers import CONNECTORS, EXECUTION_FIELDS, Execution, match_round_trips
from .repository import Repository, now_local

STATE_PATH = "executions/_sync_state.json"


def _path(source: str) -> str:
    safe = re.sub(r"[^\w가-힣.-]+", "_", source).strip("_") or "unknown"
    return f"executions/{safe}.csv"


class SyncService:
    def __init__(self, repo: Repository):
        self.repo = repo
        self._lock = threading.Lock()

    # ---------- 체결 저장 ----------
    def _load(self, source: str) -> list[Execution]:
        text = self.repo.storage.read_text(_path(source))
        if not text:
            return []
        return [Execution.from_row(r) for r in csv.DictReader(io.StringIO(text.lstrip("﻿")))]

    def _save(self, source: str, execs: list[Execution]) -> None:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=EXECUTION_FIELDS, lineterminator="\n")
        w.writeheader()
        for e in sorted(execs, key=lambda e: (e.time, e.exec_id)):
            w.writerow(e.to_row())
        self.repo.storage.write_text(_path(source), "﻿" + buf.getvalue())

    def ingest(self, execs: list[Execution]) -> dict:
        """체결 목록을 반영. 반환: 새 체결 수, 새 매매 수, 갱신 매매 수, 보유 중(미청산) 종목 수."""
        result = {"new_executions": 0, "added": 0, "updated": 0, "open_positions": 0}
        with self._lock:
            by_source: dict[str, list[Execution]] = {}
            for e in execs:
                by_source.setdefault(e.source, []).append(e)
            for source, incoming in by_source.items():
                stored = self._load(source)
                known = {e.exec_id for e in stored}
                fresh = [e for e in incoming if e.exec_id not in known]
                if not fresh:
                    continue
                stored += fresh
                self._save(source, stored)
                trades = match_round_trips(stored)
                added, updated = self.repo.upsert_imported(trades)
                result["new_executions"] += len(fresh)
                result["added"] += added
                result["updated"] += updated
                net: dict[str, float] = {}
                for e in stored:
                    net[e.symbol] = net.get(e.symbol, 0.0) + (e.quantity if e.side == "buy" else -e.quantity)
                result["open_positions"] += sum(1 for q in net.values() if abs(q) > 1e-9)
        return result

    # ---------- API 연동 ----------
    def _state(self) -> dict:
        text = self.repo.storage.read_text(STATE_PATH)
        return json.loads(text) if text else {}

    def connectors(self) -> list[dict]:
        state = self._state()
        return [{"id": c.id, "label": c.label, "configured": c.configured(),
                 "last_sync": state.get(c.id, {}).get("last_sync"),
                 "status": state.get(c.id, {}).get("status", "")} for c in CONNECTORS]

    def sync_all(self) -> list[dict]:
        state = self._state()
        report = []
        for c in CONNECTORS:
            if not c.configured():
                continue
            entry = state.setdefault(c.id, {})
            started = now_local().isoformat(timespec="seconds")
            try:
                res = self.ingest(c.fetch(entry.get("last_sync")))
                entry.update(last_sync=started, status="ok")
                report.append({"id": c.id, "label": c.label, **res})
            except NotImplementedError as e:
                entry["status"] = "준비 중"
                report.append({"id": c.id, "label": c.label, "error": str(e)})
            except Exception as e:  # 한 곳이 실패해도 나머지는 계속
                entry["status"] = f"오류: {e}"
                report.append({"id": c.id, "label": c.label, "error": str(e)})
        if report:
            self.repo.storage.write_text(STATE_PATH, json.dumps(state, ensure_ascii=False, indent=2))
        return report

    def start_background(self) -> None:
        """SYNC_INTERVAL_MIN > 0 이고 설정된 연동이 있으면 주기적으로 자동 수집."""
        minutes = config.SYNC_INTERVAL_MIN
        if minutes <= 0 or not any(c.configured() for c in CONNECTORS):
            return

        def loop():
            while True:
                try:
                    self.sync_all()
                except Exception as e:  # 백그라운드 실패가 서버를 멈추지 않게
                    print(f"[자동 수집 오류] {e}")
                stop.wait(minutes * 60)

        stop = threading.Event()
        threading.Thread(target=loop, daemon=True, name="trade-sync").start()
