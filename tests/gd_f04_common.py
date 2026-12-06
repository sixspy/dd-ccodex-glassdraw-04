"""glassdraw-04 共用夹具：登录、建机次/结批、改速、审计读取。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def auth_headers(username: str = "op01", password: str = "op01") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def create_run(headers: dict[str, str], speed: float = 12.0, lane: str = "一号线") -> dict:
    resp = client.post(
        "/api/v1/furnace/runs",
        headers=headers,
        json={
            "furnace_lane": lane,
            "target_celsius": 1210.0,
            "draw_speed_mm_min": speed,
            "notes": "glassdraw-04 夹具",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["run"]


def close_run(headers: dict[str, str], run_id: int) -> dict:
    resp = client.post(f"/api/v1/furnace/runs/{run_id}/close", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def run_detail(headers: dict[str, str], run_id: int) -> dict:
    resp = client.get(f"/api/v1/furnace/runs/{run_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def audit_items(headers: dict[str, str], run_id: int) -> list[dict]:
    resp = client.get(f"/api/v1/furnace/runs/{run_id}/audit", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def patch_speed(headers: dict[str, str], run_id: int, speed: float, expected_version: int | None = None):
    body: dict = {"draw_speed_mm_min": speed}
    if expected_version is not None:
        body["expected_version"] = expected_version
    return client.patch(f"/api/v1/furnace/runs/{run_id}/speed", headers=headers, json=body)
