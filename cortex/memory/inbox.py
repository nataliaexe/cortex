"""Repositório de inbox items."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class InboxRepo:
    """Gerencia itens do inbox."""

    def __init__(self, store) -> None:
        self.store = store

    def add(
        self,
        content: str,
        kind: str = "text",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Adiciona um item ao inbox."""
        item_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        metadata_json = json.dumps(metadata) if metadata else None

        self.store.execute(
            """
            INSERT INTO inbox_items (id, content, kind, status, created_at, metadata)
            VALUES (?, ?, ?, 'pending', ?, ?)
            """,
            (item_id, content, kind, now, metadata_json),
        )
        log.info("inbox_item_added", id=item_id, kind=kind)
        return item_id

    def list(
        self,
        status: str | None = None,
        kind: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Lista itens do inbox."""
        sql = "SELECT * FROM inbox_items"
        params = []
        conditions = []

        if status:
            conditions.append("status = ?")
            params.append(status)
        if kind:
            conditions.append("kind = ?")
            params.append(kind)

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def get(self, item_id: str) -> dict[str, Any] | None:
        """Busca um item por ID."""
        row = self.store.query_one(
            "SELECT * FROM inbox_items WHERE id = ?",
            (item_id,),
        )
        return dict(row) if row else None

    def classify(
        self,
        item_id: str,
        classification: str,
        project_id: str | None = None,
        related_ideas: list[str] | None = None,
    ) -> None:
        """Classifica um item."""
        now = datetime.now(timezone.utc).isoformat()
        related_json = json.dumps(related_ideas) if related_ideas else None

        self.store.execute(
            """
            UPDATE inbox_items
            SET classification = ?, project_id = ?, related_ideas = ?, processed_at = ?, status = 'processed'
            WHERE id = ?
            """,
            (classification, project_id, related_json, now, item_id),
        )
        log.info("inbox_item_classified", id=item_id, classification=classification)

    def archive(self, item_id: str) -> None:
        """Arquiva um item."""
        self.store.execute(
            "UPDATE inbox_items SET status = 'archived' WHERE id = ?",
            (item_id,),
        )

    def delete(self, item_id: str) -> None:
        """Deleta um item."""
        self.store.execute("DELETE FROM inbox_items WHERE id = ?", (item_id,))
