"""Banco de candidaturas: respostas reaproveitaveis e rascunhos por programa."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.memory.contacts import _fold


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApplicationsRepo:
    def __init__(self, store) -> None:
        self.store = store

    def save_snippet(
        self, title: str, content: str, category: str | None = None, language: str = "pt"
    ) -> tuple[dict[str, Any], bool]:
        """Cria ou substitui (mesmo titulo) uma resposta pronta. Retorna (resposta, criada?)."""
        existing = self.get_snippet(title)
        now = _now()
        if existing:
            self.store.execute(
                "UPDATE answer_snippets SET content = ?, category = COALESCE(?, category), "
                "language = ?, updated_at = ? WHERE id = ?",
                (content, category, language, now, existing["id"]),
            )
            return self.get_snippet(title), False
        self.store.execute(
            "INSERT INTO answer_snippets (id, title, category, language, content, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), title.strip(), category, language, content, now, now),
        )
        return self.get_snippet(title), True

    def get_snippet(self, title: str) -> dict[str, Any] | None:
        q = _fold(title)
        for row in self.list_snippets():
            if _fold(row["title"]) == q:
                return row
        return None

    def list_snippets(self, category: str | None = None) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM answer_snippets", ()
        if category:
            sql, params = sql + " WHERE category = ?", (category,)
        return [dict(r) for r in self.store.query(sql + " ORDER BY category, title", params)]

    def delete_snippet(self, title: str) -> bool:
        snippet = self.get_snippet(title)
        if snippet:
            self.store.execute("DELETE FROM answer_snippets WHERE id = ?", (snippet["id"],))
        return snippet is not None

    def save_draft(self, program: str, question: str, answer: str, opportunity_id: str | None = None) -> str:
        draft_id = str(uuid.uuid4())
        self.store.execute(
            "INSERT INTO application_drafts (id, program, opportunity_id, question, answer, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (draft_id, program.strip(), opportunity_id, question, answer, _now()),
        )
        return draft_id

    def list_drafts(self, program: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.store.query(
            "SELECT * FROM application_drafts ORDER BY created_at DESC LIMIT ?", (limit * 5,)
        )]
        if program:
            q = _fold(program)
            rows = [r for r in rows if q in _fold(r["program"])]
        return rows[:limit]
