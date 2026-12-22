"""Radar de oportunidades: sites vigiados e oportunidades com prazo."""

from __future__ import annotations

import difflib
import hashlib
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any

from cortex.memory.contacts import _fold
from cortex.utils.logging import get_logger

log = get_logger(__name__)

STATUSES = ("open", "applied", "dismissed", "closed")
REMINDER_DAYS = (14, 7, 2)
MAX_STORED_TEXT = 60_000
# linhas curtas demais costumam ser ruido (contadores, datas, botoes)
MIN_CHANGE_LINE = 25


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_page(text: str) -> list[str]:
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return [line for line in lines if line]


class RadarRepo:
    def __init__(self, store) -> None:
        self.store = store

    # ---------- sites vigiados ----------

    def add_watch(self, name: str, url: str) -> dict[str, Any]:
        existing = self.store.query_one("SELECT * FROM radar_watches WHERE url = ?", (url,))
        if existing:
            return dict(existing)
        watch_id = str(uuid.uuid4())
        self.store.execute(
            "INSERT INTO radar_watches (id, name, url, created_at) VALUES (?, ?, ?, ?)",
            (watch_id, name.strip(), url.strip(), _now()),
        )
        return self.get_watch(watch_id)

    def get_watch(self, watch_id: str) -> dict[str, Any] | None:
        row = self.store.query_one("SELECT * FROM radar_watches WHERE id = ?", (watch_id,))
        return dict(row) if row else None

    def list_watches(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.store.query("SELECT * FROM radar_watches ORDER BY name")]

    def remove_watch(self, name_or_url: str) -> int:
        q = _fold(name_or_url)
        removed = 0
        for w in self.list_watches():
            if _fold(w["name"]) == q or w["url"] == name_or_url:
                self.store.execute("DELETE FROM radar_watches WHERE id = ?", (w["id"],))
                removed += 1
        return removed

    def record_check(self, watch_id: str, text: str | None, error: str | None = None) -> list[str]:
        """Grava o resultado de uma checagem. Retorna as linhas novas relevantes (vazio = sem mudanca).

        A primeira checagem so registra a linha de base.
        """
        now = _now()
        if text is None:
            self.store.execute(
                "UPDATE radar_watches SET last_checked_at = ?, last_error = ? WHERE id = ?",
                (now, error or "falha ao baixar", watch_id),
            )
            return []
        watch = self.get_watch(watch_id)
        lines = normalize_page(text)
        digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
        added: list[str] = []
        if watch["last_hash"] and digest != watch["last_hash"]:
            old = normalize_page(watch["last_text"] or "")
            added = [
                line[1:].strip()
                for line in difflib.unified_diff(old, lines, lineterm="", n=0)
                if line.startswith("+") and not line.startswith("+++") and len(line) > MIN_CHANGE_LINE
            ]
        self.store.execute(
            "UPDATE radar_watches SET last_hash = ?, last_text = ?, last_checked_at = ?, last_error = NULL"
            + (", last_changed_at = ?" if added else "")
            + " WHERE id = ?",
            (digest, "\n".join(lines)[:MAX_STORED_TEXT], now, *([now] if added else []), watch_id),
        )
        return added

    # ---------- oportunidades ----------

    def add_opportunity(self, title: str, **fields: Any) -> tuple[dict[str, Any], bool]:
        """Cria ou atualiza (mesmo titulo) uma oportunidade. Retorna (oportunidade, criada?)."""
        allowed = ("organization", "url", "deadline", "offer", "requirements", "notes", "source")
        values = {k: v for k, v in fields.items() if k in allowed and v}
        existing = self.find_opportunity(title, exact=True)
        if existing:
            self.update_opportunity(existing["id"], **values)
            return self.get_opportunity(existing["id"]), False
        opp_id = str(uuid.uuid4())
        now = _now()
        cols = ", ".join(["id", "title", "created_at", "updated_at", *values])
        self.store.execute(
            f"INSERT INTO opportunities ({cols}) VALUES ({', '.join('?' * (4 + len(values)))})",
            (opp_id, title.strip(), now, now, *values.values()),
        )
        log.info("opportunity_added", id=opp_id)
        return self.get_opportunity(opp_id), True

    def get_opportunity(self, opp_id: str) -> dict[str, Any] | None:
        row = self.store.query_one("SELECT * FROM opportunities WHERE id = ?", (opp_id,))
        return dict(row) if row else None

    def find_opportunity(self, title: str, exact: bool = False) -> dict[str, Any] | None:
        q = _fold(title)
        rows = [dict(r) for r in self.store.query("SELECT * FROM opportunities")]
        found = [r for r in rows if _fold(r["title"]) == q]
        if not found and not exact:
            found = [r for r in rows if q in _fold(r["title"]) or q in _fold(r["organization"] or "")]
        return found[0] if len(found) == 1 else None

    def update_opportunity(self, opp_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = ("organization", "url", "deadline", "offer", "requirements", "notes", "status")
        values = {k: v for k, v in fields.items() if k in allowed}
        if values.get("status") and values["status"] not in STATUSES:
            raise ValueError(f"status deve ser um de {STATUSES}")
        if values:
            sets = ", ".join(f"{k} = ?" for k in values)
            self.store.execute(
                f"UPDATE opportunities SET {sets}, updated_at = ? WHERE id = ?",
                (*values.values(), _now(), opp_id),
            )
        return self.get_opportunity(opp_id)

    def list_opportunities(self, status: str | None = "open") -> list[dict[str, Any]]:
        sql = "SELECT * FROM opportunities"
        params: tuple = ()
        if status:
            sql += " WHERE status = ?"
            params = (status,)
        # sem prazo vai para o fim
        sql += " ORDER BY deadline IS NULL, deadline, created_at"
        return [dict(r) for r in self.store.query(sql, params)]

    def deadline_reminders(self, today: date) -> list[tuple[dict[str, Any], int, list[int]]]:
        """Oportunidades abertas cujo prazo cruzou algum limite (14/7/2 dias).

        Retorna (oportunidade, dias_restantes, limites_cruzados) para o scheduler
        registrar cada limite uma unica vez.
        """
        result = []
        for opp in self.list_opportunities("open"):
            if not opp["deadline"]:
                continue
            days_left = (date.fromisoformat(opp["deadline"][:10]) - today).days
            if days_left < 0:
                continue
            crossed = [d for d in REMINDER_DAYS if days_left <= d]
            if crossed:
                result.append((opp, days_left, crossed))
        return result


def format_opportunity(opp: dict[str, Any], today: date | None = None) -> str:
    head = opp["title"] + (f" ({opp['organization']})" if opp.get("organization") else "")
    if opp.get("deadline"):
        head += f" - prazo {opp['deadline'][:10]}"
        if today:
            days = (date.fromisoformat(opp["deadline"][:10]) - today).days
            head += {0: " (HOJE)", 1: " (amanha)"}.get(days, f" ({days} dias)") if days >= 0 else " (encerrado)"
    if opp.get("status") and opp["status"] != "open":
        head += f" [{opp['status']}]"
    lines = [head]
    for label, key in (("oferece", "offer"), ("requisitos", "requirements"), ("link", "url"), ("notas", "notes")):
        if opp.get(key):
            lines.append(f"  {label}: {opp[key]}")
    return "\n".join(lines)
