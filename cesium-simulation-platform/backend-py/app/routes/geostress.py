"""地应力实测接口（T2：静动结合的数据底座）

GET  /api/geostress/measured      三中段实测列表（可溯源报告页码）
GET  /api/geostress/field?z=      按标高插值 σ1/方位/倾角（实测反演源）
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.services.geostress import service

router = APIRouter(prefix="/api/geostress", tags=["地应力实测"])


@router.get("/measured")
def measured():
    return {"code": 0, "data": service.list_measured()}


@router.get("/field")
def field(z: float = Query(..., description="矿区标高（mine 系 z）")):
    out = service.stress_at_depth(z)
    if out is None:
        return {"code": 1, "data": None, "msg": "无实测数据"}
    return {"code": 0, "data": out}
