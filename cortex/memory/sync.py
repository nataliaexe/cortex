"""Repositório de sync log."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class SyncLogRepo:
    """Gerencia log de sincronização."""

    def __init__(self, store) -> None:
        self.store = store

    def log_operation(
        self,
        op_type: str,
        table_name: str,
        payload: dict[str, Any],
        source: str = "pc",
    ) -> str:
        """Registra uma operação de sync."""
        log_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        payload_json = json.dumps(payload)

        self.store.execute(
            """
            INSERT INTO sync_log (id, op_type, table_name, payload, applied_at, source)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (log_id, op_type, table_name, payload_json, now, source),
        )
        log.info("sync_operation_logged", id=log_id, op_type=op_type, table=table_name, source=source)
        return log_id

    def get_changes_since(self, timestamp: str, table_name: str | None = None) -> list[dict[str, Any]]:
        """Retorna mudanças desde um timestamp."""
        sql = "SELECT * FROM sync_log WHERE applied_at > ?"
        params = [timestamp]

        if table_name:
            sql += " AND table_name = ?"
            params.append(table_name)

        sql += " ORDER BY applied_at ASC"

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def get_latest_timestamp(self, table_name: str | None = None) -> str | None:
        """Retorna o timestamp da última operação."""
        sql = "SELECT applied_at FROM sync_log"
        params = []

        if table_name:
            sql += " WHERE table_name = ?"
            params.append(table_name)

        sql += " ORDER BY applied_at DESC LIMIT 1"

        row = self.store.query_one(sql, tuple(params))
        return row["applied_at"] if row else None
