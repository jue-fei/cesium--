"""工程时序（4D）接口

GET  /api/twin/eng/meta                 数据范围、水位、基线、对象计数
GET  /api/twin/eng/objects              对象台账（含几何参数）
GET  /api/twin/eng/intervals            当前有效区间（前端自行插值）
GET  /api/twin/eng/state                T 时刻状态 + 计划偏差
GET  /api/twin/eng/events               事件流（游标分页）
GET  /api/twin/eng/timeline             时间轴聚合
GET  /api/twin/eng/gantt                甘特数据
GET  /api/twin/eng/compare              T1/T2 对比
GET  /api/twin/eng/kpi                  T 时刻工程指标
GET  /api/twin/eng/violations           归约违规
POST /api/twin/eng/events               批量写入（需令牌）
POST /api/twin/eng/rebuild              全量重建（需令牌）
POST /api/twin/eng/seed                 写入演示种子（需令牌，仅开发/演示）

时间参数统一 epoch 毫秒；也接受 ISO 字符串（无时区按 UTC+8）。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pymysql import Connection

from app.database import get_db
from app.security import require_token
from app.services.eng import ingest, projection, query, seed as seed_service, store
from app.services.eng.plan import DAY_MS

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/twin/eng", tags=["工程时序"])
TZ = timezone(timedelta(hours=8))


def _to_ms(value: Optional[Any], default: Optional[int] = None) -> int:
    if value is None or value == "":
        if default is None:
            raise HTTPException(status_code=400, detail="缺少时间参数")
        return default
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"无法解析时间：{value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ)
    return int(parsed.timestamp() * 1000)


def _iso(ms: Optional[int]) -> Optional[str]:
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, TZ).isoformat(timespec="seconds")


def _ids(value: Optional[str]) -> Optional[List[str]]:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def _types(value: Optional[str]) -> Optional[List[str]]:
    return _ids(value)


def _ensure(db: Connection) -> None:
    if not store.ensure_tables(db):
        raise HTTPException(status_code=503, detail="工程时序表不可用")


@router.get("/meta")
def meta(db: Connection = Depends(get_db)):
    _ensure(db)
    data = query.meta(db)
    data["asof_iso"] = _iso(data["now_ms"])
    return {"code": 0, "data": data}


@router.get("/objects")
def objects(
    type: str = Query("", description="对象类型，逗号分隔"),
    level: Optional[float] = Query(None, description="中段底板标高"),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    rows = store.fetch_objects(db, object_type=type or None, level_z=level)
    return {"code": 0, "data": rows}


@router.get("/intervals")
def intervals(
    ids: str = Query("", description="对象 ID，逗号分隔"),
    types: str = Query("", description="对象类型，逗号分隔"),
    known_seq: int = Query(0, ge=0, description="前端已持有的事件水位"),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    watermark = store.event_watermark(db)
    if known_seq and known_seq >= watermark:
        return {"code": 0, "data": {"not_modified": True, "seq": watermark, "items": []}}

    rows = query.intervals(db, ids=_ids(ids), types=_types(types))
    for row in rows:
        row["valid_from_iso"] = _iso(row["valid_from_ms"])
        row["valid_to_iso"] = _iso(row.get("valid_to_ms"))
    return {"code": 0, "data": {"not_modified": False, "seq": watermark, "items": rows}}


@router.get("/state")
def state(
    asof: str = Query("", description="显示时刻，ISO 或 epoch ms"),
    ids: str = Query(""),
    types: str = Query(""),
    recorded_asof: str = Query("", description="认知时刻；缺省=现在（最新认知）"),
    baseline: str = Query("v1"),
    with_deviation: bool = Query(True),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    asof_ms = _to_ms(asof, default=int(datetime.now(TZ).timestamp() * 1000))
    recorded_ms = _to_ms(recorded_asof, default=None) if recorded_asof else None

    data = query.state(
        db,
        asof_ms,
        ids=_ids(ids),
        types=_types(types),
        recorded_asof_ms=recorded_ms,
        baseline=baseline,
        with_deviation=with_deviation,
    )
    data["asof_iso"] = _iso(asof_ms)
    data["recorded_asof_iso"] = _iso(recorded_ms or data.get("now_ms"))
    return {"code": 0, "data": data}


@router.get("/kpi")
def kpi(
    asof: str = Query(""),
    types: str = Query("", description="缺省为全部对象"),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    asof_ms = _to_ms(asof, default=query.now_ms())
    data = query.kpi_at(db, asof_ms, types=_types(types))
    data["asof_iso"] = _iso(asof_ms)
    return {"code": 0, "data": data}


@router.get("/events")
def events(
    objectId: str = Query(""),
    type: str = Query(""),
    from_ms: str = Query(""),
    to_ms: str = Query(""),
    cursor: int = Query(0, ge=0, description="只返回 seq 大于该值的事件"),
    limit: int = Query(200, ge=1, le=1000),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    clauses = ["seq > %s"]
    params: List[Any] = [cursor]
    if objectId:
        clauses.append("object_id=%s")
        params.append(objectId)
    if type:
        clauses.append("type=%s")
        params.append(type)
    if from_ms:
        clauses.append("ts_ms >= %s")
        params.append(_to_ms(from_ms))
    if to_ms:
        clauses.append("ts_ms < %s")
        params.append(_to_ms(to_ms))

    sql = (
        "SELECT event_id, seq, object_id, type, ts_ms, eff_from_ms, payload, source, "
        "data_quality, recorded_at_ms FROM eng_event "
        f"WHERE {' AND '.join(clauses)} ORDER BY seq ASC LIMIT %s"
    )
    with db.cursor() as cur:
        cur.execute(sql, (*params, limit))
        rows = cur.fetchall()
    for row in rows:
        row["payload"] = store.loads(row.get("payload"), {})
        row["ts_iso"] = _iso(row["ts_ms"])
    return {"code": 0, "data": {"items": rows, "next_cursor": rows[-1]["seq"] if rows else cursor}}


@router.get("/timeline")
def timeline(
    from_ms: str = Query("", alias="from"),
    to_ms: str = Query("", alias="to"),
    bucket: int = Query(int(DAY_MS), ge=3600000, description="桶宽（毫秒）"),
    types: str = Query(""),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    now = query.now_ms()
    start = _to_ms(from_ms, default=now - 365 * DAY_MS)
    end = _to_ms(to_ms, default=now)
    data = query.timeline(db, start, end, bucket, _types(types))
    data["from_iso"] = _iso(start)
    data["to_iso"] = _iso(end)
    return {"code": 0, "data": data}


@router.get("/gantt")
def gantt(
    from_ms: str = Query("", alias="from"),
    to_ms: str = Query("", alias="to"),
    level: Optional[float] = Query(None),
    baseline: str = Query("v1"),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    start = _to_ms(from_ms, default=query.now_ms() - 365 * DAY_MS)
    end = _to_ms(to_ms, default=query.now_ms())

    objects = store.fetch_objects(db, object_type="stope", level_z=level)
    object_ids = [obj["id"] for obj in objects]
    if not object_ids:
        return {"code": 0, "data": {"from": start, "to": end, "items": []}}

    plans = query._plan_stages(db, object_ids, baseline)  # noqa: SLF001 - 同包内复用
    actual = query.intervals(db, ids=object_ids, types=["stope"])
    actual_by_object: Dict[str, List[Dict[str, Any]]] = {}
    for row in actual:
        actual_by_object.setdefault(row["object_id"], []).append(row)

    items = []
    for obj in objects:
        items.append({
            "object_id": obj["id"],
            "name": obj["name"],
            "level_z": obj["level_z"],
            "geom_source": obj["geom_source"],
            "plan": plans.get(obj["id"], []),
            "actual": actual_by_object.get(obj["id"], []),
        })
    return {"code": 0, "data": {"from": start, "to": end, "items": items}}


@router.get("/compare")
def compare(
    t1: str = Query(...),
    t2: str = Query(...),
    types: str = Query(""),
    mode: str = Query("actual"),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    data = query.compare(db, _to_ms(t1), _to_ms(t2), _types(types), mode)
    data["t1_iso"] = _iso(data["t1"])
    data["t2_iso"] = _iso(data["t2"])
    return {"code": 0, "data": data}


@router.get("/violations")
def violations(
    objectId: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
    db: Connection = Depends(get_db),
):
    _ensure(db)
    sql = "SELECT * FROM eng_violation"
    params: List[Any] = []
    if objectId:
        sql += " WHERE object_id=%s"
        params.append(objectId)
    sql += " ORDER BY id DESC LIMIT %s"
    params.append(limit)
    with db.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    for row in rows:
        row["detail"] = store.loads(row.get("detail"), {})
    return {"code": 0, "data": {"items": rows}}


@router.post("/events", dependencies=[Depends(require_token)])
def write_events(payload: Dict[str, Any] = Body(..., description='{"events":[...]}')):
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return {"code": 400, "message": "请求体需为 {\"events\": [...]}"}
    result = ingest.write_events(events, project=True, mirror=True)
    return {"code": 0, "data": result}


@router.post("/rebuild", dependencies=[Depends(require_token)])
def rebuild(db: Connection = Depends(get_db)):
    _ensure(db)
    result = projection.rebuild_all(db)
    db.commit()
    return {"code": 0, "data": result}


@router.post("/seed", dependencies=[Depends(require_token)])
def seed_endpoint(reset: bool = Query(False, description="先清空 eng_* 再写入")):
    result = seed_service.seed(reset=reset)
    if not result.get("ok"):
        return {"code": 503, "message": result.get("reason")}
    return {"code": 0, "data": result}
