from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.audit import service as audit_svc
from backend.db.connection import (
    UTC_FMT,
    fetch_all,
    fetch_one,
    get_connection,
    immediate_transaction,
)
from backend.stubs.registry import run_cut_checks

MIN_FURNACE_CELSIUS = 1180.0


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime(UTC_FMT)


def _effective_speed(run: dict[str, Any]) -> float:
    value = run.get("effective_draw_speed_mm_min")
    if value is None:
        value = run.get("draw_speed_mm_min", 0.0)
    return float(value)


def _speed_version(run: dict[str, Any]) -> int:
    return int(run.get("speed_version") or 1)


def enrich_run(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """把结批锁速与生效拉速整理成前端可直接展示的字段。"""
    if row is None:
        return None
    row = dict(row)
    row["effective_draw_speed_mm_min"] = _effective_speed(row)
    row["speed_version"] = _speed_version(row)
    row["speed_locked"] = str(row.get("batch_status")) == "closed"
    return row


def list_runs(status: str | None = None) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        if status:
            rows = fetch_all(
                conn,
                "SELECT * FROM furnace_runs WHERE batch_status = ? ORDER BY id DESC",
                (status,),
            )
        else:
            rows = fetch_all(conn, "SELECT * FROM furnace_runs ORDER BY id DESC LIMIT 200")
        return [enrich_run(row) for row in rows]  # type: ignore[misc]
    finally:
        conn.close()


def get_run(run_id: int) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        return enrich_run(fetch_one(conn, "SELECT * FROM furnace_runs WHERE id = ?", (run_id,)))
    finally:
        conn.close()


def wizard_validate_step(run_id: int | None, step: int, payload: dict[str, Any]) -> dict[str, Any]:
    """多步向导逐步校验：炉_lane → 目标温 → 拉速 → 开次确认。"""
    issues: list[str] = []
    if step == 1:
        lane = str(payload.get("furnace_lane", "")).strip()
        if not lane:
            issues.append("请选择炉 Lane")
        maint = _active_maint_for_lane(lane) if lane else None
        if maint:
            issues.append(f"检修牌未摘：{maint['plate_code']}")
    elif step == 2:
        target = float(payload.get("target_celsius", 0))
        if target < MIN_FURNACE_CELSIUS:
            issues.append(f"目标炉温不得低于 {MIN_FURNACE_CELSIUS}℃")
    elif step == 3:
        speed = float(payload.get("draw_speed_mm_min", 0))
        if speed <= 0 or speed > 40:
            issues.append("拉速须在 0～40 mm/min 合理区间")
        if run_id:
            run = get_run(run_id)
            if run and run["speed_locked"]:
                issues.append(
                    f"机次已结批，拉速锁定在 {run['effective_draw_speed_mm_min']} mm/min，禁止手改"
                )
    elif step == 4:
        peak = payload.get("actual_peak_celsius")
        if peak is not None and float(peak) < MIN_FURNACE_CELSIUS:
            issues.append("炉温未达线，禁止开拉管机次")
    return {"step": step, "ok": not issues, "issues": issues}


def create_run_draft(payload: dict[str, Any], operator_id: int) -> dict[str, Any]:
    conn = get_connection()
    try:
        code = payload.get("run_code") or _next_run_code(conn)
        lane = payload["furnace_lane"]
        maint = _active_maint_for_lane(lane)
        if maint:
            return {"ok": False, "reason": "检修牌未摘禁开拉管机次", "plate": maint}
        cuts = run_cut_checks("open_draw_run", {"lane": lane, "target_celsius": payload.get("target_celsius", 0)})
        blocking = [c for c in cuts if c.get("block")]
        if blocking:
            return {"ok": False, "cuts": blocking}
        speed = float(payload.get("draw_speed_mm_min", 12.0))
        conn.execute(
            "INSERT INTO furnace_runs (run_code, furnace_lane, target_celsius, draw_speed_mm_min,"
            " effective_draw_speed_mm_min, speed_version, batch_status, maint_plate_on, operator_id,"
            " notes, opened_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                code,
                lane,
                float(payload["target_celsius"]),
                speed,
                speed,
                1,
                "active",
                0,
                operator_id,
                payload.get("notes", ""),
                _utc_now(),
            ),
        )
        conn.commit()
        row = fetch_one(conn, "SELECT * FROM furnace_runs WHERE run_code = ?", (code,))
        return {"ok": True, "run": enrich_run(row)}
    finally:
        conn.close()


