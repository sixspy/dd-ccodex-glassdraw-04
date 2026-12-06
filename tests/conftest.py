"""glassdraw-04 测试隔离：每个夹具用例一条全新临时库，互不污染。

- 默认库沿用既有冒烟测试的 `data/test_glassdraw.db`，避免改写 test_smoke 的库路径；
- glassdraw-04 的用例在夹具里把 `connection.DB_PATH` 指向 tmp，逐例新建。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("GLASSDRAW_DB", str(ROOT / "data" / "test_glassdraw.db"))

from backend.db import connection  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_gd_f04_db(request, monkeypatch, tmp_path):
    name = request.node.path.name
    if not (name.startswith("gd_f04_spd_") or name.startswith("gd_f04_ui_")):
        return
    db_path = tmp_path / "glassdraw.db"
    monkeypatch.setattr(connection, "DB_PATH", str(db_path))
    connection.init_database(force_seed=True)
