"""glassdraw-04 · 争用失败测：两会话同时改拉速，不能都写成生效值。

正确性口径：甲。同版本并发只允许一个事务拿到生效版本，另一个拿版本冲突；
结批与改速交错时，结批赢则正式拉速停在结批快照。
"""
from __future__ import annotations

import pytest

from gd_f04_common import auth_headers, create_run, run_detail
from race_gd_f04_spd import race_speed_patch


def test_concurrent_speed_edits_single_effective_version():
    headers = auth_headers()
    run = create_run(headers, speed=12.0)
    version = run_detail(headers, run["id"])["speed_version"]

    from backend.main import app

    responses = race_speed_patch(run["id"], [16.0, 20.0], version, headers, app)
    statuses = [r.status_code for r in responses]
    successes = [r for r in responses if r.status_code == 200]
    conflicts = [r for r in responses if r.status_code == 409]

    assert len(successes) == 1, f"只允许一个会话拿到生效版本，实际状态={statuses}"
    assert len(conflicts) == 1, f"后到会话须拿版本冲突，实际状态={statuses}"

    after = run_detail(headers, run["id"])
    winner_speed = successes[0].json()["run"]["effective_draw_speed_mm_min"]
    assert after["effective_draw_speed_mm_min"] == winner_speed
    assert after["draw_speed_mm_min"] == winner_speed
    assert after["speed_version"] == version + 1, "一次成功改速只推进一个正式版本"

    loser_speed = conflicts[0].json()["detail"]["current_speed"]
    assert loser_speed == winner_speed, "冲突响应须回传当前生效拉速供前端对齐"


def test_concurrent_close_and_speed_edit_keeps_close_snapshot():
    headers = auth_headers()
    run = create_run(headers, speed=12.0)
    version = run_detail(headers, run["id"])["speed_version"]

    from concurrent.futures import ThreadPoolExecutor
    import threading

    from fastapi.testclient import TestClient

    from backend.main import app

    gate = threading.Barrier(2, timeout=10)

    def speed_worker():
        c = TestClient(app)
        gate.wait(timeout=10)
        return c.patch(
            f"/api/v1/furnace/runs/{run['id']}/speed",
            headers=headers,
            json={"draw_speed_mm_min": 18.0, "expected_version": version},
        )

    def close_worker():
        c = TestClient(app)
        gate.wait(timeout=10)
        return c.post(f"/api/v1/furnace/runs/{run['id']}/close", headers=headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        speed_resp, close_resp = [
            f.result(timeout=30) for f in (pool.submit(speed_worker), pool.submit(close_worker))
        ]

    after = run_detail(headers, run["id"])
    assert close_resp.status_code == 200, close_resp.text
    assert after["batch_status"] == "closed"
    if speed_resp.status_code == 200:
        # 改速先赢：结批快照吸收该生效值
        assert after["effective_draw_speed_mm_min"] == 18.0
        assert after["draw_speed_mm_min"] == 18.0
    else:
        # 结批先赢：十八被拒，正式值停在十二
        assert speed_resp.status_code == 409, speed_resp.text
        assert after["effective_draw_speed_mm_min"] == 12.0
        assert after["draw_speed_mm_min"] == 12.0
        assert after["speed_version"] == version


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
