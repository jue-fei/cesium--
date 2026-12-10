"""矿体资产读取：从三维瓦片目录派生真实采场对象。

为什么不用 bbox 半长当采场宽度（审阅 P0-1 / P1-3）：
    12 个采场子节点的 boundingVolume.box 半宽都是 12.59 m，而相邻采场
    中心距只有 12.48 m；直接按 bbox 画会得到 25 m 宽、互相重叠的采场。
    采场宽度取「同中段相邻中心距的中位数」，与现场资料 12 m 相互印证。

只读文件，不碰数据库；文件缺失时返回空列表，由 seed 走 design 兜底。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_ASSET_ROOT = (
    Path(__file__).resolve().parents[4] / "cesium1" / "public" / "3d" / "ashele"
)
_STOPE_TILESET = _ASSET_ROOT / "quankuang" / "stope" / "tileset.json"
_STOPE_COMPONENTS = _ASSET_ROOT / "quankuang" / "stope" / "components.json"
_MODEL_ASSETS = Path(__file__).resolve().parent / "model_assets.json"


def _load_json(path: Path) -> Optional[Any]:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:  # noqa: BLE001 - 资产缺失属预期降级
        logger.warning("[eng.assets] 读取失败 %s: %s", path, exc)
        return None


def _iter_tile_children(node: Dict[str, Any]):
    for child in node.get("children") or []:
        yield child
        yield from _iter_tile_children(child)


def _component_names() -> Dict[str, str]:
    data = _load_json(_STOPE_COMPONENTS) or []
    return {item.get("id"): item.get("name") for item in data if item.get("id")}


def real_stopes() -> List[Dict[str, Any]]:
    """返回 12 个真实采场的对象定义（mine 系坐标）。

    每项：id/name/level_z/center/size/mid_z/width_source
    """
    tileset = _load_json(_STOPE_TILESET)
    if not tileset:
        return []

    names = _component_names()
    raw: List[Dict[str, Any]] = []

    for child in _iter_tile_children(tileset.get("root") or {}):
        uri = str((child.get("content") or {}).get("uri") or "")
        if "cc_" not in uri:
            continue
        stope_id = Path(uri).stem
        transform = child.get("transform") or []
        if len(transform) < 15:
            continue
        center = [float(transform[12]), float(transform[13]), float(transform[14])]

        box = (child.get("boundingVolume") or {}).get("box") or []
        if len(box) < 12:
            continue
        # box: [cx,cy,cz, hx,0,0, 0,hy,0, 0,0,hz]
        half_x = abs(float(box[3])) + abs(float(box[6])) + abs(float(box[9]))
        half_y = abs(float(box[4])) + abs(float(box[7])) + abs(float(box[10]))
        half_z = abs(float(box[5])) + abs(float(box[8])) + abs(float(box[11]))

        raw.append({
            "id": stope_id,
            "name": names.get(stope_id) or stope_id,
            "center": center,
            "half": [half_x, half_y, half_z],
        })

    if not raw:
        return []

    # 中段：模型里 0 中段中心 z=25（底板≈0），+100 中段中心 z=125
    for item in raw:
        item["level_z"] = float(round(item["center"][2] - item["half"][2] + 0.5))

    # 同中段相邻中心距的中位数 → 采场宽度
    result: List[Dict[str, Any]] = []
    by_level: Dict[float, List[Dict[str, Any]]] = {}
    for item in raw:
        by_level.setdefault(item["level_z"], []).append(item)

    for level, items in by_level.items():
        ordered = sorted(items, key=lambda i: i["center"][1])
        gaps = [
            abs(ordered[i + 1]["center"][1] - ordered[i]["center"][1])
            for i in range(len(ordered) - 1)
        ]
        spacing = round(median(gaps), 2) if gaps else round(2 * items[0]["half"][1], 2)
        for item in items:
            width = spacing if 8.0 <= spacing <= 20.0 else round(2 * item["half"][1], 2)
            result.append({
                "id": item["id"],
                "name": item["name"],
                "level_z": level,
                "center": [round(v, 3) for v in item["center"]],
                "size": [
                    round(2 * item["half"][0], 2),
                    round(width, 2),
                    round(2 * item["half"][2], 2),
                ],
                "width_source": "center_spacing" if width == spacing else "bbox",
                "raw_half_width": round(item["half"][1], 2),
                # 真实模型绑定：4D 驱动 tileset（裁剪生长）+ 聚合模型组件名
                "model": {
                    "tileset": f"drive/stope/{item['id']}",
                    "component": item["id"],
                },
            })

    result.sort(key=lambda i: (i["level_z"], i["id"]))
    return result


def real_stope_summary() -> Dict[str, Any]:
    """给 /meta 用的资产摘要。"""
    stopes = real_stopes()
    levels: Dict[float, int] = {}
    for item in stopes:
        levels[item["level_z"]] = levels.get(item["level_z"], 0) + 1
    return {
        "count": len(stopes),
        "levels": {str(int(k)): v for k, v in sorted(levels.items())},
        "asset_root": str(_ASSET_ROOT),
        "available": bool(stopes),
    }


# ─── 模型几何资产（tools/extract-model-geometry.mjs 的输出）──────────────
def load_model_assets() -> Dict[str, Any]:
    """读取由提取工具生成的真实模型几何（巷道分段/中心线/采场包围盒）。"""
    data = _load_json(_MODEL_ASSETS)
    if not isinstance(data, dict):
        return {}
    return data


def real_drifts(max_level_z: float = 900.0) -> List[Dict[str, Any]]:
    """返回真实巷道对象定义（mine 系折线 + tunnel_solid 分段绑定）。

    数据来源 model_assets.json（由真实 3D Tiles 提取）：
    - polyline3：中心线折线（tn_* LINES 真值；未匹配实体段时用段中心序列拟合）
    - model.segments：实体段 component → 链距比例（掘进分段显隐驱动）
    - 断面尺寸先用设计值（4.8×4.0），接入真实断面数据后替换
    """
    assets_data = load_model_assets()
    tunnels = assets_data.get("tunnels") or []
    centerlines = {c["id"]: c for c in assets_data.get("centerlines") or []}
    result: List[Dict[str, Any]] = []
    for t in tunnels:
        polyline = t.get("polyline3")
        if not polyline or len(polyline) < 2:
            continue
        # 以实体网格 z 均值作为巷道高程（中段归属）
        zs = [s["center"][2] for s in t.get("segments") or []]
        if not zs:
            continue
        level_z = float(round(sum(zs) / len(zs)))
        if level_z > max_level_z:
            continue  # 地表/斜坡道高处巷道不进 4D 台账
        segments = {
            s["component"]: s.get("chainage_ratio", 0.0)
            for s in t.get("segments") or []
        }
        polyline = [[round(p[0], 2), round(p[1], 2), round(p[2], 2)] for p in polyline]
        length = 0.0
        for i in range(1, len(polyline)):
            a, b = polyline[i - 1], polyline[i]
            length += ((a[0]-b[0])**2 + (a[1]-b[1])**2 + (a[2]-b[2])**2) ** 0.5
        center = [
            round(sum(p[0] for p in polyline) / len(polyline), 2),
            round(sum(p[1] for p in polyline) / len(polyline), 2),
            round(sum(p[2] for p in polyline) / len(polyline), 2),
        ]
        result.append({
            "id": t["id"],
            "name": f"巷道 {t['id'].replace('tn_', '').lstrip('0') or '0'}",
            "level_z": level_z,
            "center": center,
            "size": [round(length, 2), 4.8, 4.0],
            "polyline3": polyline,
            "length_m": round(length, 2),
            "model": {
                "tileset": f"drive/drift/{t['id']}",
                "tile": t["id"],
                "component_prefix": t["id"],
                "segments": segments,
            },
        })
    return result


def model_asset_summary() -> Dict[str, Any]:
    """给 /meta 用的真实模型几何摘要。"""
    data = load_model_assets()
    tunnels = data.get("tunnels") or []
    stopes = data.get("stopes") or []
    return {
        "available": bool(tunnels or stopes),
        "tunnel_count": len(tunnels),
        "tunnel_segments": sum(t.get("segment_count", 0) for t in tunnels),
        "stope_count": len(stopes),
    }
