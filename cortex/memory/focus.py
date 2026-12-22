"""Repositório das 3 tarefas de foco do dia (Guardião do foco)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)

MAX_TASKS = 3


def parse_tasks(text: str) -> list[str]:
    """Extrai ate 3 tarefas de uma resposta livre ("1. x\\n2. y", "x; y; z", "x, y, z")."""
    parts = [p for p in re.split(r"[\n;]+", text) if p.strip()]
    if len(parts) == 1 and "," in parts[0]:
        parts = parts[0].split(",")
    tasks = []
    for part in parts:
        cleaned = re.sub(r"^\s*(?:[-*•]|\d+\s*[.)\-:])\s*", "", part).strip()
        if cleaned:
            tasks.append(cleaned)
    return tasks[:MAX_TASKS]


class FocusRepo:
    def __init__(self, store) -> None:
        self.store = store

    def set_day(self, day: str, titles: list[str]) -> list[dict[str, Any]]:
        """Substitui as tarefas de foco de um dia (YYYY-MM-DD)."""
        titles = [t.strip() for t in titles if t and t.strip()][:MAX_TASKS]
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute("DELETE FROM focus_tasks WHERE day = ?", (day,))
        for position, title in enumerate(titles, start=1):
            self.store.execute(
                "INSERT INTO focus_tasks (id, day, position, title, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), day, position, title, now),
            )
        log.info("focus_day_set", day=day, count=len(titles))
        return self.list_day(day)

    def list_day(self, day: str) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT * FROM focus_tasks WHERE day = ? ORDER BY position", (day,)
        )
        return [dict(r) for r in rows]

    def mark_done(self, day: str, position: int, done: bool = True) -> bool:
        cur = self.store.execute(
            "UPDATE focus_tasks SET done_at = ? WHERE day = ? AND position = ?",
            (datetime.now(timezone.utc).isoformat() if done else None, day, position),
        )
        return cur.rowcount > 0


def format_tasks(tasks: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"{t['position']}. {'✅' if t['done_at'] else '⬜'} {t['title']}" for t in tasks
    )
