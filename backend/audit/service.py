from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend.db.connection import UTC_FMT, fetch_all

EVENT_LABELS = {
    "batch_closed": "机次结批",
    "speed_updated": "拉速改写",
    "speed_rejected": "结批后改速被拒",
    "speed_conflict": "拉速版本冲突",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime(UTC_FMT)


def record(
    conn: sqlite3.Connection,
    event_type: str,
    actor_id: int | None,
    run_id: int | None,
    payload: dict[str, Any] | None = None,
) -> None:
    """写入编年留痕。传入既有连接，使留痕与业务改写落在同一事务内。"""
    conn.execute(
        "INSERT INTO audit_events (run_id, event_type, actor_id, payload_json, created_at)"
        " VALUES (?,?,?,?,?)",
        (run_id, event_type, actor_id, json.dumps(payload or {}, ensure_ascii=False), _utc_now()),
    )


def list_for_run(conn: sqlite3.Connection, run_id: int) -> list[dict[str, Any]]:
    rows = fetch_all(
        conn,
        "SELECT * FROM audit_events WHERE run_id = ? ORDER BY id DESC",
        (run_id,),
    )
    for row in rows:
        try:
            row["payload"] = json.loads(row.pop("payload_json") or "{}")
        except ValueError:
            row["payload"] = {}
        row["event_label"] = EVENT_LABELS.get(row["event_type"], row["event_type"])
    return rows
