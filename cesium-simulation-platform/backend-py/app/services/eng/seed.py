"""4D 种子数据：几何取自真实模型，进度按现场工序节奏（明确标注 demo）

三轨叙事（审阅 P0-1）：
- +100 / 0 中段：真实包围盒几何，2023–2024 已完成并充填 → 历史回看；
- -50 / -100 中段：设计几何（12 m 宽 × 50 m 高），2025–2026 在采 → 主演示。

所有种子事件的 data_quality='demo'，source='seed'，不触发规则镜像。
用法：python -m app.services.eng.seed [--reset]
"""
from __future__ import annotations

import hashlib
import logging
import math
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.services.eng import assets, ingest, projection, store

logger = logging.getLogger(__name__)

TZ = timezone(timedelta(hours=8))
DAY = 86400 * 1000
SEED_TAG = "seed-4d-v1"
BASELINE = "v1"

# 现场工序节奏（天）：采准 45 / 凿岩 30 / 落矿 1 / 出矿 45 / 充填 15 / 养护 20
CYCLE = {
    "developed": 0,
    "drilled": 45,
    "blasted": 75,
    "mucking": 76,
    "filling": 121,
    "cured": 136,
    "closed": 156,
}

LEVELS = [
    {"id": "LV-P100", "name": "+100 中段", "z": 120.0},
    {"id": "LV-0", "name": "0 中段", "z": 0.0},
    {"id": "LV-N80", "name": "-80 中段", "z": -80.0},
    {"id": "LV-N200", "name": "-200 中段", "z": -200.0},
]

# 真实巷道高程 → 中段归属（level_z 就近取整由 _nearest_level 完成）
MUCK_LINKS = {"cc_005": "M1", "cc_002": "M2", "cc_008": "M3", "cc_009": "M4"}


def _nearest_level(level_z: float) -> str:
    """真实巷道高程就近挂中段（+100/0/-80/-200）。"""
    return min(LEVELS, key=lambda lv: abs(lv["z"] - level_z))["id"]


def ms(year: int, month: int, day: int = 1, hour: int = 0) -> int:
    return int(datetime(year, month, day, hour, tzinfo=TZ).timestamp() * 1000)


def _event_id(key: str) -> str:
    return "seed-" + hashlib.sha1(f"{SEED_TAG}:{key}".encode("utf-8")).hexdigest()[:40]


def _event(
    object_id: str,
    event_type: str,
    ts_ms: int,
    payload: Optional[Dict[str, Any]] = None,
    recorded_at_ms: Optional[int] = None,
    quality: str = "demo",
) -> Dict[str, Any]:
    key = f"{object_id}|{event_type}|{ts_ms}"
    return {
        "event_id": _event_id(key),
        "object_id": object_id,
        "type": event_type,
        "ts_ms": int(ts_ms),
        "payload": payload or {},
        "source": "seed",
        "data_quality": quality,
        "dedup_key": f"{SEED_TAG}|{key}",
        "recorded_at_ms": int(recorded_at_ms if recorded_at_ms is not None else ts_ms),
    }


