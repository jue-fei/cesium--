"""地应力实测数据服务（T2：静动结合的数据底座）

表：geostress_measured（见 sql/geostress_schema.sql）
- 首次访问惰性建表 + 种子（三中段现场实测，可溯源到报告页码）
- stress_at_depth(z)：按标高分段线性插值 σ1/方位/倾角，端点钳制；
  供应力场边界与三维箭头图层消费（实测反演源）
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

import pymysql

logger = logging.getLogger(__name__)

try:
    from app.services.fusion.store import DB_CONFIG
except Exception:  # noqa: BLE001 - 无 DB 配置时回退种子数据
    DB_CONFIG = None

SURFACE_ELEV = 940.0  # 矿区地表标高（mine 系），依据地应力报告埋深反推

# 三中段现场实测种子（来源：地应力报告 表 5-4/5-7，Kaiser 校核）
_SEED = [
    {
        "level_name": "-50", "z_m": -50.0, "depth_m": 990.0,
        "s1_mpa": 41.4, "s1_dip_deg": 11.0, "s1_azimuth_deg": 243.0,
        "s2_mpa": 28.2, "s3_mpa": 24.5, "e_gpa": 48.46, "nu": 0.27,
        "method": "解除法", "source_ref": "报告 表5-4 (P41)",
    },
    {
        "level_name": "-100", "z_m": -100.0, "depth_m": 1040.0,
        "s1_mpa": 42.0, "s1_dip_deg": 12.0, "s1_azimuth_deg": 251.0,
        "s2_mpa": 30.2, "s3_mpa": 25.9, "e_gpa": 51.2, "nu": 0.25,
        "method": "解除法(41.6 Kaiser)", "source_ref": "报告 表5-4/5-7 (P42-43)",
    },
    {
        "level_name": "-150", "z_m": -150.0, "depth_m": 1090.0,
        "s1_mpa": 42.8, "s1_dip_deg": 13.0, "s1_azimuth_deg": 247.0,
        "s2_mpa": 34.5, "s3_mpa": 26.0, "e_gpa": None, "nu": None,
        "method": "解除法", "source_ref": "报告 表5-7",
    },
]

_tables_ready = False
_seed_ready = False


def _connect():
    if DB_CONFIG is None:
        return None
    try:
        return pymysql.connect(**DB_CONFIG)
    except Exception as e:  # noqa: BLE001
        logger.warning("[geostress] 数据库连接失败: %s", e)
        return None


def ensure_table() -> bool:
    global _tables_ready, _seed_ready
    if _tables_ready:
        return True
    conn = _connect()
    if conn is None:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `geostress_measured` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `level_name`    VARCHAR(32)  NOT NULL,
                  `z_m`           DOUBLE NOT NULL,
                  `depth_m`       DOUBLE NOT NULL,
                  `s1_mpa`        DOUBLE NOT NULL,
                  `s1_dip_deg`    DOUBLE NOT NULL,
                  `s1_azimuth_deg` DOUBLE NOT NULL,
                  `s2_mpa`        DOUBLE NULL,
                  `s3_mpa`        DOUBLE NULL,
                  `e_gpa`         DOUBLE NULL,
                  `nu`            DOUBLE NULL,
                  `method`        VARCHAR(32)  NULL,
                  `source_ref`    VARCHAR(128) NULL,
                  `created_at_ms` BIGINT NOT NULL,
                  KEY `idx_z` (`z_m`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
        conn.commit()
        _tables_ready = True
        _ensure_seed(conn)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("[geostress] 建表失败: %s", e)
        return False
    finally:
        conn.close()


def _ensure_seed(conn) -> None:
    global _seed_ready
    if _seed_ready:
        return
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM `geostress_measured`")
            row = cur.fetchone()
            if row and int(row.get("c") or 0) == 0:
                now = int(time.time() * 1000)
                for item in _SEED:
                    cur.execute(
                        "INSERT INTO `geostress_measured` "
                        "(level_name, z_m, depth_m, s1_mpa, s1_dip_deg, s1_azimuth_deg, "
                        " s2_mpa, s3_mpa, e_gpa, nu, method, source_ref, created_at_ms) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (
                            item["level_name"], item["z_m"], item["depth_m"],
                            item["s1_mpa"], item["s1_dip_deg"], item["s1_azimuth_deg"],
                            item["s2_mpa"], item["s3_mpa"], item["e_gpa"], item["nu"],
                            item["method"], item["source_ref"], now,
                        ),
                    )
            conn.commit()
            _seed_ready = True
    except Exception as e:  # noqa: BLE001
        logger.warning("[geostress] 种子写入失败: %s", e)


def list_measured() -> List[Dict[str, Any]]:
    if not ensure_table():
        return [dict(item, source="report") for item in _SEED]
    conn = _connect()
    if conn is None:
        return [dict(item, source="report") for item in _SEED]
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, level_name, z_m, depth_m, s1_mpa, s1_dip_deg, s1_azimuth_deg, "
                "s2_mpa, s3_mpa, e_gpa, nu, method, source_ref "
                "FROM `geostress_measured` ORDER BY z_m DESC"
            )
            rows = cur.fetchall()
            return [{**r, "source": "report"} for r in rows]
    except Exception as e:  # noqa: BLE001
        logger.warning("[geostress] 查询失败: %s", e)
        return [dict(item, source="report") for item in _SEED]
    finally:
        conn.close()


def _interp_rows() -> List[Dict[str, float]]:
    return sorted(list_measured(), key=lambda r: r["z_m"])  # z 升序（深→浅）


def stress_at_depth(z_m: float) -> Optional[Dict[str, Any]]:
    """按标高分段线性插值 σ1/方位/倾角；端点钳制。

    返回 {z_m, s1_mpa, s1_azimuth_deg, s1_dip_deg, s2_mpa, s3_mpa, source}，
    source = 'measured'（命中实测点）或 'interp'。
    """
    rows = _interp_rows()
    if not rows:
        return None
    zs = [r["z_m"] for r in rows]

    def lerp(key: str) -> float:
        vals = [r[key] for r in rows]
        if z_m <= zs[0]:
            i, j, ratio = 0, 1, 0.0 if len(zs) > 1 else 0.0
        elif z_m >= zs[-1]:
            i, j, ratio = len(zs) - 2, len(zs) - 1, 1.0
        else:
            for k in range(len(zs) - 1):
                if zs[k] <= z_m <= zs[k + 1]:
                    i, j = k, k + 1
                    span = zs[j] - zs[i]
                    ratio = 0.0 if span <= 0 else (z_m - zs[i]) / span
                    break
        return vals[i] + (vals[j] - vals[i]) * ratio

    exact = next((r for r in rows if abs(r["z_m"] - z_m) < 1e-6), None)
    out = {
        "z_m": round(z_m, 2),
        "s1_mpa": round(lerp("s1_mpa"), 2),
        "s1_azimuth_deg": round(lerp("s1_azimuth_deg"), 1),
        "s1_dip_deg": round(lerp("s1_dip_deg"), 1),
        "s2_mpa": round(lerp("s2_mpa"), 2),
        "s3_mpa": round(lerp("s3_mpa"), 2),
        "source": "measured" if exact else "interp",
    }
    if exact:
        out["source_ref"] = exact.get("source_ref")
        out["level_name"] = exact.get("level_name")
        out["method"] = exact.get("method")
    return out