def update_run_speed(
    run_id: int,
    draw_speed: float,
    actor_id: int | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """甲口径：改速只在一个事务里完成；结批后拒绝，失败时正式版本零改。"""
    with immediate_transaction() as conn:
        run = fetch_one(conn, "SELECT * FROM furnace_runs WHERE id = ?", (run_id,))
        if not run:
            return {"ok": False, "code": "missing", "reason": "机次不存在"}

        if str(run.get("batch_status")) == "closed":
            audit_svc.record(
                conn,
                "speed_rejected",
                actor_id,
                run_id,
                {
                    "attempted": float(draw_speed),
                    "expected_version": expected_version,
                    "current_version": _speed_version(run),
                    "frozen_speed": _effective_speed(run),
                },
            )
            return {
                "ok": False,
                "code": "locked",
                "reason": "机次结批后禁手改拉速设定",
                "current_speed": _effective_speed(run),
                "current_version": _speed_version(run),
            }

        current_version = _speed_version(run)
        if expected_version is not None and int(expected_version) != current_version:
            audit_svc.record(
                conn,
                "speed_conflict",
                actor_id,
                run_id,
                {
                    "attempted": float(draw_speed),
                    "expected_version": int(expected_version),
                    "current_version": current_version,
                },
            )
            return {
                "ok": False,
                "code": "conflict",
                "reason": "拉速版本冲突，请按当前生效版本重试",
                "current_speed": _effective_speed(run),
                "current_version": current_version,
            }

        next_version = current_version + 1
        conn.execute(
            "UPDATE furnace_runs SET draw_speed_mm_min = ?, effective_draw_speed_mm_min = ?,"
            " speed_version = ? WHERE id = ?",
            (float(draw_speed), float(draw_speed), next_version, run_id),
        )
        # 退火曲线段速与正式拉速同事务换速，避免曲线仍按旧速走。
        conn.execute(
            "UPDATE anneal_curves SET draw_speed_mm_min = ? WHERE run_id = ?",
            (float(draw_speed), run_id),
        )
        audit_svc.record(
            conn,
            "speed_updated",
            actor_id,
            run_id,
            {
                "from": _effective_speed(run),
                "to": float(draw_speed),
                "version": next_version,
                "expected_version": expected_version,
            },
        )
        row = fetch_one(conn, "SELECT * FROM furnace_runs WHERE id = ?", (run_id,))
        return {"ok": True, "run": enrich_run(row)}


def close_run_batch(run_id: int, actor_id: int | None = None) -> dict[str, Any]:
    """结批即冻结：把当时生效拉速写成结批快照，留编年留痕。"""
    with immediate_transaction() as conn:
        run = fetch_one(conn, "SELECT * FROM furnace_runs WHERE id = ?", (run_id,))
        if not run:
            return {"ok": False, "reason": "机次不存在"}
        frozen = _effective_speed(run)
        conn.execute(
            "UPDATE furnace_runs SET batch_status = 'closed', closed_at = ?,"
            " effective_draw_speed_mm_min = ? WHERE id = ?",
            (_utc_now(), frozen, run_id),
        )
        audit_svc.record(
            conn,
            "batch_closed",
            actor_id,
            run_id,
            {"frozen_speed": frozen, "speed_version": _speed_version(run)},
        )
        return {"ok": True, "frozen_speed": frozen}


def list_audit(run_id: int) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        return audit_svc.list_for_run(conn, run_id)
    finally:
        conn.close()


def record_peak_temperature(run_id: int, peak: float) -> dict[str, Any]:
    if peak < MIN_FURNACE_CELSIUS:
        return {"ok": False, "reason": "炉温未达线禁开拉管机次", "peak": peak}
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE furnace_runs SET actual_peak_celsius = ? WHERE id = ?",
            (peak, run_id),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


def _next_run_code(conn) -> str:
    cur = conn.execute("SELECT COUNT(*) AS c FROM furnace_runs")
    n = int(cur.fetchone()["c"]) + 1
    return f"FR-{datetime.now().strftime('%Y%m%d')}-{n:04d}"


def _active_maint_for_lane(lane: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        return fetch_one(
            conn,
            "SELECT * FROM maint_plates WHERE furnace_lane = ? AND active = 1 LIMIT 1",
            (lane,),
        )
    finally:
        conn.close()


def dashboard_furnace_stats() -> dict[str, Any]:
    conn = get_connection()
    try:
        active = fetch_one(conn, "SELECT COUNT(*) AS c FROM furnace_runs WHERE batch_status = 'active'")
        closed = fetch_one(conn, "SELECT COUNT(*) AS c FROM furnace_runs WHERE batch_status = 'closed'")
        frozen = fetch_one(
            conn,
            "SELECT COUNT(*) AS c FROM furnace_runs WHERE batch_status = 'closed'"
            " AND effective_draw_speed_mm_min IS NOT NULL",
        )
        below = fetch_one(
            conn,
            "SELECT COUNT(*) AS c FROM furnace_runs WHERE actual_peak_celsius IS NOT NULL "
            "AND actual_peak_celsius < ?",
            (MIN_FURNACE_CELSIUS,),
        )
        return {
            "active_runs": active["c"] if active else 0,
            "closed_runs": closed["c"] if closed else 0,
            "closed_speed_frozen_runs": frozen["c"] if frozen else 0,
            "below_line_runs": below["c"] if below else 0,
            "min_line_celsius": MIN_FURNACE_CELSIUS,
        }
    finally:
        conn.close()
