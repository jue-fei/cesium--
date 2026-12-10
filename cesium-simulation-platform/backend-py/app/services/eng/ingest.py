"""事件写入：校验 → 幂等入库 → 单对象重投影 → 实时镜像

对应设计 v2 第 5 章 + 审阅 P0-4：
- 镜像不是"把 proc 改成 blasting"，而是按 registry 的映射把 type 重写成
  规则引擎认识的类型，并补齐 pile.pileId 等载荷；
- 只有实时来源（班报/爆破/充填/支护/调度）才镜像；seed/import/correct 一律不投递；
- 单条校验失败只拒绝该条，不影响同批其他事件。
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from app.services.eng import projection, store
from app.services.eng.registry import (
    EVENT_SPECS,
    build_mirror_event,
    progress_of,
    validate_event,
)

logger = logging.getLogger(__name__)

_EPS = 1e-9


def now_ms() -> int:
    return int(time.time() * 1000)


def _normalize(ev: Dict[str, Any]) -> Dict[str, Any]:
    item = dict(ev)
    item.setdefault("event_id", str(uuid.uuid4()))
    item.setdefault("recorded_at_ms", now_ms())
    item.setdefault("source", "manual")
    item.setdefault("data_quality", "reported")
    item.setdefault("payload", {})
    return item


def _latest_progress(conn, object_id: str) -> Optional[float]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT progress_from FROM eng_state "
            "WHERE object_id=%s AND tx_to_ms IS NULL "
            "ORDER BY valid_from_ms DESC LIMIT 1",
            (object_id,),
        )
        row = cur.fetchone()
    if not row:
        return None
    try:
        return float(row["progress_from"])
    except (TypeError, ValueError):
        return None


def write_events(
    events: List[Dict[str, Any]],
    project: bool = True,
    mirror: bool = True,
) -> Dict[str, Any]:
    """批量写入。返回 accepted / duplicated / rejected / projected。"""
    if not events:
        return {"accepted": 0, "duplicated": 0, "rejected": [], "projected": []}

    if not store.ensure_tables():
        return {"accepted": 0, "duplicated": 0, "rejected": [{"reason": "db_unavailable"}],
                "projected": []}

    conn = store.connect()
    accepted = 0
    duplicated = 0
    rejected: List[Dict[str, Any]] = []
    affected: List[str] = []
    mirrored: List[Dict[str, Any]] = []

    try:
        normalized = [_normalize(ev) for ev in events]
        object_ids = sorted({str(ev.get("object_id") or "") for ev in normalized})
        objects = {obj["id"]: obj for obj in store.fetch_objects(conn, ids=object_ids)}

        valid_rows: List[Dict[str, Any]] = []
        for ev in normalized:
            object_id = str(ev.get("object_id") or "")
            obj = objects.get(object_id)
            if obj is None:
                rejected.append({"event_id": ev.get("event_id"), "reason": "object_not_found"})
                continue

            ok, reason = validate_event(obj, ev)
            if not ok:
                rejected.append({"event_id": ev.get("event_id"), "reason": reason})
                continue

            # 累计值回退的接入校验（更正事件不校验）
            spec = EVENT_SPECS.get(str(ev.get("type")) or "") or {}
            if spec.get("cum") and str(ev.get("type")) != "eng:correct":
                latest = _latest_progress(conn, object_id)
                candidate = progress_of(obj, ev, latest or 0.0)
                if latest is not None and candidate is not None and candidate + _EPS < latest:
                    rejected.append({
                        "event_id": ev.get("event_id"),
                        "reason": f"累计值回退：{candidate:.6f} < {latest:.6f}",
                    })
                    continue

            valid_rows.append(ev)

        with conn.cursor() as cur:
            for ev in valid_rows:
                cur.execute(
                    "INSERT IGNORE INTO eng_event "
                    "(event_id, object_id, type, ts_ms, eff_from_ms, payload, source, "
                    " data_quality, dedup_key, recorded_at_ms) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        ev["event_id"],
                        ev["object_id"],
                        ev["type"],
                        int(ev["ts_ms"]),
                        ev.get("eff_from_ms"),
                        store.dumps(ev.get("payload") or {}),
                        ev["source"],
                        ev["data_quality"],
                        ev.get("dedup_key"),
                        int(ev["recorded_at_ms"]),
                    ),
                )
                if cur.rowcount == 1:
                    accepted += 1
                    if ev["object_id"] not in affected:
                        affected.append(ev["object_id"])
                    if str(ev["source"]) in (
                        "shift_report", "blast", "fill", "support", "dispatch"
                    ):
                        mirrored.append(ev)
                else:
                    duplicated += 1
        conn.commit()

        projected: List[Dict[str, Any]] = []
        if project and affected:
            batch_recorded = max(int(ev["recorded_at_ms"]) for ev in valid_rows) if valid_rows else now_ms()
            projected = projection.project_objects(conn, affected, batch_recorded)
            conn.commit()

        if mirror and mirrored:
            _dispatch_mirror(mirrored, objects)

        return {
            "accepted": accepted,
            "duplicated": duplicated,
            "rejected": rejected,
            "projected": projected,
        }
    except Exception as exc:  # noqa: BLE001 - 写失败回滚并返回可读错误
        conn.rollback()
        logger.exception("[eng.ingest] 写入失败: %s", exc)
        return {
            "accepted": 0,
            "duplicated": 0,
            "rejected": [{"reason": f"write_failed: {exc}"}],
            "projected": [],
        }
    finally:
        conn.close()


def _dispatch_mirror(events: List[Dict[str, Any]], objects: Dict[str, Dict[str, Any]]) -> None:
    """把实时工程事件翻译成规则引擎事件。失败不影响主链路。"""
    try:
        from app.services.fusion.bus import bus
        from app.services.fusion.rules import engine
    except Exception as exc:  # noqa: BLE001
        logger.warning("[eng.ingest] 规则引擎不可用，跳过镜像：%s", exc)
        return

    for ev in events:
        obj = objects.get(ev["object_id"])
        if not obj:
            continue
        mirror_event = build_mirror_event(ev, obj)
        if not mirror_event:
            continue
        try:
            published = bus.publish(
                event_type=mirror_event["type"],
                proc=mirror_event["proc"],
                payload=mirror_event["payload"],
                ts=mirror_event["ts"],
                source=mirror_event["source"],
                persist=False,
            )
            engine.handle(published)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[eng.ingest] 镜像事件失败 %s：%s", ev.get("event_id"), exc)
