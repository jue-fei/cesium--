"""工程时序存储层（MySQL 5.7 兼容）

- 连接沿用 app.database.DB_CONFIG（与既有模块同一份配置）；
- 建表惰性执行 sql/eng_schema.sql，数据库不可用时返回降级而不是抛异常；
- 不引入 ORM，保持与现有 pymysql + DictCursor 风格一致。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymysql
from pymysql.cursors import DictCursor

from app.database import DB_CONFIG

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "sql" / "eng_schema.sql"

_tables_ready = False
_last_error_at = 0.0


def connect() -> pymysql.connections.Connection:
    return pymysql.connect(**DB_CONFIG)


def available() -> bool:
    try:
        conn = connect()
        conn.close()
        return True
    except Exception:  # noqa: BLE001 - 可用性探测
        return False


def _log_once(message: str) -> None:
    global _last_error_at
    import time

    now = time.time()
    if now - _last_error_at >= 60:
        _last_error_at = now
        logger.warning(message)


def _statements() -> List[str]:
    text = _SCHEMA_PATH.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.strip().startswith("--")]
    body = "\n".join(lines)
    return [chunk.strip() for chunk in body.split(";") if chunk.strip()]


def ensure_tables(conn: Optional[pymysql.connections.Connection] = None) -> bool:
    """惰性建表。失败返回 False（接口降级，不阻断主链路）。"""
    global _tables_ready
    if _tables_ready:
        return True

    own = conn is None
    try:
        conn = conn or connect()
        with conn.cursor() as cur:
            for statement in _statements():
                cur.execute(statement)
        conn.commit()
        _tables_ready = True
        return True
    except Exception as exc:  # noqa: BLE001
        _log_once(f"[eng.store] 建表失败（降级）：{exc}")
        return False
    finally:
        if own and conn is not None:
            conn.close()


def loads(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def fetch_object(conn, object_id: str) -> Optional[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM eng_object WHERE id=%s", (object_id,))
        row = cur.fetchone()
    if not row:
        return None
    row["geom_params"] = loads(row.get("geom_params"), {})
    row["attrs"] = loads(row.get("attrs"), {})
    row["links"] = loads(row.get("links"), {})
    return row


def fetch_objects(
    conn,
    object_type: Optional[str] = None,
    level_z: Optional[float] = None,
    ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if object_type:
        clauses.append("type=%s")
        params.append(object_type)
    if level_z is not None:
        clauses.append("level_z=%s")
        params.append(level_z)
    if ids:
        placeholders = ",".join(["%s"] * len(ids))
        clauses.append(f"id IN ({placeholders})")
        params.extend(ids)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM eng_object{where} ORDER BY level_z DESC, id"

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    for row in rows:
        row["geom_params"] = loads(row.get("geom_params"), {})
        row["attrs"] = loads(row.get("attrs"), {})
        row["links"] = loads(row.get("links"), {})
    return rows


def event_watermark(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM eng_event")
        row = cur.fetchone()
    return int((row or {}).get("seq") or 0)
