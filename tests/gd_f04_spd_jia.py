"""glassdraw-04 · 甲（结批后禁手改，事务内原子）失败测。

复现夹具：机次已结批，拉速仍被改成十八。
失红点：
  1. 炉温机次服务在结批后仍接受改速写入；
  2. 缺拉速版本与结批快照，正式拉速版本可能被覆盖；
  3. 缺编年审计留痕与改速人；
  4. 总览看板的结批锁速统计缺失；
  5. 退火曲线段速未随正式拉速同事务联动。

正确性口径：甲。结批之后的拉速改写只允许发生在同一数据库事务内部，
失败时正式拉速版本零改；不做影子修订匣，两套口径不混用。
"""
from __future__ import annotations

import pytest

from gd_f04_common import (
    audit_items,
    auth_headers,
    close_run,
    create_run,
    patch_speed,
    run_detail,
    client,
)


def _edit_and_close(headers: dict, speed: float = 12.0, edited: float | None = None) -> dict:
    run = create_run(headers, speed=speed)
    detail = run_detail(headers, run["id"])
    if edited is not None:
        resp = patch_speed(headers, run["id"], edited, expected_version=detail["speed_version"])
        assert resp.status_code == 200, resp.text
        detail = run_detail(headers, run["id"])
    assert close_run(headers, run["id"])["ok"] is True
    return {**run_detail(headers, run["id"]), "_expected_version": detail["speed_version"]}


def test_closed_batch_speed_stays_at_close_value():
    headers = auth_headers()
    run = _edit_and_close(headers, speed=12.0, edited=15.0)

    assert run["batch_status"] == "closed"
    assert run["speed_locked"] is True
    assert run["effective_draw_speed_mm_min"] == 15.0

    resp = patch_speed(headers, run["id"], 18.0, expected_version=run["speed_version"])
    assert resp.status_code in (400, 403, 409), resp.text

    after = run_detail(headers, run["id"])
    assert after["effective_draw_speed_mm_min"] == 15.0, "结批拉速必须停在结批数字上"
    assert after["draw_speed_mm_min"] == 15.0, "正式拉速列不得被手改值写脏"
    assert after["speed_version"] == run["speed_version"], "失败时正式拉速版本零改"

    rejected = [e for e in audit_items(headers, run["id"]) if e["event_type"] == "speed_rejected"]
    assert rejected, "结批后改速失败必须留下编年审计"
    assert {e["actor_id"] for e in rejected} == {1}


def test_stale_version_conflict_leaves_official_version_untouched():
    headers = auth_headers()
    run = create_run(headers, speed=12.0)
    before = run_detail(headers, run["id"])

    resp = patch_speed(headers, run["id"], 18.0, expected_version=99)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["current_speed"] == before["effective_draw_speed_mm_min"]

    after = run_detail(headers, run["id"])
    assert after["effective_draw_speed_mm_min"] == before["effective_draw_speed_mm_min"]
    assert after["draw_speed_mm_min"] == before["draw_speed_mm_min"]
    assert after["speed_version"] == before["speed_version"]

    assert any(e["event_type"] == "speed_conflict" for e in audit_items(headers, run["id"]))


def test_speed_edit_moves_anneal_segments_in_same_transaction():
    headers = auth_headers()
    run = create_run(headers, speed=12.0)
    resp = client.put(
        f"/api/v1/anneal/runs/{run['id']}/segments",
        headers=headers,
        json={
            "segment_no": 1,
            "hold_minutes": 30,
            "setpoint_celsius": 500,
            "cool_rate_c_per_min": 0.6,
            "segment_status": "pending",
            "fan_feedback_ok": 1,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["segment"]["draw_speed_mm_min"] == 12.0

    detail = run_detail(headers, run["id"])
    resp = patch_speed(headers, run["id"], 15.0, expected_version=detail["speed_version"])
    assert resp.status_code == 200, resp.text

    curve = client.get(f"/api/v1/anneal/runs/{run['id']}/curves", headers=headers)
    assert curve.status_code == 200, curve.text
    assert curve.json()["items"][0]["draw_speed_mm_min"] == 15.0, "退火曲线段速须跟着正式拉速同事务换速"


def test_close_snapshot_records_speed_and_actor():
    op = auth_headers()
    qc = auth_headers("qc02", "qc02")
    run = create_run(op, speed=12.0)
    assert close_run(qc, run["id"])["ok"] is True

    detail = run_detail(qc, run["id"])
    assert detail["effective_draw_speed_mm_min"] == 12.0
    assert detail["speed_locked"] is True

    closed_events = [e for e in audit_items(qc, run["id"]) if e["event_type"] == "batch_closed"]
    assert closed_events, "结批必须留下编年留痕"
    assert {e["actor_id"] for e in closed_events} == {2}, "结批留痕须记录实际操作人"


def test_dashboard_reports_frozen_closed_speeds():
    headers = auth_headers()
    run = _edit_and_close(headers, speed=12.0, edited=15.0)

    stats = client.get("/api/v1/furnace/stats", headers=headers)
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert "closed_speed_frozen_runs" in body, "总览看板须能看见结批锁速机次"
    assert body["closed_speed_frozen_runs"] >= 1

    listed = client.get("/api/v1/furnace/runs", headers=headers).json()["items"]
    row = next(r for r in listed if r["id"] == run["id"])
    assert row["batch_status"] == "closed"
    assert bool(row["speed_locked"]) is True
    assert row["effective_draw_speed_mm_min"] == 15.0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
