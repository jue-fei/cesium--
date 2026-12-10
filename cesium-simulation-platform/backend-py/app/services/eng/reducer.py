"""工程事件归约器（纯函数，确定性）

核心约定（对应设计 v2 + 审阅 P0-2/P0-3/P0-6）：
- 只按「有效时间」排序：ORDER BY ts_ms, eff_from_ms, seq；补录事件会插回原位；
- 状态只存区间起点 progress，区间内由「本段起点 → 下一段起点」线性插值；
- 跨阶段不插值；阶段只前进，回退记违规；
- 累计型进度单调不减，回退记违规并保持原值；
- 未知类型防御性跳过并记违规，不让一条脏数据拖垮整对象。
"""
from __future__ import annotations

from bisect import bisect_right
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.services.eng.registry import (
    EVENT_SPECS,
    QUALITY_RANK,
    progress_of,
    stage_rank,
)

Row = Dict[str, Any]
Violation = Dict[str, Any]


def _event_key(ev: Dict[str, Any]) -> Tuple[int, int, int]:
    return (
        int(ev.get("ts_ms") or 0),
        int(ev.get("eff_from_ms") or 0),
        int(ev.get("seq") or 0),
    )


def _quality_of(ev: Dict[str, Any]) -> str:
    return str(ev.get("data_quality") or "reported")


def _worse_quality(a: str, b: str) -> str:
    """同一区间取更保守的质量标记（demo < reported < measured）。"""
    return a if QUALITY_RANK.get(a, 0) <= QUALITY_RANK.get(b, 0) else b


def _new_row(
    ts: int,
    stage: str,
    progress: float,
    ev: Dict[str, Any],
    attrs: Optional[Dict[str, Any]] = None,
    unit: Optional[str] = None,
) -> Row:
    return {
        "valid_from_ms": ts,
        "valid_to_ms": None,
        "stage": stage,
        "progress_from": round(max(0.0, min(1.0, float(progress))), 9),
        "attrs": attrs or {},
        "data_quality": _quality_of(ev),
        "unit": unit,
        "source_event_id": ev.get("event_id"),
        "recorded_at_ms": int(ev.get("recorded_at_ms") or ev.get("ts_ms") or ts),
    }


def _close(row: Row, ts: int) -> None:
    if ts > row["valid_from_ms"]:
        row["valid_to_ms"] = ts


def _last(rows: List[Row]) -> Optional[Row]:
    return rows[-1] if rows else None


def _apply_correction(rows: List[Row], ev: Dict[str, Any]) -> None:
    """局部改值：只替换 eff 所在区间的进度，不改后续事件。

    为什么不是"截断 + 重放"：更正记录于 11 月、针对 8 月，用"截断 8 月之后
    的全部区间"会把 9 月已经发生的充填/养护一并抹掉。局部替换既保留后续
    事实，又能在双时态查询里看到"更正前的旧值"（旧行由投影关账保留）。
    """
    payload = ev.get("payload") or {}
    eff = int(ev.get("eff_from_ms") or ev.get("ts_ms") or 0)
    stage = payload.get("stage")
    p_from = payload.get("progress_from")
    if p_from is None:
        p_from = payload.get("progress_to")
    try:
        p_from = float(p_from)
    except (TypeError, ValueError):
        return

    index = -1
    for i, row in enumerate(rows):
        if row["valid_from_ms"] <= eff:
            index = i
        else:
            break

    if index < 0:
        rows.insert(0, _new_row(eff, str(stage or "planned"), p_from, ev, payload.get("attrs")))
        return

    row = rows[index]
    target_stage = str(stage or row["stage"])
    if target_stage != row["stage"]:
        # 更正为不同阶段：在 eff 处插入一个新阶段，后续区间保持不变
        insert_at = index + 1
        if insert_at < len(rows) and rows[insert_at]["valid_from_ms"] <= eff:
            eff = rows[insert_at]["valid_from_ms"] + 1
        new_row = _new_row(eff, target_stage, p_from, ev, payload.get("attrs"))
        _close(row, eff)
        rows.insert(insert_at, new_row)
    elif eff > row["valid_from_ms"]:
        # 同阶段且在区间内部：插入一个改值点，保留 eff 之前的旧值
        new_row = _new_row(eff, row["stage"], p_from, ev, payload.get("attrs"))
        _close(row, eff)
        rows.insert(index + 1, new_row)
    else:
        # 正好落在区间起点：直接替换起点值（旧值由投影关账保留）
        row["progress_from"] = round(max(0.0, min(1.0, p_from)), 9)
        row["data_quality"] = _quality_of(ev)
        row["source_event_id"] = ev.get("event_id")
        row["recorded_at_ms"] = int(ev.get("recorded_at_ms") or ev.get("ts_ms") or eff)