# ─── 对象定义 ───────────────────────────────────────────────
def build_objects() -> List[Dict[str, Any]]:
    now = ms(2025, 1, 1)
    objects: List[Dict[str, Any]] = []

    for level in LEVELS:
        objects.append({
            "id": level["id"],
            "type": "level",
            "name": level["name"],
            "parent_id": None,
            "level_z": level["z"],
            "geom_type": "level_slice",
            "geom_params": {"z": level["z"]},
            "geom_source": "design",
            "attrs": {},
            "links": {},
            "created_at_ms": now,
        })

    for real in assets.real_stopes():
        level_id = _nearest_level(real["level_z"])
        links = {}
        if real["id"] in MUCK_LINKS:
            links["muck_point"] = MUCK_LINKS[real["id"]]
        length, width, height = real["size"]
        objects.append({
            "id": real["id"],
            "type": "stope",
            "name": real["name"],
            "parent_id": level_id,
            "level_z": real["level_z"],
            "geom_type": "obb",
            "geom_params": {
                "center": real["center"],
                "size": [length, width, height],
                "strike_deg": 0.0,
                # 真实模型绑定：前端据此加载裁剪生长驱动 tileset
                "model": real.get("model"),
            },
            "geom_source": "model",
            "attrs": {
                "width_m": width,
                "length_m": length,
                "height_m": height,
                "step": 1,
                "grade_pct": 1.05,
                "design_t": round(length * width * height * 2.7 * 0.85, 1),
                "void_m3": round(length * width * height * 0.9, 1),
            },
            "links": links,
            "created_at_ms": now,
        })

    for level_index, level_z in enumerate((-80.0, -200.0)):
        for i in range(10):
            stope_id = f"DS-{'N80' if level_z == -80 else 'N200'}-{i + 1:02d}"
            center = [
                round(-705.0 - (i % 3) * 14.0, 2),
                round(3168.0 + i * 12.5, 2),
                level_z + 25.0,
            ]
            length, width, height = 35.0, 12.0, 50.0
            design_t = round(length * width * height * 2.7 * 0.85, 1)
            objects.append({
                "id": stope_id,
                "type": "stope",
                "name": f"{'-80' if level_z == -80 else '-200'} 中段 {i + 1:02d} 采场",
                "parent_id": "LV-N80" if level_z == -80 else "LV-N200",
                "level_z": level_z,
                "geom_type": "obb",
                "geom_params": {
                    "center": center,
                    "size": [length, width, height],
                    "strike_deg": 0.0,
                },
                "geom_source": "design",
                "attrs": {
                    "width_m": width,
                    "length_m": length,
                    "height_m": height,
                    "step": 1 if i % 2 == 0 else 2,
                    "grade_pct": round(0.8 + 0.05 * i, 3),
                    "design_t": design_t,
                    "void_m3": round(length * width * height * 0.9, 1),
                },
                "links": {},
                "created_at_ms": now,
            })

    # 充填体（由采场派生）
    for obj in [o for o in objects if o["type"] == "stope"]:
        attrs = obj["attrs"]
        volume = round(attrs["length_m"] * attrs["width_m"] * attrs["height_m"] * 0.9, 1)
        objects.append({
            "id": f"FL-{obj['id']}",
            "type": "fill",
            "name": f"{obj['name']} 充填体",
            "parent_id": obj["id"],
            "level_z": obj["level_z"],
            "geom_type": "fill_body",
            "geom_params": {
                "host_id": obj["id"],
                "height_m": attrs["height_m"],
                "volume_m3": volume,
                "center": obj["geom_params"]["center"],
                "size": obj["geom_params"]["size"],
            },
            "geom_source": obj["geom_source"],
            "attrs": {"volume_m3": volume, "design_t": volume},
            "links": {"host": obj["id"]},
            "created_at_ms": now,
        })

    # 巷道：真实巷道（tools/extract-model-geometry.mjs 提取，折线/分段绑定模型）
    # geom_source='model'；接入真实数据库后由台账表替换，事件契约不变
    for real in assets.real_drifts():
        drift_id = real["id"]
        objects.append({
            "id": drift_id,
            "type": "drift",
            "name": real["name"],
            "parent_id": _nearest_level(real["level_z"]),
            "level_z": real["level_z"],
            "geom_type": "drift_chainage",
            "geom_params": {
                "polyline3": real["polyline3"],
                "section": {"w": 4.8, "h": 4.0, "shape": "arch"},
                "length_m": real["length_m"],
                "center": real["center"],
                "size": real["size"],
                # tunnel_solid 分段绑定：掘进进度按段显隐（chainage_ratio）
                "model": real["model"],
            },
            "geom_source": "model",
            "attrs": {"length_m": real["length_m"], "design_m": real["length_m"]},
            "links": {},
            "created_at_ms": now,
        })

        support_id = f"SP-{drift_id}"
        objects.append({
            "id": support_id,
            "type": "support",
            "name": f"{real['name']} 支护",
            "parent_id": drift_id,
            "level_z": real["level_z"],
            "geom_type": "support_set",
            "geom_params": {
                "host_id": drift_id,
                "spacing_m": 3.0,
                "length_m": 2.2,
                "kind": "anchor_mesh_shotcrete",
            },
            "geom_source": "model",
            "attrs": {
                "count": max(4, int(real["length_m"] / 12.0)),
                "design_t": max(4, int(real["length_m"] / 12.0)),
            },
            "links": {"host": drift_id},
            "created_at_ms": now,
        })

    # 装载点（与调度模块的关联键）
    for point_id in ("M1", "M2", "M3", "M4"):
        objects.append({
            "id": point_id,
            "type": "muck_point",
            "name": f"{point_id} 装载点",
            "parent_id": "LV-0",
            "level_z": 0.0,
            "geom_type": "point",
            "geom_params": {"position": [-705.0, 3168.0, 0.0]},
            "geom_source": "design",
            "attrs": {},
            "links": {},
            "created_at_ms": now,
        })

    return objects


