"""Repositório de learning plans."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class LearningRepo:
    """Gerencia learning plans."""

    def __init__(self, store) -> None:
        self.store = store

    def create_plan(
        self,
        title: str,
        description: str | None = None,
        objective: str | None = None,
        total_minutes_planned: int | None = None,
    ) -> str:
        """Cria um learning plan."""
        plan_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        self.store.execute(
            """
            INSERT INTO learning_plans (id, title, description, objective, total_minutes_planned, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (plan_id, title, description, objective, total_minutes_planned, now, now),
        )
        log.info("learning_plan_created", id=plan_id, title=title)
        return plan_id

    def add_milestone(
        self,
        plan_id: str,
        title: str,
        description: str | None = None,
        target_minutes: int | None = None,
        due_date: str | None = None,
    ) -> str:
        """Adiciona um milestone ao plan."""
        milestone_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        self.store.execute(
            """
            INSERT INTO learning_milestones (id, plan_id, title, description, target_minutes, due_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (milestone_id, plan_id, title, description, target_minutes, due_date, now),
        )
        log.info("learning_milestone_added", id=milestone_id, plan_id=plan_id, title=title)
        return milestone_id

    def list_plans(self, status: str | None = None) -> list[dict[str, Any]]:
        """Lista learning plans."""
        sql = "SELECT * FROM learning_plans"
        params = []

        if status:
            sql += " WHERE current_stage = ?"
            params.append(status)

        sql += " ORDER BY created_at DESC"

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        """Busca um plan por ID."""
        row = self.store.query_one(
            "SELECT * FROM learning_plans WHERE id = ?",
            (plan_id,),
        )
        return dict(row) if row else None

    def get_milestones(self, plan_id: str) -> list[dict[str, Any]]:
        """Retorna milestones de um plan."""
        rows = self.store.query(
            "SELECT * FROM learning_milestones WHERE plan_id = ? ORDER BY created_at ASC",
            (plan_id,),
        )
        return [dict(r) for r in rows]

    def start_plan(self, plan_id: str) -> None:
        """Inicia um plan."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE learning_plans
            SET current_stage = 'in_progress', started_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, plan_id),
        )
        log.info("learning_plan_started", id=plan_id)

    def complete_milestone(self, milestone_id: str, minutes: int) -> None:
        """Marca um milestone como completado."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE learning_milestones
            SET status = 'completed', completed_at = ?, completed_minutes = ?
            WHERE id = ?
            """,
            (now, minutes, milestone_id),
        )
        log.info("learning_milestone_completed", id=milestone_id, minutes=minutes)

    def add_minutes(self, plan_id: str, minutes: int) -> None:
        """Adiciona minutos a um plan."""
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            """
            UPDATE learning_plans
            SET minutes_completed = minutes_completed + ?, updated_at = ?
            WHERE id = ?
            """,
            (minutes, now, plan_id),
        )
        log.info("learning_minutes_added", id=plan_id, minutes=minutes)
