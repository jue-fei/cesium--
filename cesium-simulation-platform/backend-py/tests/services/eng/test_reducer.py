"""归约器与状态解析的纯函数测试（不依赖数据库）

覆盖设计 v2.1 的关键约定：
- 累计值换算进度、跨阶段进度归零；
- 阶段只前进、未知类型跳过、超采记违规；
- 按有效时间排序（补录事件插回原位）；
- 更正是"插入改值点"，不删除后续事实；
- 末段开区间、跨阶段不插值。
"""
from __future__ import annotations

from app.services.eng.reducer import fold, resolve

DAY = 86400 * 1000


def stope():
    return {
        "id": "S1",
        "type": "stope",
        "attrs": {"design_t": 1000.0, "void_m3": 500.0, "height_m": 50.0},
        "geom_params": {},
    }


_SEQ = [0]


def ev(event_type: str, day: float, payload=None, event_id=None):
    _SEQ[0] += 1
    return {
        "seq": _SEQ[0],
        "event_id": event_id or f"{event_type}-{day}",
        "object_id": "S1",
        "type": event_type,
        "ts_ms": int(day * DAY),
        "payload": payload or {},
        "source": "seed",
        "data_quality": "demo",
        "recorded_at_ms": int(day * DAY),
    }


def lifecycle():
    return [
        ev("eng:stope:plan", -5),
        ev("eng:stope:develop", 0, {"progress": 0.0}),
        ev("eng:stope:develop", 45, {"progress": 1.0}),
        ev("eng:stope:drill", 45, {"progress": 0.0}),
        ev("eng:stope:drill", 75, {"progress": 1.0}),
        ev("eng:stope:blast", 75, {"progress": 1.0, "void_m3": 500}),
        ev("eng:stope:muck", 76, {"cum_t": 0}),
        ev("eng:stope:muck", 100, {"cum_t": 500}),
    ]


def test_cumulative_and_stage_reset():
    rows, violations = fold(stope(), lifecycle())
    assert not violations

    at = resolve(rows, int(60 * DAY))
    assert at["stage"] == "drilled"
    assert 0.4 < at["progress"] < 0.6

    at = resolve(rows, int(90 * DAY))
    assert at["stage"] == "mucking"
    assert 0.2 < at["progress"] < 0.4


def test_backward_stage_ignored():
    events = lifecycle() + [ev("eng:stope:develop", 110, {"progress": 1.0})]
    rows, violations = fold(stope(), events)
    assert resolve(rows, int(112 * DAY))["stage"] == "mucking"
    assert any(v["kind"] == "backward_stage" for v in violations)


def test_unknown_type_skipped():
    rows, violations = fold(stope(), lifecycle() + [ev("eng:nope", 120)])
    assert any(v["kind"] == "unknown_type" for v in violations)
    assert resolve(rows, int(121 * DAY))["stage"] == "mucking"


def test_over_muck_clamped_and_reported():
    events = lifecycle() + [ev("eng:stope:muck", 120, {"cum_t": 1100})]
    rows, violations = fold(stope(), events)
    assert any(v["kind"] == "over_muck" for v in violations)
    assert resolve(rows, int(121 * DAY))["progress"] <= 1.0


def test_events_sorted_by_valid_time():
    shuffled = list(reversed(lifecycle()))
    rows, violations = fold(stope(), shuffled)
    assert not violations
    assert resolve(rows, int(60 * DAY))["stage"] == "drilled"


def test_correction_inserts_point_without_dropping_later_facts():
    events = lifecycle() + [
        {
            "event_id": "corr-1",
            "object_id": "S1",
            "type": "eng:correct",
            "ts_ms": int(110 * DAY),
            "eff_from_ms": int(85 * DAY),
            "payload": {"stage": "mucking", "progress_from": 0.2},
            "source": "correct",
            "data_quality": "reported",
            "recorded_at_ms": int(110 * DAY),
        }
    ]
    rows, violations = fold(stope(), events)
    assert not violations
    # 更正前（85 天前）仍是原值
    assert 0.0 < resolve(rows, int(80 * DAY))["progress"] < 0.2
    # 85 天后被改成 0.2，再向 100 天的 0.5 插值
    after = resolve(rows, int(90 * DAY))
    assert 0.25 < after["progress"] < 0.35
    # 100 天之后的事实（1.0）仍在
    assert abs(resolve(rows, int(105 * DAY))["progress"] - 0.5) < 1e-9


def test_last_interval_is_open_ended():
    rows, _ = fold(stope(), lifecycle())
    late = resolve(rows, int(999 * DAY))
    assert late["stage"] == "mucking"
    assert abs(late["progress"] - 0.5) < 1e-9


def test_cross_stage_does_not_interpolate():
    rows, _ = fold(stope(), lifecycle())
    # 落矿 75 → 出矿 76 之间，跨阶段，不插值
    at = resolve(rows, int(75.5 * DAY))
    assert at["stage"] == "blasted"
    assert at["progress"] == 1.0
