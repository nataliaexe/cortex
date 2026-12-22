"""Diario de pesquisa: experimentos do prototipo."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from cortex.memory.contacts import _fold


class LabRepo:
    def __init__(self, store) -> None:
        self.store = store

    def add(self, project: str, tested: str, result: str | None = None, next_step: str | None = None) -> dict[str, Any]:
        entry_id = str(uuid.uuid4())
        self.store.execute(
            "INSERT INTO lab_entries (id, project, tested, result, next_step, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (entry_id, project.strip(), tested, result, next_step, datetime.now(timezone.utc).isoformat()),
        )
        return dict(self.store.query_one("SELECT * FROM lab_entries WHERE id = ?", (entry_id,)))

    def list(self, project: str | None = None, days: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM lab_entries", []
        if days:
            sql += " WHERE created_at >= ?"
            params.append((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
        rows = [dict(r) for r in self.store.query(sql + " ORDER BY created_at DESC", params)]
        if project:
            q = _fold(project)
            rows = [r for r in rows if q in _fold(r["project"])]
        return rows[:limit]

    def projects(self) -> list[str]:
        return [r["project"] for r in self.store.query("SELECT DISTINCT project FROM lab_entries ORDER BY project")]


def format_entry(e: dict[str, Any]) -> str:
    lines = [f"{e['created_at'][:10]} [{e['project']}] testei: {e['tested']}"]
    if e.get("result"):
        lines.append(f"  resultado: {e['result']}")
    if e.get("next_step"):
        lines.append(f"  proximo: {e['next_step']}")
    return "\n".join(lines)
