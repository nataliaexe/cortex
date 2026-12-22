"""Repositório de alarmes persistentes."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class PersistentAlarmsRepo:
    """Gerencia alarmes que insistem até confirmar."""

    def __init__(self, store) -> None:
        self.store = store

    def add(
        self,
        time: str,
        label: str | None = None,
        max_attempts: int = 15,
        interval_seconds: int = 60,
    ) -> str:
        """Adiciona um alarme persistente."""
        alarm_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        self.store.execute(
            """
            INSERT INTO persistent_alarms (id, time, label, max_attempts, interval_seconds, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (alarm_id, time, label, max_attempts, interval_seconds, now),
        )
        log.info("persistent_alarm_added", id=alarm_id, time=time, label=label)
        return alarm_id

    def get_pending(self) -> list[dict[str, Any]]:
        """Retorna alarmes pendentes (hora passou e não completou)."""
        now = datetime.now(timezone.utc).isoformat()
        rows = self.store.query(
            """
            SELECT * FROM persistent_alarms
            WHERE time <= ? AND completed_at IS NULL AND skipped_at IS NULL
            ORDER BY time ASC
            """,
            (now,),
        )
        return [dict(r) for r in rows]

    def increment_attempts(self, alarm_id: str) -> int:
        """Incrementa tentativas e retorna novo valor."""
        self.store.execute(
            """
            UPDATE persistent_alarms
            SET attempts = attempts + 1
            WHERE id = ?
            """,
            (alarm_id,),
        )
        row = self.store.query_one(
            "SELECT attempts FROM persistent_alarms WHERE id = ?",
            (alarm_id,),
        )
        return row["attempts"] if row else 0

    def complete(self, alarm_id: str) -> None:
        """Marca alarme como completado (usuário confirmou)."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE persistent_alarms
            SET completed_at = ?
            WHERE id = ?
            """,
            (now, alarm_id),
        )
        log.info("persistent_alarm_completed", id=alarm_id)

    def skip(self, alarm_id: str) -> None:
        """Marca alarme como skipado (atingiu limite de tentativas)."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE persistent_alarms
            SET skipped_at = ?
            WHERE id = ?
            """,
            (now, alarm_id),
        )
        log.info("persistent_alarm_skipped", id=alarm_id)

    def get(self, alarm_id: str) -> dict[str, Any] | None:
        """Busca alarme por ID."""
        row = self.store.query_one(
            "SELECT * FROM persistent_alarms WHERE id = ?",
            (alarm_id,),
        )
        return dict(row) if row else None

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        """Lista alarmes."""
        rows = self.store.query(
            "SELECT * FROM persistent_alarms ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]
