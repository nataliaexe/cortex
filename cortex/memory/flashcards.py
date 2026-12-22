"""Flashcards com repeticao espacada (SM-2)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from cortex.memory.contacts import _fold

# notas de revisao: 1 errei, 2 dificil, 3 bom, 4 facil
GRADES = {1: "errei", 2: "dificil", 3: "bom", 4: "facil"}
MIN_EASE = 1.3


def schedule(ease: float, interval: int, repetitions: int, grade: int) -> tuple[float, int, int, bool]:
    """SM-2 adaptado a 4 botoes. Retorna (ease, intervalo_dias, repeticoes, errou?)."""
    if grade not in GRADES:
        raise ValueError("nota deve ser 1 (errei), 2 (dificil), 3 (bom) ou 4 (facil)")
    if grade == 1:
        # errou: volta amanha e fica mais "dificil"
        return max(MIN_EASE, ease - 0.2), 1, 0, True
    q = {2: 3, 3: 4, 4: 5}[grade]  # escala 0-5 do SM-2
    ease = max(MIN_EASE, ease + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    if repetitions == 0:
        interval = 1
    elif repetitions == 1:
        interval = 3 if grade >= 3 else 2
    else:
        interval = round(interval * ease * (1.3 if grade == 4 else 1.0) * (0.8 if grade == 2 else 1.0))
    return ease, max(1, interval), repetitions + 1, False


class FlashcardsRepo:
    def __init__(self, store) -> None:
        self.store = store

    def add(self, deck: str, front: str, back: str, topic: str | None = None, today: date | None = None) -> dict[str, Any]:
        card_id = str(uuid.uuid4())
        self.store.execute(
            "INSERT INTO flashcards (id, deck, front, back, topic, due_date, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (card_id, deck.strip(), front.strip(), back.strip(), topic,
             (today or date.today()).isoformat(), datetime.now(timezone.utc).isoformat()),
        )
        return self.get(card_id)

    def get(self, card_id: str) -> dict[str, Any] | None:
        row = self.store.query_one("SELECT * FROM flashcards WHERE id = ?", (card_id,))
        return dict(row) if row else None

    def due(self, today: date, deck: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.store.query(
            # erros recentes (ease baixo) primeiro
            "SELECT * FROM flashcards WHERE due_date <= ? ORDER BY due_date, ease, created_at", (today.isoformat(),)
        )]
        if deck:
            q = _fold(deck)
            rows = [r for r in rows if q in _fold(r["deck"])]
        return rows[:limit]

    def review(self, card_id: str, grade: int, today: date | None = None) -> dict[str, Any]:
        card = self.get(card_id)
        if card is None:
            raise LookupError(f"cartao {card_id} nao encontrado")
        ease, interval, reps, lapsed = schedule(card["ease"], card["interval_days"], card["repetitions"], grade)
        today = today or date.today()
        self.store.execute(
            "UPDATE flashcards SET ease = ?, interval_days = ?, repetitions = ?, lapses = lapses + ?, "
            "due_date = ?, last_reviewed_at = ? WHERE id = ?",
            (ease, interval, reps, 1 if lapsed else 0, (today + timedelta(days=interval)).isoformat(),
             datetime.now(timezone.utc).isoformat(), card_id),
        )
        return self.get(card_id)

    def decks(self, today: date) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT deck, COUNT(*) AS total, SUM(due_date <= ?) AS due, SUM(lapses) AS lapses, "
            "SUM(repetitions = 0 AND last_reviewed_at IS NULL) AS new FROM flashcards GROUP BY deck ORDER BY deck",
            (today.isoformat(),),
        )
        return [dict(r) for r in rows]

    def weak_cards(self, deck: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """Cartoes que voce mais erra (para gerar questoes parecidas)."""
        rows = [dict(r) for r in self.store.query(
            "SELECT * FROM flashcards WHERE lapses > 0 ORDER BY lapses DESC, ease LIMIT 200"
        )]
        if deck:
            q = _fold(deck)
            rows = [r for r in rows if q in _fold(r["deck"])]
        return rows[:limit]