def fold(
    obj: Dict[str, Any],
    events: Iterable[Dict[str, Any]],
) -> Tuple[List[Row], List[Violation]]:
    """把某对象的全部事件归约为状态区间。纯函数，不碰数据库。"""
    ordered = sorted(events, key=_event_key)
    rows: List[Row] = []
    violations: List[Violation] = []

    current_stage: Optional[str] = None
    current_progress = 0.0

    for ev in ordered:
        event_type = str(ev.get("type") or "")

        if event_type == "eng:correct":
            _apply_correction(rows, ev)
            last = _last(rows)
            if last is not None:
                current_stage = last["stage"]
                current_progress = last["progress_from"]
            continue

        spec = EVENT_SPECS.get(event_type)
        if spec is None:
            violations.append({
                "kind": "unknown_type",
                "event_id": ev.get("event_id"),
                "detail": {"type": event_type},
                "ts_ms": ev.get("ts_ms"),
            })
            continue

        object_type = obj.get("type")
        if spec.get("object") and spec["object"] != object_type:
            violations.append({
                "kind": "wrong_object",
                "event_id": ev.get("event_id"),
                "detail": {"type": event_type, "object": object_type},
                "ts_ms": ev.get("ts_ms"),
            })
            continue

        target_stage = spec.get("stage") or current_stage
        if target_stage is None:
            row_last = _last(rows)
            target_stage = (row_last and row_last["stage"]) or "planned"

        # 阶段只前进
        if current_stage is not None:
            if stage_rank(object_type, target_stage) < stage_rank(object_type, current_stage):
                violations.append({
                    "kind": "backward_stage",
                    "event_id": ev.get("event_id"),
                    "detail": {"from": current_stage, "to": target_stage},
                    "ts_ms": ev.get("ts_ms"),
                })
                target_stage = current_stage

        progress = progress_of(obj, ev, current_progress)
        same_stage = current_stage == target_stage
        if progress is None:
            progress = current_progress if same_stage else 0.0
        else:
            # 累计型进度单调不减：只在同一阶段内检查；跨阶段允许归零重计
            if same_stage and progress + 1e-9 < current_progress:
                violations.append({
                    "kind": "cum_regress",
                    "event_id": ev.get("event_id"),
                    "detail": {"from": current_progress, "to": progress},
                    "ts_ms": ev.get("ts_ms"),
                })
                progress = current_progress

        # 超采：累计超过设计量 5%（仍然写入，仅记录），随后钳到 1.0
        if progress >= 1.049999:
            violations.append({
                "kind": "over_muck",
                "event_id": ev.get("event_id"),
                "detail": {"progress": progress},
                "ts_ms": ev.get("ts_ms"),
            })
        progress = max(0.0, min(1.0, progress))

        last = _last(rows)
        if (
            last is not None
            and last["stage"] == target_stage
            and abs(last["progress_from"] - progress) < 1e-9
        ):
            # 状态没变：不产生新区间，但把质量标记取更保守的一档
            last["data_quality"] = _worse_quality(last["data_quality"], _quality_of(ev))
            continue

        attrs = dict(ev.get("payload") or {})
        for key in ("type", "object_id", "ts_ms", "eff_from_ms", "mode"):
            attrs.pop(key, None)

        ts = int(ev.get("ts_ms") or 0)
        # 同一时刻发生「上一阶段完成 + 下一阶段开始」时，错开 1 ms，
        # 保证 valid_from 严格递增、不违反 uk_state
        if last is not None and ts <= last["valid_from_ms"]:
            ts = last["valid_from_ms"] + 1
        if last is not None:
            _close(last, ts)
        rows.append(_new_row(ts, target_stage, progress, ev, attrs, spec.get("unit")))

        current_stage = target_stage
        current_progress = progress

    # 末段开区间
    if rows:
        rows[-1]["valid_to_ms"] = None
    return rows, violations


def resolve(rows: List[Row], t_ms: int) -> Optional[Dict[str, Any]]:
    """任意时刻的状态：只插值，不归约。

    区间左闭右开；跨阶段不插值；无下一段时取本段起点进度。
    """
    if not rows:
        return None

    starts = [row["valid_from_ms"] for row in rows]
    index = bisect_right(starts, t_ms) - 1
    if index < 0:
        return None

    row = rows[index]
    progress = float(row["progress_from"])
    nxt = rows[index + 1] if index + 1 < len(rows) else None

    if nxt is not None and nxt["stage"] == row["stage"]:
        span = nxt["valid_from_ms"] - row["valid_from_ms"]
        if span > 0:
            ratio = (t_ms - row["valid_from_ms"]) / span
            ratio = max(0.0, min(1.0, ratio))
            progress = row["progress_from"] + (
                nxt["progress_from"] - row["progress_from"]
            ) * ratio

    return {
        "stage": row["stage"],
        "progress": round(progress, 9),
        "progress_from": row["progress_from"],
        "valid_from_ms": row["valid_from_ms"],
        "valid_to_ms": row["valid_to_ms"],
        "attrs": row.get("attrs") or {},
        "data_quality": row.get("data_quality") or "reported",
        "source_event_id": row.get("source_event_id"),
    }


def resolve_all(
    rows_by_object: Dict[str, List[Row]], t_ms: int
) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for object_id, rows in rows_by_object.items():
        state = resolve(rows, t_ms)
        if state is not None:
            result[object_id] = state
    return result
