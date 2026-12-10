"""计划偏差的纯函数测试（对应设计 v2.1 第八章）"""
from __future__ import annotations

from app.services.eng.plan import DAY_MS as DAY
from app.services.eng.plan import deviation, summary


def stages():
    return [
        {"stage": "developed", "plan_from_ms": 0, "plan_to_ms": 45 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 1, "unit": "m"},
        {"stage": "drilled", "plan_from_ms": 45 * DAY, "plan_to_ms": 75 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 1, "unit": "m"},
        {"stage": "blasted", "plan_from_ms": 75 * DAY, "plan_to_ms": 76 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 1, "unit": "m3"},
        {"stage": "mucking", "plan_from_ms": 76 * DAY, "plan_to_ms": 121 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 30000, "unit": "t"},
        {"stage": "filling", "plan_from_ms": 121 * DAY, "plan_to_ms": 136 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 500, "unit": "m3"},
        {"stage": "cured", "plan_from_ms": 136 * DAY, "plan_to_ms": 156 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 1, "unit": "m3"},
        {"stage": "closed", "plan_from_ms": 156 * DAY, "plan_to_ms": 156 * DAY,
         "progress_from": 0, "progress_to": 1, "planned_total": 1, "unit": "m"},
    ]


def test_on_plan_when_progress_matches():
    actual = {"stage": "mucking", "progress": 24 / 45}
    result = deviation(actual, stages(), 100 * DAY)
    assert result["available"]
    assert result["direction"] == "on_plan"
    assert abs(result["deviation_days"]) < 0.5
    assert abs(result["quantity_deviation"]) < 1.0


def test_ahead_when_progress_higher():
    actual = {"stage": "mucking", "progress": 0.62}
    result = deviation(actual, stages(), 100 * DAY)
    assert result["direction"] == "ahead"
    assert result["deviation_days"] < -1
    assert result["quantity_deviation"] < 0


def test_behind_when_progress_lower():
    actual = {"stage": "mucking", "progress": 0.40}
    result = deviation(actual, stages(), 100 * DAY)
    assert result["direction"] == "behind"
    assert abs(result["deviation_days"] - 6.0) < 0.5
    # (53.3% - 40%) × 30000 ≈ 3999 t 缺口
    assert 3800 < result["quantity_deviation"] < 4200


def test_completed_compares_close_dates():
    actual = {"stage": "closed", "progress": 1.0, "valid_from_ms": 160 * DAY}
    result = deviation(actual, stages(), 200 * DAY)
    assert result["direction"] == "behind"
    assert result["deviation_days"] == 4.0


def test_not_started_is_not_counted():
    actual = {"stage": "planned", "progress": 0.0}
    result = deviation(actual, stages(), -10 * DAY)
    assert result["direction"] == "not_started"
    assert result["deviation_days"] > 0


def test_summary_excludes_completed_and_not_started():
    items = [
        {"available": True, "stage": "mucking", "direction": "behind", "deviation_days": 10},
        {"available": True, "stage": "mucking", "direction": "ahead", "deviation_days": -4},
        {"available": True, "stage": "closed", "direction": "behind", "deviation_days": 30},
        {"available": True, "stage": "planned", "direction": "not_started", "deviation_days": 5},
    ]
    result = summary(items)
    assert result["active"] == 2
    assert result["behind"] == 1
    assert result["ahead"] == 1
    assert result["completed"] == 1
    assert result["not_started"] == 1
    assert result["avg_abs_deviation_days"] == 7.0
