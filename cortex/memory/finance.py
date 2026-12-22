"""Repositório de finance (transações)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class FinanceRepo:
    """Gerencia transações financeiras."""

    def __init__(self, store) -> None:
        self.store = store

    def add(
        self,
        amount: float,
        kind: str,
        description: str | None = None,
        category: str | None = None,
        occurred_at: str | None = None,
        metadata: dict | None = None,
    ) -> str:
        """Adiciona uma transação."""
        import json

        transaction_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        if occurred_at is None:
            occurred_at = now

        metadata_json = json.dumps(metadata) if metadata else None

        self.store.execute(
            """
            INSERT INTO transactions (id, amount, kind, description, category, occurred_at, created_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (transaction_id, amount, kind, description, category, occurred_at, now, metadata_json),
        )
        log.info("transaction_added", id=transaction_id, amount=amount, kind=kind)
        return transaction_id

    def list(
        self,
        kind: str | None = None,
        category: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Lista transações."""
        sql = "SELECT * FROM transactions"
        params = []
        conditions = []

        if kind:
            conditions.append("kind = ?")
            params.append(kind)
        if category:
            conditions.append("category = ?")
            params.append(category)
        if from_date:
            conditions.append("occurred_at >= ?")
            params.append(from_date)
        if to_date:
            conditions.append("occurred_at <= ?")
            params.append(to_date)

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY occurred_at DESC LIMIT ?"
        params.append(limit)

        rows = self.store.query(sql, tuple(params))
        return [dict(r) for r in rows]

    def get_summary(self, month: str | None = None) -> dict[str, Any]:
        """Retorna resumo financeiro."""
        sql = """
        SELECT
            kind,
            category,
            SUM(amount) as total,
            COUNT(*) as count
        FROM transactions
        """
        params = []

        if month:
            sql += " WHERE strftime('%Y-%m', occurred_at) = ?"
            params.append(month)

        sql += " GROUP BY kind, category"

        rows = self.store.query(sql, tuple(params))
        summary = {"by_kind": {}, "by_category": {}, "total_income": 0.0, "total_expense": 0.0}

        for r in rows:
            kind = r["kind"]
            category = r["category"] or "uncategorized"
            total = r["total"]

            if kind not in summary["by_kind"]:
                summary["by_kind"][kind] = 0.0
            summary["by_kind"][kind] += total

            if category not in summary["by_category"]:
                summary["by_category"][category] = 0.0
            summary["by_category"][category] += total

            if kind == "income":
                summary["total_income"] += total
            elif kind == "expense":
                summary["total_expense"] += total

        return summary
