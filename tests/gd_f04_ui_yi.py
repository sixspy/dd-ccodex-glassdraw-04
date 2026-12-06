"""glassdraw-04 · 乙（炉温开次向导显示）失败测。

失败测乙看炉温开次向导是否把十八显示成已生效。
夹具：同一机次已结批，正式拉速快照为十二，但脏列里躺着十八；
向导必须展示结批锁定的十二，绝不能把十八显示成生效值。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HARNESS = Path(__file__).resolve().parent / "gd_f04_ui_harness.js"


def _run_harness() -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("本机无 node，界面夹具无法装载")
    out = subprocess.run(
        [node, str(HARNESS), str(ROOT)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_wizard_does_not_show_stale_speed_as_effective():
    payload = _run_harness()
    text = payload["text"]

    closed = payload["closedDesc"]
    assert closed["locked"] is True
    assert closed["editable"] is False
    assert closed["effective"] == 12.0, "结批机次必须展示结批快照"
    assert closed["badge"] == "结批锁速"

    assert "18 mm/min" not in text, "向导不得把结批后手改的十八显示成生效值"
    assert "12 mm/min" in text
    assert "结批锁速" in text

    active = payload["activeDesc"]
    assert active["locked"] is False
    assert active["editable"] is True
    assert active["effective"] == 14.0
    assert "14 mm/min" in text

    assert payload["editCalls"] == [], "仅渲染页面不得自动改速"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
