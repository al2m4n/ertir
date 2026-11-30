"""Retention: what the control plane stops keeping in its hot tables, on a timer.

**Agent run I/O** (``node_io``). Captured inputs and outputs older than the agent's
``io_retention_seconds`` are deleted, or older than ``telemetry.io_retention_days`` where the
agent sets none (default 0: keep). These are payloads an admin chose to expire; the run, its spans
and its timing stay.

The sweep works in bounded batches, one transaction each. Only one instance sweeps at a time
(``pg_try_advisory_xact_lock``): a replica that finds the lock taken skips that batch.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger("theygent.control_plane.retention")

IO_RETENTION_KEY = "telemetry.io_retention_days"
#: Rows deleted per transaction.
BATCH = 5_000
#: Batches per sweep, so one tick never holds the database for long; the next tick continues.
MAX_BATCHES = 20
DEFAULT_INTERVAL_S = 3_600.0
_LOCK = text("SELECT pg_try_advisory_xact_lock(hashtext('theygent_retention'))")

#: The I/O rows past their retention: the agent's own period, else the platform's (in seconds).
_EXPIRED_IO = text(
    """
    DELETE FROM node_io WHERE id IN (
        SELECT n.id FROM node_io n
        JOIN run r ON r.id = n.run_id
        LEFT JOIN agent_io_policy p ON p.agent_id = r.graph_id
        WHERE COALESCE(NULLIF(GREATEST(p.io_retention_seconds, 0), 0), :default_seconds) > 0
          AND n.created_at < CAST(:now AS timestamptz) - make_interval(
              secs => COALESCE(NULLIF(GREATEST(p.io_retention_seconds, 0), 0), :default_seconds)
          )
        LIMIT :batch
    )
    """
)


@dataclass(frozen=True)
class SweepResult:
    expired_io: int = 0


async def _locked(session: AsyncSession) -> bool:
    return bool((await session.execute(_LOCK)).scalar_one())


class RetentionSweeper:
    """Runs the sweep every ``interval_s``. ``setting`` reads a setting's current value."""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        setting: Callable[[str], Awaitable[Any]],
        *,
        interval_s: float = DEFAULT_INTERVAL_S,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessionmaker = sessionmaker
        self._setting = setting
        self._interval_s = interval_s
        self._clock = clock
        self._task: asyncio.Task[None] | None = None

    async def sweep(self) -> SweepResult:
        now = self._clock()
        expired = 0
        default_days = int(await self._setting(IO_RETENTION_KEY) or 0)
        for _ in range(MAX_BATCHES):
            async with self._sessionmaker() as session, session.begin():
                if not await _locked(session):
                    break
                result = await session.execute(
                    _EXPIRED_IO,
                    {"default_seconds": max(default_days, 0) * 86_400, "now": now, "batch": BATCH},
                )
            count = getattr(result, "rowcount", 0) or 0
            expired += count
            if count < BATCH:
                break
        if expired:
            logger.info("retention.swept", extra={"expired_io": expired})
        return SweepResult(expired)

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return

        async def _loop() -> None:
            while True:
                await asyncio.sleep(self._interval_s)
                try:
                    await self.sweep()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # a failed sweep must not end the loop
                    logger.warning("retention.sweep_failed", extra={"error": type(exc).__name__})

        self._task = asyncio.get_running_loop().create_task(_loop())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
