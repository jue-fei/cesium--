"""工程事件注册表（4D 状态内核）

职责：
- 定义对象类型、阶段顺序、事件类型、载荷契约；
- 提供事件校验与"事件 → 进度"的纯函数换算；
- 定义实时事件到孪生规则引擎的镜像映射（不是简单改 proc，必须重写 type）。

约定：
- 进度类事件一律带累计值（cum_*），重复投递与乱序都安全；
- 只有显式声明 "mode": "delta" 的载荷才按增量处理；
- 时间一律 epoch 毫秒。

MySQL 5.7 兼容：本模块不涉及 SQL。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

# ─── 对象类型与阶段 ─────────────────────────────────────────
OBJECT_TYPES = (
    "level",
    "stope",
    "fill",
    "void",
    "drift",
    "support",
    "muck_point",
    "equipment",
    "monitor",
)

STAGE_ORDER: Dict[str, Tuple[str, ...]] = {
    "stope": (
        "planned", "developed", "drilled", "blasted",
        "mucking", "filling", "cured", "closed",
    ),
    "drift": ("planned", "excavating", "in_service", "rehab", "closed"),
    "support": ("planned", "installing", "done"),
    "fill": ("pending", "filling", "cured"),
    "level": ("planned", "developing", "done"),
    "equipment": ("commissioned", "active", "maintenance", "retired"),
    "monitor": ("active", "offline"),
    "muck_point": ("active", "idle"),
    "void": ("open", "filled"),
}

# ─── 事件契约 ───────────────────────────────────────────────
# stage: 该事件把对象推进到的阶段（None 表示沿用当前阶段）
# cum:   载荷里的累计字段名
# design: 设计总量的来源（attrs 或 geom_params 的键）
EVENT_SPECS: Dict[str, Dict[str, Any]] = {
    "eng:stope:plan": {"object": "stope", "stage": "planned"},
    "eng:stope:develop": {"object": "stope", "stage": "developed"},
    "eng:stope:drill": {"object": "stope", "stage": "drilled"},
    "eng:stope:blast": {"object": "stope", "stage": "blasted"},
    "eng:stope:muck": {
        "object": "stope", "stage": "mucking",
        "cum": "cum_t", "design": "design_t", "unit": "t",
    },
    "eng:stope:fill_start": {"object": "stope", "stage": "filling"},
    "eng:stope:fill_progress": {
        "object": "stope", "stage": "filling",
        "cum": "fill_m3", "design": "void_m3", "unit": "m3",
    },
    "eng:stope:fill_done": {"object": "stope", "stage": "cured"},
    "eng:stope:close": {"object": "stope", "stage": "closed"},
    "eng:fill:progress": {
        "object": "fill", "stage": "filling",
        "cum": "cum_m3", "design": "volume_m3", "unit": "m3",
    },
    "eng:fill:done": {
        "object": "fill", "stage": "cured",
        "cum": "cum_m3", "design": "volume_m3", "unit": "m3",
    },
    "eng:drift:advance": {
        "object": "drift", "stage": "excavating",
        "cum": "cum_m", "design": "length_m", "unit": "m",
    },
    "eng:drift:blast": {"object": "drift", "stage": None},
    "eng:drift:breakthrough": {"object": "drift", "stage": "in_service"},
    "eng:drift:rehab": {"object": "drift", "stage": "rehab"},
    "eng:drift:baseline": {"object": "drift", "stage": None},
    "eng:stope:baseline": {"object": "stope", "stage": None},
    "eng:support:install": {
        "object": "support", "stage": "installing",
        "cum": "cum_count", "design": "count", "unit": "根",
    },
    "eng:correct": {"object": None, "stage": None},
}

# 允许的 source；实时来源才允许镜像到规则引擎
REALTIME_SOURCES = ("shift_report", "blast", "fill", "support", "dispatch")
VALID_SOURCES = REALTIME_SOURCES + ("manual", "correct", "seed", "import", "api")
VALID_QUALITY = ("measured", "reported", "demo")
QUALITY_RANK = {"demo": 0, "reported": 1, "measured": 2}


def stage_rank(object_type: str, stage: str) -> int:
    order = STAGE_ORDER.get(object_type)
    if not order or stage not in order:
        return -1
    return order.index(stage)


def design_total(obj: Dict[str, Any], key: str) -> Optional[float]:
    """从对象 attrs / geom_params 读取设计总量。"""
    attrs = obj.get("attrs") or {}
    params = obj.get("geom_params") or {}
    for source in (attrs, params):
        value = source.get(key)
        try:
            number = float(value)
            if number > 0:
                return number
        except (TypeError, ValueError):
            continue
    return None


def validate_event(
    obj: Dict[str, Any], ev: Dict[str, Any]
) -> Tuple[bool, Optional[str]]:
    """单条事件校验。返回 (是否通过, 拒绝原因)。"""
    event_type = str(ev.get("type") or "")
    spec = EVENT_SPECS.get(event_type)
    if spec is None:
        return False, f"未知事件类型 {event_type}"

    expected = spec.get("object")
    if expected and obj.get("type") != expected:
        return False, f"{event_type} 只能作用于 {expected}，对象是 {obj.get('type')}"

    source = str(ev.get("source") or "")
    if source not in VALID_SOURCES:
        return False, f"非法来源 {source}"

    quality = str(ev.get("data_quality") or "reported")
    if quality not in VALID_QUALITY:
        return False, f"非法数据质量 {quality}"

    ts_ms = ev.get("ts_ms")
    if not isinstance(ts_ms, int) or ts_ms <= 0:
        return False, "ts_ms 必须是正整数（epoch 毫秒）"

    payload = ev.get("payload") or {}
    if event_type == "eng:correct":
        if "stage" not in payload and "progress_from" not in payload:
            return False, "更正事件必须带 stage 或 progress_from"
        if ev.get("eff_from_ms") is not None:
            eff = ev.get("eff_from_ms")
            if not isinstance(eff, int) or eff <= 0 or eff > ts_ms:
                return False, "eff_from_ms 必须是正整数且不晚于 ts_ms"

    cum_key = spec.get("cum")
    if cum_key:
        value = payload.get(cum_key)
        if value is None:
            return False, f"{event_type} 缺少累计值 {cum_key}"
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False, f"{cum_key} 不是数值"
        if number < 0:
            return False, f"{cum_key} 不能为负"
        if spec.get("design") and design_total(obj, spec["design"]) is None:
            return False, f"对象缺少设计总量 {spec['design']}，无法换算进度"

    return True, None


def progress_of(
    obj: Dict[str, Any],
    ev: Dict[str, Any],
    prev_progress: float,
) -> Optional[float]:
    """把事件换算成 0..1 的进度。无进度语义的事件返回 None。"""
    spec = EVENT_SPECS.get(str(ev.get("type") or ""))
    if not spec:
        return None

    payload = ev.get("payload") or {}

    # 显式进度（0..1）优先：用于采准/凿岩等无累计量的阶段
    if "progress" in payload:
        try:
            return max(0.0, min(1.0, float(payload["progress"])))
        except (TypeError, ValueError):
            return None

    if not spec.get("cum"):
        return None

    total = design_total(obj, spec["design"])
    if not total:
        return None

    value = float(payload.get(spec["cum"]) or 0.0)
    # 不在这里截断上限：超采要由归约器记违规后再钳到 1.0
    if str(payload.get("mode") or "").lower() == "delta":
        return prev_progress + value / total
    return value / total


# ─── 规则镜像（P0-4）───────────────────────────────────────
# 注意：只改 proc 不会命中规则，必须把 type 重写成规则认识的类型。
MIRROR_TARGETS: Dict[str, Dict[str, Any]] = {
    "eng:stope:blast": {
        "target_type": "blasting:event:completed",
        "proc": "blasting",
        "require_link": "muck_point",
    },
    "eng:drift:breakthrough": {
        "target_type": "safety:drift:breakthrough",
        "proc": "safety",
        "require_link": None,
    },
}


def build_mirror_event(
    ev: Dict[str, Any], obj: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """把工程事件翻译成规则引擎认识的事件；不满足条件返回 None。"""
    rule = MIRROR_TARGETS.get(str(ev.get("type") or ""))
    if not rule:
        return None
    if str(ev.get("source") or "") not in REALTIME_SOURCES:
        return None

    links = obj.get("links") or {}
    link_key = rule.get("require_link")
    if link_key and not links.get(link_key):
        return None

    payload = ev.get("payload") or {}
    if rule["target_type"] == "blasting:event:completed":
        payload = {
            "eventId": ev.get("event_id"),
            "pile": {
                "pileId": links.get("muck_point"),
                "tonnage": payload.get("cum_t"),
                "gradePct": (obj.get("attrs") or {}).get("grade_pct"),
            },
            "source": "eng",
            "engObjectId": obj.get("id"),
        }
    else:
        payload = {
            "segmentId": obj.get("id"),
            "engObjectId": obj.get("id"),
            "source": "eng",
        }

    return {
        "type": rule["target_type"],
        "proc": rule["proc"],
        "payload": payload,
        "ts": ev.get("ts_ms", 0) / 1000.0,
        "source": "eng",
    }
