"""Rotas de calendario."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server.deps import get_state

router = APIRouter(prefix="/calendar", tags=["calendar"])


# ---------- schemas ----------

class CalendarEventIn(BaseModel):
    title: str = Field(..., min_length=1)
    start: str = Field(..., description="'2026-09-15 14:00' ou 'amanha 14:00'")
    end: str | None = None
    duration_minutes: int | None = Field(None, description="alternativa a end")
    description: str | None = None
    location: str | None = None
    recurrence: str = Field("none", description="none | daily | weekdays | weekly | custom")
    recurrence_days: list[int] | None = Field(None, description="0=domingo..6=sabado, para custom")
    recurrence_until: str | None = Field(None, description="'2026-12-31' ou None para infinito")


class CalendarEventOut(BaseModel):
    id: str
    title: str
    description: str | None = None
    location: str | None = None
    start_at: str
    end_at: str
    all_day: bool = False
    source: str = "local"
    recurrence: str = "none"
    recurrence_days: list[int] | None = None
    recurrence_until: str | None = None
    parent_id: str | None = None


class OverlapWarning(BaseModel):
    with_id: str
    with_title: str
    with_start: str
    with_end: str


class CreateEventResponse(BaseModel):
    event: CalendarEventOut
    overlaps: list[OverlapWarning] = []


# ---------- helpers ----------

def _parse_range(rng: str) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if rng == "hoje":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
    elif rng in ("amanha", "amanhã"):
        start = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
    elif rng == "semana":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=7)
    elif rng == "mes":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=30)
    else:
        try:
            d = datetime.strptime(rng, "%Y-%m-%d")
            start = d.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=1)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"range invalido: {rng}")
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _expand_occurrences(
    row: dict[str, Any],
    range_start: datetime,
    range_end: datetime,
) -> list[dict[str, Any]]:
    """Expande um evento mestre com recorrencia em suas ocorrencias no range."""
    recurrence = row.get("recurrence") or "none"
    base_start = datetime.fromisoformat(row["start_at"])
    base_end = datetime.fromisoformat(row["end_at"])
    duration = base_end - base_start

    # sem recorrencia: retorna o evento se estiver no range
    if recurrence == "none":
        if range_start <= base_start < range_end:
            return [dict(row, occurrence_start=base_start.isoformat(), occurrence_end=base_end.isoformat())]
        return []

    # limite de expansao
    until = None
    if row.get("recurrence_until"):
        try:
            until = datetime.fromisoformat(row["recurrence_until"])
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
        except Exception:
            until = None

    # dias da semana para custom
    custom_days: list[int] = []
    if row.get("recurrence_days"):
        try:
            custom_days = [int(x) for x in row["recurrence_days"].split(",") if x.strip()]
        except Exception:
            custom_days = []

    # gera ocorrencias dia por dia no range
    occurrences: list[dict[str, Any]] = []
    cur = base_start
    # comeca no range_start se for depois, senao no base
    day_cursor = base_start
    limit_iter = 366  # seguranca: ate 1 ano de expansao por chamada
    i = 0
    while day_cursor < range_end and i < limit_iter:
        i += 1

        if until is not None and day_cursor > until:
            break

        if day_cursor >= range_start:
            include = False
            wd = day_cursor.weekday()  # 0=segunda..6=domingo (Python)
            # converte para 0=domingo..6=sabado
            wd_sun = (wd + 1) % 7

            if recurrence == "daily":
                include = True
            elif recurrence == "weekdays":
                include = wd < 5  # seg-sex
            elif recurrence == "weekly":
                include = wd_sun == (base_start.weekday() + 1) % 7
            elif recurrence == "custom":
                include = wd_sun in custom_days

            if include:
                occ_start = day_cursor
                occ_end = occ_start + duration
                occurrences.append(dict(
                    row,
                    occurrence_start=occ_start.isoformat(),
                    occurrence_end=occ_end.isoformat(),
                ))

        # proximo dia (mantendo a hora)
        day_cursor = day_cursor + timedelta(days=1)

    return occurrences


# ---------- endpoints ----------

@router.get("/events", response_model=list[CalendarEventOut])
async def list_events(range: str = "hoje", limit: int = 200) -> list[CalendarEventOut]:
    state = get_state()
    range_start, range_end = _parse_range(range)

    # pega todos os mestres que podem ter ocorrencias no range
    # (inclui os sem recorrencia direto no range)
    rows = state.memory.store.query(
        """
        SELECT * FROM calendar_events
        WHERE (recurrence IS NULL OR recurrence = 'none')
              AND start_at >= ? AND start_at < ?
        UNION
        SELECT * FROM calendar_events
        WHERE recurrence IS NOT NULL AND recurrence != 'none'
              AND (recurrence_until IS NULL OR recurrence_until >= ?)
        ORDER BY start_at ASC
        LIMIT ?
        """,
        (range_start.isoformat(), range_end.isoformat(),
         range_start.isoformat(), limit * 2),
    )

    # expande
    expanded: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        occs = _expand_occurrences(d, range_start, range_end)
        expanded.extend(occs)

    # ordena por horario de ocorrencia
    expanded.sort(key=lambda x: x["occurrence_start"])
    expanded = expanded[:limit]

    out: list[CalendarEventOut] = []
    for e in expanded:
        out.append(CalendarEventOut(
            id=e["id"],
            title=e["title"],
            description=e["description"],
            location=e["location"],
            start_at=e["occurrence_start"],
            end_at=e["occurrence_end"],
            all_day=bool(e["all_day"]),
            source=e["source"] or "local",
            recurrence=e.get("recurrence") or "none",
            recurrence_days=(
                [int(x) for x in e["recurrence_days"].split(",") if x.strip()]
                if e.get("recurrence_days") else None
            ),
            recurrence_until=e.get("recurrence_until"),
            parent_id=e.get("parent_id"),
        ))
    return out


@router.post("/events", response_model=CreateEventResponse, status_code=201)
async def create_event(payload: CalendarEventIn) -> CreateEventResponse:
    from cortex.tools.calendar import _parse_when

    state = get_state()

    start = _parse_when(payload.start)
    if start is None:
        raise HTTPException(status_code=400, detail=f"data invalida: {payload.start}")

    if payload.end:
        end = _parse_when(payload.end)
        if end is None:
            end = start + timedelta(hours=1)
    elif payload.duration_minutes:
        end = start + timedelta(minutes=payload.duration_minutes)
    else:
        end = start + timedelta(hours=1)

    if end <= start:
        raise HTTPException(status_code=400, detail="data final deve ser depois da inicial")

    # validar recorrencia
    valid_rec = {"none", "daily", "weekdays", "weekly", "custom"}
    if payload.recurrence not in valid_rec:
        raise HTTPException(status_code=400, detail=f"recurrence invalida: {payload.recurrence}")

    if payload.recurrence == "custom" and not payload.recurrence_days:
        raise HTTPException(status_code=400, detail="custom precisa de recurrence_days")

    eid = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat()

    days_str = (
        ",".join(str(d) for d in payload.recurrence_days)
        if payload.recurrence_days else None
    )

    # checa sobreposicoes (so para eventos sem recorrencia ou primeira ocorrencia)
    overlaps: list[OverlapWarning] = []
    if payload.recurrence == "none":
        conflict_rows = state.memory.store.query(
            """
            SELECT id, title, start_at, end_at FROM calendar_events
            WHERE (recurrence IS NULL OR recurrence = 'none')
              AND start_at < ? AND end_at > ?
            """,
            (end.isoformat(), start.isoformat()),
        )
        for c in conflict_rows:
            overlaps.append(OverlapWarning(
                with_id=c["id"],
                with_title=c["title"],
                with_start=c["start_at"],
                with_end=c["end_at"],
            ))

    state.memory.store.execute(
        """
        INSERT INTO calendar_events
          (id, title, description, location, start_at, end_at, source,
           recurrence, recurrence_days, recurrence_until,
           created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'local', ?, ?, ?, ?, ?)
        """,
        (eid, payload.title, payload.description, payload.location,
         start.isoformat(), end.isoformat(),
         payload.recurrence, days_str, payload.recurrence_until,
         now_iso, now_iso),
    )

    return CreateEventResponse(
        event=CalendarEventOut(
            id=eid,
            title=payload.title,
            description=payload.description,
            location=payload.location,
            start_at=start.isoformat(),
            end_at=end.isoformat(),
            source="local",
            recurrence=payload.recurrence,
            recurrence_days=payload.recurrence_days,
            recurrence_until=payload.recurrence_until,
        ),
        overlaps=overlaps,
    )


@router.delete("/events/{event_id}", status_code=204)
async def delete_event(event_id: str) -> None:
    state = get_state()
    row = state.memory.store.query_one(
        "SELECT id FROM calendar_events WHERE id = ?", (event_id,)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="evento nao encontrado")
    state.memory.store.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))


@router.post("/sync", status_code=200)
async def sync_calendar(days_ahead: int = 30) -> dict[str, int]:
    """Sincroniza Google Calendar -> local."""
    from cortex.tools.google_calendar import GoogleCalendarClient

    state = get_state()
    gc = GoogleCalendarClient()
    if not gc.has_token():
        raise HTTPException(status_code=400, detail="sem token Google. Rode `cortex calendar auth`")

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days_ahead)

    try:
        events = gc.list_events(time_min=now, time_max=end, max_results=250)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"erro Google: {e}")

    inserted = 0
    updated = 0
    for ev in events:
        existing = state.memory.store.query_one(
            "SELECT id FROM calendar_events WHERE source = 'google' AND external_id = ?",
            (ev.id,),
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        if existing:
            state.memory.store.execute(
                """
                UPDATE calendar_events
                SET title=?, description=?, location=?, start_at=?, end_at=?, all_day=?, updated_at=?
                WHERE id=?
                """,
                (ev.summary, ev.description, ev.location, ev.start_iso, ev.end_iso,
                 1 if ev.all_day else 0, now_iso, existing["id"]),
            )
            updated += 1
        else:
            state.memory.store.execute(
                """
                INSERT INTO calendar_events
                  (id, title, description, location, start_at, end_at, all_day, source, external_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'google', ?, ?, ?)
                """,
                (str(uuid.uuid4()), ev.summary, ev.description, ev.location,
                 ev.start_iso, ev.end_iso, 1 if ev.all_day else 0, ev.id, now_iso, now_iso),
            )
            inserted += 1

    return {"inserted": inserted, "updated": updated, "total": len(events)}
