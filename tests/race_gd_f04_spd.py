"""glassdraw-04 争用夹具：两个独立会话在同一拉速版本上并发改速。"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi.testclient import TestClient


def race_speed_patch(
    run_id: int,
    speeds: list[float],
    expected_version: int,
    headers: dict[str, str],
    app: Any,
) -> list[Any]:
    """两个会话各自建客户端，栅栏同步后同时 PATCH 拉速。"""
    barrier = threading.Barrier(len(speeds), timeout=10)

    def worker(speed: float):
        client = TestClient(app)
        barrier.wait(timeout=10)
        return client.patch(
            f"/api/v1/furnace/runs/{run_id}/speed",
            headers=headers,
            json={"draw_speed_mm_min": speed, "expected_version": expected_version},
        )

    with ThreadPoolExecutor(max_workers=len(speeds)) as pool:
        futures = [pool.submit(worker, speed) for speed in speeds]
        return [future.result(timeout=30) for future in futures]
