"""Repositório de commitments (compromissos)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class CommitmentsRepo:
    """Gerencia commitments."""

    def __init__(self, store) -> None:
        self.store = store

    def add(
        self,
        title: str,
        description: str | None = None,
        due_date: str | None = None,
        project_id: str | None = None,
    ) -> str:
        """Adiciona um commitment."""
        commitment_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        self.store.execute(
            """
            INSERT INTO commitments (id, title, description, due_date, status, created_at, updated_at, project_id)
            VALUES (?, ?, ?, ?, 'active', ?, ?, ?)
            """,
            (commitment_id, title, description, due_date, now, now, project_id),
        )
        log.info("commitment_added", id=commitment_id, title=title, due_date=due_date)
        return commitment_id

    def list(
        self,
        status: str | None = None,
        active_only: bool = True,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Lista commitments."""
        sql = "SELECT * FROM commitments"
        params = []
        conditions = []

        if status:
            conditions.append("status = ?")
            params.append(status)
        elif active_only:
            conditions.append("status = 'active'")

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY due_date ASC LIMIT ?"
        params.append(limit)

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def complete(self, commitment_id: str) -> None:
        """Marca como completado."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE commitments
            SET status = 'completed', completed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, commitment_id),
        )
        log.info("commitment_completed", id=commitment_id)

    def skip(self, commitment_id: str, reason: str | None = None) -> None:
        """Marca como skipado."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE commitments
            SET status = 'skipped', skipped_at = ?, skip_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, reason, now, commitment_id),
        )
        log.info("commitment_skipped", id=commitment_id, reason=reason)

    def get_overdue(self) -> list[dict[str, Any]]:
        """Retorna commitments vencidos."""
        now = datetime.now(timezone.utc).isoformat()
        rows = self.store.query(
            """
            SELECT * FROM commitments
            WHERE status = 'active' AND due_date < ?
            ORDER BY due_date ASC
            """,
            (now,),
        )
        return [dict(r) for r in rows]
