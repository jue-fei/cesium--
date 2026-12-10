"""查询层（MySQL 5.7 兼容，不使用窗口函数 / CTE）

关键实现（对应审阅 P0-3）：
- 「按当时认知」的末行开区间，不靠 SQL 的 valid_to > T 判断；
- 先把 R 时刻可见的区间全部取出并按 valid_from 排序，
  再交给 resolve() 判定 T 落在哪一段——最后一段天然是开区间；
- 因此 T 晚于某段 valid_to、但该段是 R 时刻已知的最后一段时，对象不会消失。
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from app.services.eng import store
from app.services.eng.plan import deviation, summary
from app.services.eng.reducer import resolve

DAY_MS = 86400 * 1000


def now_ms() -> int:
    return int(time.time() * 1000)


def _design_total(obj: Dict[str, Any]) -> Optional[float]:
    for key in ("design_t", "volume_m3", "length_m", "count"):
        value = (obj.get("attrs") or {}).get(key)
        if value is None:
            value = (obj.get("geom_params") or {}).get(key)
        try:
            number = float(value)
            if number > 0:
                return number
        except (TypeError, ValueError):
            continue
    return None


def visible_rows(
    conn,
    ids: Optional[List[str]] = None,
    types: Optional[List[str]] = None,
    recorded_asof_ms: Optional[int] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """R 时刻可见的状态区间，按对象分组、按 valid_from 升序。"""
    r = int(recorded_asof_ms if recorded_asof_ms is not None else now_ms())
    clauses = ["s.tx_from_ms <= %s", "(s.tx_to_ms IS NULL OR s.tx_to_ms > %s)"]
    params: List[Any] = [r, r]

    if ids:
        placeholders = ",".join(["%s"] * len(ids))
        clauses.append(f"s.object_id IN ({placeholders})")
        params.extend(ids)
    if types:
        placeholders = ",".join(["%s"] * len(types))
        clauses.append(f"o.type IN ({placeholders})")
        params.extend(types)

    sql = (
        "SELECT s.*, o.type AS object_type, o.name, o.level_z, o.geom_type, "
        "o.geom_params, o.geom_source, o.links, o.attrs AS object_attrs "
        "FROM eng_state s JOIN eng_object o ON o.id = s.object_id "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY s.object_id ASC, s.valid_from_ms ASC"
    )

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        row["attrs"] = store.loads(row.get("attrs"), {})
        grouped.setdefault(row["object_id"], []).append(row)
    return grouped


def _plan_stages(conn, ids: List[str], baseline: str = "v1") -> Dict[str, List[Dict[str, Any]]]:
    if not ids:
        return {}
    placeholders = ",".join(["%s"] * len(ids))
    sql = (
        "SELECT object_id, stage, plan_from_ms, plan_to_ms, progress_from, progress_to, "
        "planned_total, unit FROM eng_plan_stage "
        f"WHERE object_id IN ({placeholders}) AND baseline=%s "
        "ORDER BY object_id, plan_from_ms"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (*ids, baseline))
        rows = cur.fetchall()
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["object_id"], []).append(row)
    return grouped


def _object_meta(conn, ids: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    objects = store.fetch_objects(conn, ids=ids)
    return {obj["id"]: obj for obj in objects}


def state(
    conn,
    asof_ms: int,
    ids: Optional[List[str]] = None,
    types: Optional[List[str]] = None,
    recorded_asof_ms: Optional[int] = None,
    baseline: str = "v1",
    with_deviation: bool = True,
) -> Dict[str, Any]:
    """T 时刻状态 + 计划偏差。"""
    grouped = visible_rows(conn, ids=ids, types=types, recorded_asof_ms=recorded_asof_ms)
    if not grouped:
        return {"asof": asof_ms, "items": [], "summary": summary([])}

    object_ids = list(grouped.keys())
    metas = _object_meta(conn, object_ids)
    plans = _plan_stages(conn, object_ids, baseline) if with_deviation else {}

    items: List[Dict[str, Any]] = []
    for object_id, rows in grouped.items():
        meta = metas.get(object_id)
        if not meta:
            continue
        resolved = resolve(rows, int(asof_ms))
        if resolved is None:
            continue

        total = _design_total(meta)
        item: Dict[str, Any] = {
            "object_id": object_id,
            "type": meta.get("type"),
            "name": meta.get("name"),
            "level_z": meta.get("level_z"),
            "stage": resolved["stage"],
            "progress": resolved["progress"],
            "unit": (rows[0].get("unit") if rows else None),
            "geom_source": meta.get("geom_source"),
            "data_quality": resolved.get("data_quality"),
            "attrs": {**(meta.get("attrs") or {}), **(resolved.get("attrs") or {})},
        }
        if total:
            item["progress_abs"] = round(resolved["progress"] * total, 3)
            item["design_total"] = total

        if with_deviation and plans.get(object_id):
            item["plan"] = deviation(
                resolved, plans[object_id], int(asof_ms), meta.get("type") or "stope"
            )
            if item["plan"].get("available"):
                item["planned"] = item["plan"]["planned_progress"]
                item["deviation_days"] = item["plan"]["deviation_days"]
                item["deviation_abs"] = item["plan"]["quantity_deviation"]
                item["direction"] = item["plan"]["direction"]

        items.append(item)

    items.sort(key=lambda i: (-(i.get("level_z") or 0), i["object_id"]))
    plan_items = [i["plan"] for i in items if i.get("plan")]
    return {
        "asof": asof_ms,
        "items": items,
        "summary": summary(plan_items),
    }


def intervals(
    conn,
    ids: Optional[List[str]] = None,
    types: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """当前有效的全部区间（前端一次性取回，自己插值）。"""
    clauses = ["s.tx_to_ms IS NULL"]
    params: List[Any] = []
    if ids:
        placeholders = ",".join(["%s"] * len(ids))
        clauses.append(f"s.object_id IN ({placeholders})")
        params.extend(ids)
    if types:
        placeholders = ",".join(["%s"] * len(types))
        clauses.append(f"o.type IN ({placeholders})")
        params.extend(types)

    sql = (
        "SELECT s.object_id, s.valid_from_ms, s.valid_to_ms, s.stage, s.progress_from, "
        "s.unit, s.attrs, s.data_quality FROM eng_state s "
        "JOIN eng_object o ON o.id=s.object_id "
        f"WHERE {' AND '.join(clauses)} ORDER BY s.object_id, s.valid_from_ms"
    )
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    for row in rows:
        row["attrs"] = store.loads(row.get("attrs"), {})
    return rows


def timeline(
    conn,
    from_ms: int,
    to_ms: int,
    bucket_ms: int = DAY_MS,
    types: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """时间轴聚合：每桶事件数 + 类型分布。"""
    bucket = max(3600 * 1000, int(bucket_ms))
    clauses = ["ts_ms >= %s", "ts_ms < %s"]
    params: List[Any] = [int(from_ms), int(to_ms)]
    if types:
        placeholders = ",".join(["%s"] * len(types))
        clauses.append(f"type IN ({placeholders})")
        params.extend(types)

    sql = (
        f"SELECT FLOOR(ts_ms / {bucket}) * {bucket} AS bucket_ms, type, COUNT(*) AS n "
        f"FROM eng_event WHERE {' AND '.join(clauses)} "
        "GROUP BY bucket_ms, type ORDER BY bucket_ms"
    )
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    buckets: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        key = int(row["bucket_ms"])
        entry = buckets.setdefault(key, {"bucket_ms": key, "total": 0, "types": {}})
        entry["total"] += int(row["n"])
        entry["types"][row["type"]] = int(row["n"])

    return {"from": from_ms, "to": to_ms, "bucket_ms": bucket, "items": list(buckets.values())}


def compare(
    conn,
    t1_ms: int,
    t2_ms: int,
    types: Optional[List[str]] = None,
    mode: str = "actual",
) -> Dict[str, Any]:
    """T1 与 T2 对比：新增/消失/变化。"""
    a = {i["object_id"]: i for i in state(conn, t1_ms, types=types, with_deviation=False)["items"]}
    b = {i["object_id"]: i for i in state(conn, t2_ms, types=types, with_deviation=False)["items"]}

    added = [b[k] for k in b.keys() - a.keys()]
    removed = [a[k] for k in a.keys() - b.keys()]
    changed: List[Dict[str, Any]] = []
    for key in a.keys() & b.keys():
        before, after = a[key], b[key]
        if before["stage"] != after["stage"] or abs(
            float(before["progress"]) - float(after["progress"])
        ) > 1e-6:
            changed.append({
                "object_id": key,
                "name": after.get("name"),
                "from_stage": before["stage"],
                "to_stage": after["stage"],
                "from_progress": before["progress"],
                "to_progress": after["progress"],
            })

    return {
        "t1": t1_ms,
        "t2": t2_ms,
        "mode": mode,
        "added": added,
        "removed": removed,
        "changed": changed,
        "counts": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "unchanged": len(a.keys() & b.keys()) - len(changed),
        },
    }


def meta(conn) -> Dict[str, Any]:
    """数据范围、事件水位、基线列表、对象计数。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT MIN(ts_ms) AS t0, MAX(ts_ms) AS t1, COUNT(*) AS n FROM eng_event"
        )
        event_range = cur.fetchone() or {}
        cur.execute("SELECT type, COUNT(*) AS n FROM eng_object GROUP BY type")
        counts = {row["type"]: int(row["n"]) for row in cur.fetchall()}
        cur.execute("SELECT name, label, approved_at_ms, is_active FROM eng_baseline ORDER BY name")
        baselines = cur.fetchall()

    return {
        "event_range": {
            "from_ms": int(event_range.get("t0") or 0),
            "to_ms": int(event_range.get("t1") or 0),
        },
        "event_count": int(event_range.get("n") or 0),
        "watermark": store.event_watermark(conn),
        "object_counts": counts,
        "baselines": baselines,
        "now_ms": now_ms(),
    }


def kpi_at(conn, asof_ms: int, types: Optional[List[str]] = None) -> Dict[str, Any]:
    """工程指标：由状态直接推导，不写 KPI 时序表。"""
    current = state(conn, asof_ms, types=types, with_deviation=True)
    items = current["items"]

    stopes = [i for i in items if i["type"] == "stope"]
    in_mucking = [i for i in stopes if i["stage"] == "mucking"]
    in_filling = [i for i in stopes if i["stage"] == "filling"]
    total_muck = sum(float(i.get("progress_abs") or 0) for i in in_mucking)

    drill_progress = [
        float(i.get("progress_abs") or 0)
        for i in items
        if i["type"] == "drift" and i["stage"] == "excavating"
    ]

    return {
        "asof": asof_ms,
        "active_stopes": len(in_mucking),
        "filling_stopes": len(in_filling),
        "muck_in_progress_t": round(total_muck, 1),
        "drift_in_progress_m": round(sum(drill_progress), 1),
        "behind_count": current["summary"]["behind"],
        "ahead_count": current["summary"]["ahead"],
        "avg_abs_deviation_days": current["summary"]["avg_abs_deviation_days"],
    }