# ─── 计划基线 ───────────────────────────────────────────────
def _stage_plan(object_id: str, start_ms: int, total_t: float, volume_m3: float) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    stages = [
        ("planned", -30, 30, 0.0, 0.0, 1.0, "天"),
        ("developed", 0, 45, 0.0, 1.0, 1.0, "m"),
        ("drilled", 45, 30, 0.0, 1.0, 1.0, "m"),
        ("blasted", 75, 1, 0.0, 1.0, 1.0, "m3"),
        ("mucking", 76, 45, 0.0, 1.0, total_t, "t"),
        ("filling", 121, 15, 0.0, 1.0, volume_m3, "m3"),
        ("cured", 136, 20, 0.0, 1.0, 1.0, "m3"),
        ("closed", 156, 0, 0.0, 1.0, 1.0, "m"),
    ]
    for code, offset, duration, p_from, p_to, total, unit in stages:
        rows.append({
            "object_id": object_id,
            "baseline": BASELINE,
            "stage": code,
            "plan_from_ms": start_ms + offset * DAY,
            "plan_to_ms": start_ms + (offset + duration) * DAY,
            "progress_from": p_from,
            "progress_to": p_to,
            "planned_total": float(total),
            "unit": unit,
        })
    return rows


def build_plans(objects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    plans: List[Dict[str, Any]] = []
    for obj in objects:
        if obj["type"] != "stope" or obj["geom_source"] != "design":
            continue
        index = int(obj["id"].rsplit("-", 1)[1])
        is_n80 = "N80" in obj["id"]
        base = ms(2025, 1, 1) if is_n80 else ms(2026, 5, 1)
        start = base + ((index - 1) * (12 if is_n80 else 15)) * DAY
        plans.extend(_stage_plan(
            obj["id"], start,
            float(obj["attrs"]["design_t"]),
            float(obj["attrs"]["void_m3"]),
        ))
    return plans


# ─── 事件流 ─────────────────────────────────────────────────
def _lifecycle_events(
    obj: Dict[str, Any],
    start_ms: int,
    lag_days: int = 0,
    over_muck: bool = False,
    late_record_days: int = 0,
) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    total_t = float(obj["attrs"]["design_t"])
    volume = float(obj["attrs"]["void_m3"])
    shift = start_ms + lag_days * DAY

    def at(days: float, offset_ms: int = 0) -> int:
        return shift + int(days * DAY) + offset_ms

    events.append(_event(obj["id"], "eng:stope:plan", start_ms - 7 * DAY))

    # 采准：0 → 1（无累计量，用显式 progress）
    for day, progress in ((0, 0.0), (22.5, 0.5), (45, 1.0)):
        ts = at(day) - (1000 if progress >= 1.0 else 0)
        events.append(_event(obj["id"], "eng:stope:develop", ts, {"progress": progress}))

    # 凿岩：45 → 75
    for day, progress in ((45.0, 0.0), (60.0, 0.5), (75.0, 1.0)):
        ts = at(day) - (1000 if progress >= 1.0 else 0)
        events.append(_event(obj["id"], "eng:stope:drill", ts, {"progress": progress}))

    # 落矿（1 天）
    events.append(_event(
        obj["id"], "eng:stope:blast", at(75),
        {"void_m3": volume, "blasting_event_id": None, "progress": 1.0},
    ))

    # 出矿：76 → 121
    fractions = [0.0, 0.25, 0.5, 0.75, 1.0 if not over_muck else 1.06]
    for i, fraction in enumerate(fractions):
        ts = at(76 + 45 * (i / (len(fractions) - 1)))
        events.append(_event(
            obj["id"], "eng:stope:muck", ts,
            {"cum_t": round(total_t * fraction, 1)},
            recorded_at_ms=ts + late_record_days * DAY if i == 2 else None,
        ))

    # 充填：121 → 136（采场与充填体各一套，采场侧带显式进度）
    events.append(_event(obj["id"], "eng:stope:fill_start", at(121), {"progress": 0.0}))
    for i, fraction in enumerate((0.0, 0.5, 1.0)):
        ts = at(121 + 15 * fraction) + (1000 if fraction == 0.0 else 0)
        events.append(_event(
            obj["id"], "eng:stope:fill_progress", ts,
            {"fill_m3": round(volume * fraction, 1)},
        ))
        events.append(_event(
            f"FL-{obj['id']}", "eng:fill:progress", ts,
            {"cum_m3": round(volume * fraction, 1)},
        ))

    events.append(_event(
        obj["id"], "eng:stope:fill_done", at(136), {"progress": 1.0},
    ))
    events.append(_event(
        f"FL-{obj['id']}", "eng:fill:done", at(136) + 1000,
        {"cum_m3": volume},
    ))
    events.append(_event(
        obj["id"], "eng:stope:close", at(156), {"progress": 1.0},
    ))
    return events


def build_events(objects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    by_id = {obj["id"]: obj for obj in objects}

    # 历史层：+100 与 0 中段，2023–2024 完成并充填
    for obj in objects:
        if obj["type"] != "stope" or obj["geom_source"] != "model":
            continue
        start = ms(2023, 1, 1) if obj["level_z"] >= 50 else ms(2023, 6, 1)
        index = int(obj["id"].split("_")[-1])
        events.extend(_lifecycle_events(obj, start + (index % 5) * 15 * DAY))

    # 在采层：-80/-200 设计采场
    lag_map = {3: 18, 7: 12, 9: 20, 14: -9}  # index → 滞后天数（正=滞后）
    for obj in objects:
        if obj["type"] != "stope" or obj["geom_source"] != "design":
            continue
        index = int(obj["id"].rsplit("-", 1)[1])
        if "N80" in obj["id"]:
            start = ms(2025, 1, 1) + (index - 1) * 12 * DAY
        else:
            start = ms(2026, 5, 1) + (index - 1) * 15 * DAY
        events.extend(_lifecycle_events(
            obj, start,
            lag_days=lag_map.get(index, 0),
            over_muck=(obj["id"] == "DS-N80-10"),
            late_record_days=(7 if obj["id"] == "DS-N200-02" else 0),
        ))

    # 巷道：0/+100 已完成；-80/-200 中段 2025–2026 掘进（真实巷道节奏）
    for obj in objects:
        if obj["type"] != "drift":
            continue
        support = by_id.get(f"SP-{obj['id']}")
        support_count = int((support or {}).get("attrs", {}).get("count") or 4)
        length = float(obj["attrs"]["length_m"])
        level_z = obj["level_z"]
        if level_z >= 0:
            done = ms(2024, 6, 1)
            events.append(_event(obj["id"], "eng:drift:advance", done, {"cum_m": length}))
            events.append(_event(obj["id"], "eng:drift:breakthrough", done + 5 * DAY))
            events.append(_event(f"SP-{obj['id']}", "eng:support:install", done + 2 * DAY,
                                 {"cum_count": support_count}))
            continue

        start = ms(2025, 1, 1) if level_z > -150 else ms(2026, 1, 1)
        events.append(_event(obj["id"], "eng:drift:advance", start, {"cum_m": 0.0}))
        months = 8
        for month in range(1, months + 1):
            cum = round(min(length, length * month / months), 1)
            ts = start + month * 30 * DAY
            events.append(_event(obj["id"], "eng:drift:advance", ts, {"cum_m": cum}))
            if cum >= length:
                events.append(_event(obj["id"], "eng:drift:breakthrough", ts + 2 * DAY))
                break
        events.append(_event(f"SP-{obj['id']}", "eng:support:install", start + 45 * DAY,
                             {"cum_count": max(1, support_count // 2)}))
        events.append(_event(f"SP-{obj['id']}", "eng:support:install", start + 120 * DAY,
                             {"cum_count": support_count}))

    # 更正事件：-200 中段 03 采场，9 月填报偏高，11 月盘点下调
    events.append({
        "event_id": _event_id("DS-N200-03|correct|2026-11-01"),
        "object_id": "DS-N200-03",
        "type": "eng:correct",
        "ts_ms": ms(2026, 11, 1),
        "eff_from_ms": ms(2026, 9, 20),
        "payload": {
            "stage": "mucking",
            "progress_from": 0.10,
            "progress_to": 0.46,
            "reason": "11 月盘点下调：9 月 20 日实际应为 10%",
            "evidence_ref": "盘点表 2026-11",
        },
        "source": "correct",
        "data_quality": "reported",
        "dedup_key": f"{SEED_TAG}|correct|DS-N200-03",
        "recorded_at_ms": ms(2026, 11, 1),
    })

    # 只保留已经发生的实际事件：未来阶段留给计划基线，避免"数据库里有未来产量"
    now = ms(2026, 12, 9)
    return [ev for ev in events if ev["ts_ms"] <= now or ev["type"] == "eng:stope:plan"]


# ─── 写入 ───────────────────────────────────────────────────
def _insert_objects(conn, objects: List[Dict[str, Any]]) -> None:
    sql = (
        "INSERT INTO eng_object "
        "(id, type, name, parent_id, level_z, geom_type, geom_params, geom_source, links, attrs, created_at_ms) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE name=VALUES(name), parent_id=VALUES(parent_id), "
        "level_z=VALUES(level_z), geom_type=VALUES(geom_type), geom_params=VALUES(geom_params), "
        "geom_source=VALUES(geom_source), links=VALUES(links), attrs=VALUES(attrs)"
    )
    with conn.cursor() as cur:
        for obj in objects:
            cur.execute(sql, (
                obj["id"], obj["type"], obj["name"], obj.get("parent_id"), obj.get("level_z"),
                obj["geom_type"], store.dumps(obj["geom_params"]), obj["geom_source"],
                store.dumps(obj.get("links") or {}), store.dumps(obj.get("attrs") or {}),
                int(obj["created_at_ms"]),
            ))


def _insert_plans(conn, plans: List[Dict[str, Any]]) -> None:
    sql = (
        "INSERT IGNORE INTO eng_plan_stage "
        "(object_id, baseline, stage, plan_from_ms, plan_to_ms, progress_from, progress_to, planned_total, unit) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    with conn.cursor() as cur:
        for row in plans:
            cur.execute(sql, (
                row["object_id"], row["baseline"], row["stage"], row["plan_from_ms"],
                row["plan_to_ms"], row["progress_from"], row["progress_to"],
                row["planned_total"], row["unit"],
            ))


def _reset(conn) -> None:
    with conn.cursor() as cur:
        for table in ("eng_state", "eng_event", "eng_plan_stage", "eng_violation",
                      "eng_object_head", "eng_object", "eng_baseline"):
            cur.execute(f"DELETE FROM {table}")


def seed(reset: bool = False) -> Dict[str, Any]:
    if not store.ensure_tables():
        return {"ok": False, "reason": "db_unavailable"}

    conn = store.connect()
    try:
        if reset:
            _reset(conn)
            conn.commit()

        objects = build_objects()
        plans = build_plans(objects)
        events = build_events(objects)

        _insert_objects(conn, objects)
        _insert_plans(conn, plans)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO eng_baseline (name, label, approved_at_ms, is_active) "
                "VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE is_active=VALUES(is_active)",
                (BASELINE, "2025 年基准计划", ms(2025, 1, 1), 1),
            )
        conn.commit()

        # 分两批写入：先写更正之前的事实并投影，再写更正事件并投影，
        # 这样旧版本行才会真正留下（双时态的"按当时认知"才有内容可看）。
        corrections = [ev for ev in events if ev["type"] == "eng:correct"]
        facts = [ev for ev in events if ev["type"] != "eng:correct"]
        result = ingest.write_events(facts, project=True, mirror=False)
        if corrections:
            ingest.write_events(corrections, project=True, mirror=False)
        # 兜底重投影：保证对象头与状态一致
        projection.project_objects(conn, [obj["id"] for obj in objects], ms(2026, 12, 9))
        conn.commit()

        return {
            "ok": True,
            "objects": len(objects),
            "plans": len(plans),
            "events": len(events),
            "accepted": result["accepted"] + (len(corrections) if corrections else 0),
            "duplicated": result["duplicated"],
            "rejected": len(result["rejected"]),
            "rejected_sample": result["rejected"][:3],
            "real_stopes": len([
                o for o in objects if o["type"] == "stope" and o["geom_source"] == "model"
            ]),
            "design_stopes": len([
                o for o in objects if o["type"] == "stope" and o["geom_source"] == "design"
            ]),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(seed(reset="--reset" in sys.argv))
