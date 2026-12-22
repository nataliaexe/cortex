"""Repositório de ideias."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class IdeasRepo:
    """Gerencia ideias."""

    def __init__(self, store) -> None:
        self.store = store

    def add(
        self,
        title: str,
        description: str | None = None,
        stage: str = "seed",
        links: list[str] | None = None,
        codex_project_id: str | None = None,
        metadata: dict | None = None,
    ) -> str:
        """Adiciona uma ideia."""
        idea_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        links_json = json.dumps(links) if links else None
        metadata_json = json.dumps(metadata) if metadata else None

        self.store.execute(
            """
            INSERT INTO ideas (id, title, description, stage, links, codex_project_id, created_at, updated_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (idea_id, title, description, stage, links_json, codex_project_id, now, now, metadata_json),
        )
        log.info("idea_added", id=idea_id, title=title, stage=stage)
        return idea_id

    def list(
        self,
        stage: str | None = None,
        codex_project_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Lista ideias."""
        sql = "SELECT * FROM ideas"
        params = []
        conditions = []

        if stage:
            conditions.append("stage = ?")
            params.append(stage)
        if codex_project_id:
            conditions.append("codex_project_id = ?")
            params.append(codex_project_id)

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def get(self, idea_id: str) -> dict[str, Any] | None:
        """Busca uma ideia por ID."""
        row = self.store.query_one(
            "SELECT * FROM ideas WHERE id = ?",
            (idea_id,),
        )
        return dict(row) if row else None

    def update_stage(self, idea_id: str, stage: str) -> None:
        """Atualiza o estágio de uma ideia."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE ideas
            SET stage = ?, updated_at = ?
            WHERE id = ?
            """,
            (stage, now, idea_id),
        )
        log.info("idea_stage_updated", id=idea_id, stage=stage)

    def link_to_codex(self, idea_id: str, codex_project_id: str) -> None:
        """Linka uma ideia a um projeto Codex."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE ideas
            SET codex_project_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (codex_project_id, now, idea_id),
        )
        log.info("idea_linked_to_codex", id=idea_id, codex_project_id=codex_project_id)

    def search_by_text(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Busca ideias por texto (titulo/descrição)."""
        pattern = f"%{query}%"
        rows = self.store.query(
            """
            SELECT * FROM ideas
            WHERE title LIKE ? OR description LIKE ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (pattern, pattern, limit),
        )
        return [dict(r) for r in rows]
