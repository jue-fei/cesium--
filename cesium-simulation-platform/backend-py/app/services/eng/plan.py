"""计划基线与偏差（纯函数）

计划与实际用完全相同的形状：每个阶段一条区间 [plan_from, plan_to]，
进度从 progress_from 到 progress_to，因此 planned(T) 与 actual(T) 可共用
同一个 resolve 公式。

偏差口径（修正了 v2 §8.2 的例子：计划进度单调，"3/15 已 80%、4/2 才 62%"
不可能同时成立）：
- 同阶段：Dp = 计划进度首次达到当前实际进度的日期；
  偏差天数 = (T − Dp) / 天，**正数 = 滞后，负数 = 超前**；
- 量偏差 = (计划进度 − 实际进度) × 阶段计划总量，**正数 = 缺口**；
- 实际阶段领先：偏差 = (该阶段计划开始 − T) / 天（负数）；
- 实际阶段落后：偏差 = (T − 计划当前阶段开始) / 天（正数，保守下界）；
- 已完成：偏差 = (实际完成日 − 计划完成日) / 天；
- 未开工：direction = not_started，不计入平均偏差。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.services.eng.registry import stage_rank

DAY_MS = 86400 * 1000


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def planned_at(stages: List[Dict[str, Any]], t_ms: int) -> Optional[Dict[str, Any]]:
    if not stages:
        return None
    ordered = sorted(stages, key=lambda s: int(s["plan_from_ms"]))

    if t_ms < int(ordered[0]["plan_from_ms"]):
        first = ordered[0]
        return {"stage": first["stage"], "progress": 0.0, "index": 0, "stage_row": first}

    current = ordered[0]
    index = 0
    for i, stage in enumerate(ordered):
        if int(stage["plan_from_ms"]) <= t_ms:
            current = stage
            index = i
        else:
            break

    start = int(current["plan_from_ms"])
    end = int(current["plan_to_ms"])
    p_from = float(current.get("progress_from", 0.0))
    p_to = float(current.get("progress_to", 1.0))
    ratio = 0.0 if end <= start else _clamp01((t_ms - start) / (end - start))
    return {
        "stage": current["stage"],
        "progress": p_from + (p_to - p_from) * ratio,
        "index": index,
        "stage_row": current,
    }


def stage_start(stages: List[Dict[str, Any]], stage: str) -> Optional[int]:
    for row in stages:
        if row["stage"] == stage:
            return int(row["plan_from_ms"])
    return None


def stage_end(stages: List[Dict[str, Any]], stage: str) -> Optional[int]:
    for row in stages:
        if row["stage"] == stage:
            return int(row["plan_to_ms"])
    return None


def first_reach_ms(stage_row: Dict[str, Any], progress: float) -> int:
    start = int(stage_row["plan_from_ms"])
    end = int(stage_row["plan_to_ms"])
    p_from = float(stage_row.get("progress_from", 0.0))
    p_to = float(stage_row.get("progress_to", 1.0))
    if p_to <= p_from:
        return start
    ratio = _clamp01((progress - p_from) / (p_to - p_from))
    return int(round(start + (end - start) * ratio))


def _direction(days: float) -> str:
    if days > 0.5:
        return "behind"
    if days < -0.5:
        return "ahead"
    return "on_plan"


def deviation(
    actual: Dict[str, Any],
    stages: List[Dict[str, Any]],
    t_ms: int,
    object_type: str = "stope",
) -> Dict[str, Any]:
    if not stages:
        return {"available": False, "reason": "no_plan"}

    plan = planned_at(stages, t_ms)
    if plan is None:
        return {"available": False, "reason": "no_plan"}

    actual_stage = str(actual.get("stage") or "planned")
    actual_progress = _clamp01(actual.get("progress") or 0.0)
    plan_stage = str(plan["stage"])
    plan_progress = _clamp01(plan["progress"])
    actual_rank = stage_rank(object_type, actual_stage)
    plan_rank = stage_rank(object_type, plan_stage)

    # 已完成：按完成日期比
    if actual_stage == "closed":
        actual_close = actual.get("valid_from_ms")
        plan_close = stage_end(stages, "closed")
        days = ((actual_close - plan_close) / DAY_MS
                if actual_close and plan_close else 0.0)
        return {
            "available": True,
            "stage": actual_stage,
            "plan_stage": plan_stage,
            "direction": _direction(days),
            "deviation_days": round(days, 2),
            "planned_progress": 1.0,
            "quantity_deviation": 0.0,
            "planned_total": None,
            "unit": None,
        }

    # 未开工：只报"距计划开工还有多少天"，不计入偏差统计
    if actual_stage == "planned":
        start = stage_start(stages, "planned")
        if start is None:
            start = stage_start(stages, "developed")
        days = ((start - t_ms) / DAY_MS) if start is not None else 0.0
        return {
            "available": True,
            "stage": actual_stage,
            "plan_stage": plan_stage,
            "direction": "not_started",
            "deviation_days": round(days, 2),
            "planned_progress": 0.0,
            "quantity_deviation": None,
            "planned_total": None,
            "unit": None,
        }

    total = float(plan.get("stage_row", {}).get("planned_total") or 0.0)
    unit = plan.get("stage_row", {}).get("unit")

    if actual_rank == plan_rank:
        reach = first_reach_ms(plan["stage_row"], actual_progress)
        days = (t_ms - reach) / DAY_MS
        quantity = (plan_progress - actual_progress) * total if total else None
        return {
            "available": True,
            "stage": actual_stage,
            "plan_stage": plan_stage,
            "direction": _direction(days),
            "deviation_days": round(days, 2),
            "planned_progress": round(plan_progress, 6),
            "quantity_deviation": round(quantity, 2) if quantity is not None else None,
            "planned_total": total or None,
            "unit": unit,
        }

    if actual_rank > plan_rank:
        start = stage_start(stages, actual_stage)
        days = ((start if start is not None else t_ms) - t_ms) / DAY_MS
        return {
            "available": True,
            "stage": actual_stage,
            "plan_stage": plan_stage,
            "direction": _direction(days),
            "deviation_days": round(days, 2),
            "planned_progress": 0.0,
            "quantity_deviation": None,
            "planned_total": total or None,
            "unit": unit,
        }

    start = stage_start(stages, plan_stage)
    days = ((t_ms - start) / DAY_MS) if start is not None else 0.0
    return {
        "available": True,
        "stage": actual_stage,
        "plan_stage": plan_stage,
        "direction": _direction(days),
        "deviation_days": round(days, 2),
        "planned_progress": 1.0,
        "quantity_deviation": None,
        "planned_total": total or None,
        "unit": unit,
    }


def summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """只对"在采/在掘"对象统计偏差；已完成与未开工单独计数。"""
    active = [
        i for i in items
        if i.get("available") and i.get("direction") not in ("not_started", None)
        and i.get("stage") not in ("closed",)
    ]
    completed = [
        i for i in items
        if i.get("available") and i.get("stage") == "closed"
    ]
    not_started = [
        i for i in items
        if i.get("available") and i.get("direction") == "not_started"
    ]

    behind = [i for i in active if i.get("direction") == "behind"]
    ahead = [i for i in active if i.get("direction") == "ahead"]
    on_plan = [i for i in active if i.get("direction") == "on_plan"]
    days = [abs(float(i.get("deviation_days") or 0.0)) for i in active]

    return {
        "total": len(items),
        "active": len(active),
        "behind": len(behind),
        "ahead": len(ahead),
        "on_plan": len(on_plan),
        "completed": len(completed),
        "not_started": len(not_started),
        "avg_abs_deviation_days": round(sum(days) / len(days), 2) if days else 0.0,
    }
