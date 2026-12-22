"""CRM pessoal: contatos, historico de interacoes e follow-ups."""

from __future__ import annotations

import unicodedata
import uuid
from datetime import date, datetime, timezone
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)

# sent: voce mandou e espera resposta | received: a pessoa respondeu
# meeting: conversaram (encerra a espera) | note: so anotacao
DIRECTIONS = ("sent", "received", "meeting", "note")

_EDITABLE = ("organization", "context", "notes", "email", "follow_up_days", "next_step", "next_step_due")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fold(text: str) -> str:
    """Minusculas sem acento, para achar 'Leila' com 'leíla'."""
    return "".join(
        c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn"
    ).strip()


class AmbiguousContact(LookupError):
    def __init__(self, query: str, matches: list[dict[str, Any]]) -> None:
        names = ", ".join(
            m["name"] + (f" ({m['organization']})" if m["organization"] else "") for m in matches
        )
        super().__init__(f"'{query}' corresponde a varios contatos: {names}. Seja mais especifica.")
        self.matches = matches


class ContactsRepo:
    def __init__(self, store) -> None:
        self.store = store

    def add(self, name: str, **fields: Any) -> dict[str, Any]:
        contact_id = str(uuid.uuid4())
        now = _now()
        values = {k: fields.get(k) for k in _EDITABLE if fields.get(k) is not None}
        values.setdefault("follow_up_days", 7)
        cols = ", ".join(["id", "name", "created_at", "updated_at", *values])
        marks = ", ".join("?" * (4 + len(values)))
        self.store.execute(
            f"INSERT INTO contacts ({cols}) VALUES ({marks})",
            (contact_id, name.strip(), now, now, *values.values()),
        )
        log.info("contact_added", id=contact_id)
        return self.get(contact_id)

    def get(self, contact_id: str) -> dict[str, Any] | None:
        row = self.store.query_one("SELECT * FROM contacts WHERE id = ?", (contact_id,))
        return dict(row) if row else None

    def find(self, query: str) -> dict[str, Any] | None:
        """Acha um contato pelo nome (exato > comeca com > contem). Levanta AmbiguousContact."""
        q = _fold(query)
        rows = [dict(r) for r in self.store.query("SELECT * FROM contacts")]
        for match in (
            lambda n: n == q,
            lambda n: n.startswith(q) or any(part.startswith(q) for part in n.split()),
            lambda n: q in n,
        ):
            found = [r for r in rows if match(_fold(r["name"]))]
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                raise AmbiguousContact(query, found)
        return None

    def update(self, contact_id: str, **fields: Any) -> dict[str, Any] | None:
        values = {k: v for k, v in fields.items() if k in _EDITABLE}
        if values:
            sets = ", ".join(f"{k} = ?" for k in values)
            self.store.execute(
                f"UPDATE contacts SET {sets}, updated_at = ? WHERE id = ?",
                (*values.values(), _now(), contact_id),
            )
        return self.get(contact_id)

    def log_interaction(
        self,
        contact_id: str,
        summary: str,
        direction: str = "note",
        channel: str | None = None,
        occurred_at: str | None = None,
    ) -> dict[str, Any] | None:
        if direction not in DIRECTIONS:
            raise ValueError(f"direction deve ser um de {DIRECTIONS}")
        when = occurred_at or _now()
        self.store.execute(
            "INSERT INTO contact_interactions (id, contact_id, occurred_at, direction, channel, summary) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), contact_id, when, direction, channel, summary),
        )
        if direction == "sent":
            # mantem a data da PRIMEIRA mensagem sem resposta
            self.store.execute(
                "UPDATE contacts SET awaiting_reply_since = COALESCE(awaiting_reply_since, ?), "
                "last_contact_at = ?, updated_at = ? WHERE id = ?",
                (when, when, _now(), contact_id),
            )
        elif direction in ("received", "meeting"):
            self.store.execute(
                "UPDATE contacts SET awaiting_reply_since = NULL, last_contact_at = ?, updated_at = ? WHERE id = ?",
                (when, _now(), contact_id),
            )
        return self.get(contact_id)

    def interactions(self, contact_id: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT * FROM contact_interactions WHERE contact_id = ? ORDER BY occurred_at DESC LIMIT ?",
            (contact_id, limit),
        )
        return [dict(r) for r in rows]

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT * FROM contacts ORDER BY COALESCE(last_contact_at, created_at) DESC LIMIT ?", (limit,)
        )
        return [dict(r) for r in rows]

    def due_followups(self, today: date) -> list[dict[str, Any]]:
        """Contatos com proximo passo vencido ou esperando resposta ha mais de follow_up_days."""
        due = []
        for c in self.list(limit=1000):
            reasons = []
            if c["next_step_due"] and c["next_step_due"][:10] <= today.isoformat():
                reasons.append(f"proximo passo para {c['next_step_due'][:10]}: {c['next_step'] or '(sem descricao)'}")
            if c["awaiting_reply_since"]:
                waited = (today - datetime.fromisoformat(c["awaiting_reply_since"]).date()).days
                if waited >= c["follow_up_days"]:
                    reasons.append(f"sem resposta ha {waited} dias")
            if reasons:
                due.append({**c, "reasons": reasons})
        return due


def format_contact(c: dict[str, Any], interactions: list[dict[str, Any]] | None = None) -> str:
    lines = [c["name"] + (f" - {c['organization']}" if c["organization"] else "")]
    for label, key in (("onde conheceu", "context"), ("email", "email"), ("notas", "notes")):
        if c.get(key):
            lines.append(f"{label}: {c[key]}")
    if c.get("next_step"):
        lines.append(f"proximo passo: {c['next_step']}" + (f" (ate {c['next_step_due'][:10]})" if c.get("next_step_due") else ""))
    if c.get("awaiting_reply_since"):
        lines.append(f"esperando resposta desde {c['awaiting_reply_since'][:10]}")
    for i in interactions or []:
        lines.append(f"  - {i['occurred_at'][:10]} [{i['direction']}{'/' + i['channel'] if i['channel'] else ''}] {i['summary']}")
    return "\n".join(lines)
