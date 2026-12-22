"""Repositório de time blocks."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class TimeBlocksRepo:
    """Gerencia time blocks."""

    def __init__(self, store) -> None:
        self.store = store

    def suggest(
        self,
        title: str,
        description: str | None = None,
        scheduled_at: str | None = None,
        duration_minutes: int = 60,
        project_id: str | None = None,
    ) -> str:
        """Sugere um time block."""
        block_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        if scheduled_at is None:
            # Default: amanhã 9h
            from datetime import timedelta
            tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
            scheduled_at = tomorrow.replace(hour=9, minute=0, second=0, microsecond=0).isoformat()

        self.store.execute(
            """
            INSERT INTO time_blocks (id, title, description, scheduled_at, duration_minutes, status, project_id, created_at)
            VALUES (?, ?, ?, ?, ?, 'suggested', ?, ?)
            """,
            (block_id, title, description, scheduled_at, duration_minutes, project_id, now),
        )
        log.info("time_block_suggested", id=block_id, title=title, scheduled_at=scheduled_at)
        return block_id

    def list(
        self,
        status: str | None = None,
        from_date: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Lista time blocks."""
        sql = "SELECT * FROM time_blocks"
        params = []
        conditions = []

        if status:
            conditions.append("status = ?")
            params.append(status)
        if from_date:
            conditions.append("scheduled_at >= ?")
            params.append(from_date)

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY scheduled_at ASC LIMIT ?"
        params.append(limit)

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def accept(self, block_id: str) -> None:
        """Aceita um time block."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE time_blocks
            SET status = 'accepted', accepted_at = ?
            WHERE id = ?
            """,
            (now, block_id),
        )
        log.info("time_block_accepted", id=block_id)

    def complete(self, block_id: str) -> None:
        """Marca como completado."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE time_blocks
            SET status = 'completed', completed_at = ?
            WHERE id = ?
            """,
            (now, block_id),
        )
        log.info("time_block_completed", id=block_id)

    def get_for_day(self, date: str) -> list[dict[str, Any]]:
        """Retorna time blocks para um dia específico."""
        from datetime import timedelta

        day_start = datetime.fromisoformat(date).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)

        rows = self.store.query(
            """
            SELECT * FROM time_blocks
            WHERE scheduled_at >= ? AND scheduled_at < ?
            ORDER BY scheduled_at ASC
            """,
            (day_start.isoformat(), day_end.isoformat()),
        )
        return [dict(r) for r in rows]
