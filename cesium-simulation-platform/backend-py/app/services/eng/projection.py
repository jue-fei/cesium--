"""投影：把事件流归约成状态区间（唯一写入口）

对应设计 v2 第 7 章 + 审阅 P0-6：
- 追加事件后只对「受影响对象」重投影；
- 与当前行比对时只比业务内容（valid_from / stage / progress），不比较 tx_from，
  避免"记录时间变了就换版本"的抖动；
- 旧行只关账（tx_to_ms）不删除，保留"按当时认知"视图；
- 关账时间取本批事件的最大 recorded_at，保证重建可复现；
- 唯一键 uk_state(object_id, valid_from_ms, tx_from_ms) + INSERT IGNORE 保证幂等。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional

from app.services.eng import store
from app.services.eng.reducer import fold

logger = logging.getLogger(__name__)

_EPS = 1e-9


def now_ms() -> int:
    return int(time.time() * 1000)


def _rows_hash(rows: List[Dict[str, Any]]) -> str:
    payload = [
        [
            int(row["valid_from_ms"]),
            row["stage"],
            round(float(row["progress_from"]), 9),
            row.get("data_quality") or "reported",
        ]
        for row in sorted(rows, key=lambda r: int(r["valid_from_ms"]))
    ]
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _same_content(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    return (
        int(old["valid_from_ms"]) == int(new["valid_from_ms"])
        and str(old["stage"]) == str(new["stage"])
        and abs(float(old["progress_from"]) - float(new["progress_from"])) < _EPS
    )


def _fetch_events(conn, object_id: str) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM eng_event WHERE object_id=%s "
            "ORDER BY ts_ms ASC, eff_from_ms ASC, seq ASC",
            (object_id,),
        )
        rows = cur.fetchall()
    for row in rows:
        row["payload"] = store.loads(row.get("payload"), {})
    return rows


def _current_rows(conn, object_id: str) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM eng_state WHERE object_id=%s AND tx_to_ms IS NULL "
            "ORDER BY valid_from_ms ASC",
            (object_id,),
        )
        rows = cur.fetchall()
    for row in rows:
        row["attrs"] = store.loads(row.get("attrs"), {})
    return rows


def _close_row(conn, row_id: int, tx_to_ms: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE eng_state SET tx_to_ms=%s WHERE id=%s AND tx_to_ms IS NULL",
            (tx_to_ms, row_id),
        )


def _insert_row(conn, object_id: str, row: Dict[str, Any], tx_from_ms: int) -> None:
    tx_from_ms = int(row.get("recorded_at_ms") or tx_from_ms)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT IGNORE INTO eng_state "
            "(object_id, valid_from_ms, valid_to_ms, stage, progress_from, unit, attrs, "
            " data_quality, tx_from_ms, tx_to_ms, source_event_id) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s)",
            (
                object_id,
                int(row["valid_from_ms"]),
                row.get("valid_to_ms"),
                row["stage"],
                float(row["progress_from"]),
                row.get("unit"),
                store.dumps(row.get("attrs") or {}),
                row.get("data_quality") or "reported",
                tx_from_ms,
                row.get("source_event_id"),
            ),
        )


def _refresh_valid_to(conn, object_id: str) -> None:
    rows = _current_rows(conn, object_id)
    for index, row in enumerate(rows):
        expected = rows[index + 1]["valid_from_ms"] if index + 1 < len(rows) else None
        current = row.get("valid_to_ms")
        if (expected is None and current is not None) or (
            expected is not None and current != expected
        ):
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE eng_state SET valid_to_ms=%s WHERE id=%s",
                    (expected, row["id"]),
                )


def _replace_violations(conn, object_id: str, violations: List[Dict[str, Any]]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM eng_violation WHERE object_id=%s AND event_id IS NOT NULL",
            (object_id,),
        )
        for item in violations:
            cur.execute(
                "INSERT INTO eng_violation (object_id, event_id, kind, detail, created_at_ms) "
                "VALUES (%s,%s,%s,%s,%s)",
                (
                    object_id,
                    item.get("event_id"),
                    item.get("kind"),
                    store.dumps(item.get("detail") or {}),
                    int(item.get("ts_ms") or now_ms()),
                ),
            )


def project_object(
    conn,
    object_id: str,
    recorded_at_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """重投影单个对象。返回统计信息。"""
    obj = store.fetch_object(conn, object_id)
    if not obj:
        return {"object_id": object_id, "skipped": "object_not_found"}

    # 对象头行锁：同一对象串行投影，不同对象互不阻塞
    with conn.cursor() as cur:
        cur.execute(
            "SELECT object_id FROM eng_object_head WHERE object_id=%s FOR UPDATE",
            (object_id,),
        )
        head = cur.fetchone()
        if not head:
            cur.execute(
                "INSERT INTO eng_object_head (object_id) VALUES (%s)",
                (object_id,),
            )

    events = _fetch_events(conn, object_id)
    rows, violations = fold(obj, events)

    if recorded_at_ms is None:
        recorded_at_ms = max(
            [int(ev.get("recorded_at_ms") or 0) for ev in events] or [now_ms()]
        )
    recorded_at_ms = int(recorded_at_ms)

    current = _current_rows(conn, object_id)
    matched_old = set()
    inserted = 0

    for new in rows:
        match = next(
            (old for old in current if _same_content(old, new) and old["id"] not in matched_old),
            None,
        )
        if match is not None:
            matched_old.add(match["id"])
            continue
        _insert_row(conn, object_id, new, recorded_at_ms)
        inserted += 1

    closed = 0
    for old in current:
        if old["id"] in matched_old:
            continue
        # 关账时间取"替代它的新行"的记录时间；找不到则用本批最大记录时间
        replacement = next(
            (new for new in rows if int(new["valid_from_ms"]) == int(old["valid_from_ms"])),
            None,
        )
        tx_to = int(
            (replacement or {}).get("recorded_at_ms") or recorded_at_ms
        )
        _close_row(conn, old["id"], tx_to)
        closed += 1

    _refresh_valid_to(conn, object_id)
    _replace_violations(conn, object_id, violations)

    current_after = _current_rows(conn, object_id)
    digest = _rows_hash(current_after)
    last_seq = int(events[-1].get("seq") or 0) if events else 0

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO eng_object_head "
            "(object_id, last_event_seq, event_count, proj_hash, projected_at_ms, violation_count) "
            "VALUES (%s,%s,%s,%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE last_event_seq=VALUES(last_event_seq), "
            "event_count=VALUES(event_count), proj_hash=VALUES(proj_hash), "
            "projected_at_ms=VALUES(projected_at_ms), violation_count=VALUES(violation_count)",
            (
                object_id,
                last_seq,
                len(events),
                digest,
                recorded_at_ms,
                len(violations),
            ),
        )

    return {
        "object_id": object_id,
        "events": len(events),
        "rows": len(current_after),
        "inserted": inserted,
        "closed": closed,
        "violations": len(violations),
        "hash": digest,
    }


def project_objects(
    conn, object_ids: List[str], recorded_at_ms: Optional[int] = None
) -> List[Dict[str, Any]]:
    return [project_object(conn, oid, recorded_at_ms) for oid in object_ids]


def rebuild_all(conn) -> Dict[str, Any]:
    """全量重建并比对哈希，用于夜间审计。"""
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM eng_object ORDER BY id")
        ids = [row["id"] for row in cur.fetchall()]

    mismatched: List[str] = []
    for object_id in ids:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT proj_hash FROM eng_object_head WHERE object_id=%s",
                (object_id,),
            )
            before = (cur.fetchone() or {}).get("proj_hash")
        result = project_object(conn, object_id)
        if before and result.get("hash") and before != result["hash"]:
            mismatched.append(object_id)

    return {"objects": len(ids), "mismatched": mismatched}
