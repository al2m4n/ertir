"""Retention: run I/O past its retention is deleted.

What must hold:

* run I/O older than its agent's retention (or the platform's, where the agent sets none) goes; the
  rest stays, and so do the run and its spans;
* retention 0 keeps everything, and one instance sweeps at a time.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
from _db import plain_dsn
from _ir import trivial_ir
from anyio.from_thread import BlockingPortal
from fastapi.testclient import TestClient
from theygent_control_plane.retention import IO_RETENTION_KEY, RetentionSweeper, SweepResult
from theygent_control_plane.run import new_ulid

NOW = datetime(2026, 10, 11, 12, tzinfo=UTC)


def rows(pg_url: str, query: str) -> list[dict[str, Any]]:
    async def go() -> list[dict[str, Any]]:
        conn = await asyncpg.connect(dsn=plain_dsn(pg_url))
        try:
            return [dict(r) for r in await conn.fetch(query)]
        finally:
            await conn.close()

    return asyncio.run(go())


def sweeper(client: TestClient, *, io_days: int = 0, now: datetime = NOW) -> Any:
    values = {IO_RETENTION_KEY: io_days}

    async def setting(key: str) -> Any:
        return values[key]

    return RetentionSweeper(client.app.state.sessionmaker, setting, clock=lambda: now)


def portal(client: TestClient) -> BlockingPortal:
    assert client.portal is not None, "the client is used outside its context"
    return client.portal


def sweep(client: TestClient, **kwargs: Any) -> SweepResult:
    return portal(client).call(sweeper(client, **kwargs).sweep)


def _agent_with_io(client: TestClient, retention_seconds: int | None) -> tuple[str, str]:
    """A saved agent with full I/O capture (and its own retention, if given), run once."""
    saved = client.post("/agents", json={"ir": {**trivial_ir(), "id": f"agt_{new_ulid()}"}})
    assert saved.status_code == 201, saved.text
    agent_id = saved.json()["id"]
    policy: dict[str, Any] = {"io_capture": "full"}
    if retention_seconds is not None:
        policy["io_retention_seconds"] = retention_seconds
    assert client.put(f"/agents/{agent_id}/io-policy", json=policy).status_code == 200
    run = client.post(f"/agents/{agent_id}/runs", json={"input": "hi", "stream": False})
    assert run.status_code == 200, run.text
    return agent_id, run.json()["runId"]


def _age_io(pg_url: str, run_id: str, age: timedelta) -> None:
    async def go() -> None:
        conn = await asyncpg.connect(dsn=plain_dsn(pg_url))
        try:
            await conn.execute(
                "UPDATE node_io SET created_at = $1 WHERE run_id = $2", NOW - age, run_id
            )
        finally:
            await conn.close()

    asyncio.run(go())


def _io_runs(pg_url: str) -> dict[str, int]:
    found = rows(pg_url, "SELECT run_id, count(*) AS n FROM node_io GROUP BY run_id")
    return {r["run_id"]: r["n"] for r in found}


def test_run_io_past_its_agents_retention_is_deleted(client: TestClient, pg_url: str) -> None:
    _, short_old = _agent_with_io(client, 3600)
    _, short_new = _agent_with_io(client, 3600)
    _, keep_old = _agent_with_io(client, None)
    _age_io(pg_url, short_old, timedelta(hours=2))
    _age_io(pg_url, short_new, timedelta(minutes=10))
    _age_io(pg_url, keep_old, timedelta(days=30))
    before = _io_runs(pg_url)
    assert before[short_old] > 0
    result = sweep(client, io_days=0)
    # Only I/O older than its own agent's hour goes; no platform retention keeps the rest.
    assert result.expired_io == before[short_old]
    assert _io_runs(pg_url) == {short_new: before[short_new], keep_old: before[keep_old]}
    # The run itself, and its spans, stay.
    assert client.get(f"/runs/{short_old}/trace").json()["spans"]


def test_the_platform_retention_covers_agents_without_their_own(
    client: TestClient, pg_url: str
) -> None:
    _, own_new = _agent_with_io(client, 30 * 86_400)
    _, plain_old = _agent_with_io(client, None)
    _, plain_new = _agent_with_io(client, None)
    _age_io(pg_url, own_new, timedelta(days=5))  # the agent's own 30 days win
    _age_io(pg_url, plain_old, timedelta(days=5))
    _age_io(pg_url, plain_new, timedelta(hours=1))
    sweep(client, io_days=2)
    assert set(_io_runs(pg_url)) == {own_new, plain_new}


@pytest.mark.parametrize("seconds", [0, -5])
def test_an_agents_own_retention_must_be_positive(client: TestClient, seconds: int) -> None:
    saved = client.post("/agents", json={"ir": trivial_ir()})
    answer = client.put(
        f"/agents/{saved.json()['id']}/io-policy",
        json={"io_capture": "full", "io_retention_seconds": seconds},
    )
    assert answer.status_code == 422


def test_retention_zero_keeps_every_row(client: TestClient, pg_url: str) -> None:
    _, old = _agent_with_io(client, None)
    _age_io(pg_url, old, timedelta(days=365))
    before = _io_runs(pg_url)
    assert sweep(client, io_days=0) == SweepResult()
    assert _io_runs(pg_url) == before


def test_one_instance_sweeps_at_a_time(client: TestClient, pg_url: str) -> None:
    _, old = _agent_with_io(client, 3600)
    _age_io(pg_url, old, timedelta(hours=2))
    before = _io_runs(pg_url)

    async def held() -> SweepResult:
        conn = await asyncpg.connect(dsn=plain_dsn(pg_url))
        try:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(hashtext('theygent_retention'))")
                return await sweeper(client).sweep()
        finally:
            await conn.close()

    assert portal(client).call(held) == SweepResult()
    assert sweep(client).expired_io == before[old]
