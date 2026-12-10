"""4D 接口与投影的集成测试（默认跳过，需 ENG_DB_TESTS=1 且已写入种子）

运行：
    $env:ENG_DB_TESTS="1"; .venv\\Scripts\\python.exe -m pytest tests/services/eng/test_api.py -q
"""
from __future__ import annotations

import asyncio
import os

import httpx
import pytest

from app.services.eng import ingest, store

GATE = os.getenv("ENG_DB_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not GATE or not store.available(), reason="需要 MySQL 与 ENG_DB_TESTS=1"
)

DAY = 86400 * 1000


def _ms(text: str) -> int:
    from datetime import datetime, timedelta, timezone

    return int(datetime.fromisoformat(text).replace(
        tzinfo=timezone(timedelta(hours=8))).timestamp() * 1000)


@pytest.fixture(scope="module")
def conn():
    connection = store.connect()
    store.ensure_tables(connection)
    with connection.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM eng_object")
        count = int(cur.fetchone()["n"])
    if count == 0:
        pytest.skip("eng_* 为空，先运行 python -m app.services.eng.seed --reset")
    yield connection
    connection.close()


def _get(path: str):
    async def run():
        from main import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(run())


def test_state_has_active_stopes(conn):
    response = _get("/api/twin/eng/state?asof=2026-12-09T00:00:00%2B08:00&types=stope")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["items"]
    mucking = [i for i in data["items"] if i["stage"] == "mucking"]
    assert mucking, "2026-12-09 应至少有一个在采采场"
    for item in data["items"]:
        assert 0.0 <= item["progress"] <= 1.0
        if item["stage"] not in ("planned", "closed"):
            assert "plan" in item


def test_dual_temporal_views_differ(conn):
    before = _get(
        "/api/twin/eng/state?asof=2026-09-22T00:00:00%2B08:00"
        "&ids=DS-N100-03&recorded_asof=2026-10-15T00:00:00%2B08:00&with_deviation=false"
    ).json()["data"]["items"][0]
    after = _get(
        "/api/twin/eng/state?asof=2026-09-22T00:00:00%2B08:00"
        "&ids=DS-N100-03&recorded_asof=2026-12-20T00:00:00%2B08:00&with_deviation=false"
    ).json()["data"]["items"][0]
    assert before["stage"] == after["stage"] == "mucking"
    assert abs(before["progress"] - after["progress"]) > 0.01


def test_intervals_are_ordered(conn):
    data = _get("/api/twin/eng/intervals?types=stope").json()["data"]
    assert data["items"]
    by_object = {}
    for row in data["items"]:
        by_object.setdefault(row["object_id"], []).append(row["valid_from_ms"])
    for starts in by_object.values():
        assert starts == sorted(starts)


def test_timeline_and_compare(conn):
    timeline = _get(
        "/api/twin/eng/timeline?from=2025-01-01T00:00:00%2B08:00"
        "&to=2026-12-09T00:00:00%2B08:00&bucket=2592000000"
    ).json()["data"]
    assert timeline["items"]

    compared = _get(
        "/api/twin/eng/compare?t1=2025-01-01T00:00:00%2B08:00"
        "&t2=2026-12-09T00:00:00%2B08:00&types=stope"
    ).json()["data"]
    assert compared["counts"]["changed"] > 0


def test_kpi_matches_state(conn):
    state = _get(
        "/api/twin/eng/state?asof=2026-12-09T00:00:00%2B08:00&types=stope"
    ).json()["data"]
    kpi = _get("/api/twin/eng/kpi?asof=2026-12-09T00:00:00%2B08:00").json()["data"]
    mucking = [i for i in state["items"] if i["stage"] == "mucking"]
    assert kpi["active_stopes"] == len(mucking)


def test_ingest_is_idempotent(conn):
    object_id = "TEST-4D-01"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO eng_object (id, type, name, level_z, geom_type, geom_params, "
            "geom_source, links, attrs, created_at_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE name=VALUES(name)",
            (object_id, "drift", "幂等测试巷道", -50.0, "drift_chainage",
             store.dumps({"length_m": 100, "polyline3": [[0, 0, -48], [0, 100, -48]]}),
             "design", store.dumps({}), store.dumps({"length_m": 100}), _ms("2025-01-01")),
        )
    conn.commit()

    event = {
        "event_id": "test-4d-idem-1",
        "object_id": object_id,
        "type": "eng:drift:advance",
        "ts_ms": _ms("2025-02-01"),
        "payload": {"cum_m": 50},
        "source": "import",
        "data_quality": "demo",
        "recorded_at_ms": _ms("2025-02-01"),
    }
    first = ingest.write_events([event], project=True, mirror=False)
    second = ingest.write_events([event], project=True, mirror=False)
    assert first["accepted"] == 1
    assert second["duplicated"] == 1

    with conn.cursor() as cur:
        cur.execute("SELECT progress_from FROM eng_state WHERE object_id=%s AND tx_to_ms IS NULL", (object_id,))
        values = [float(row["progress_from"]) for row in cur.fetchall()]
    assert 0.49 < max(values) <= 0.5

    with conn.cursor() as cur:
        for table in ("eng_state", "eng_event", "eng_object_head", "eng_violation"):
            cur.execute(f"DELETE FROM {table} WHERE object_id=%s", (object_id,))
        cur.execute("DELETE FROM eng_object WHERE id=%s", (object_id,))
    conn.commit()
