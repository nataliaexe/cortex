"""Rotas para alarmes persistentes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from server.deps import get_state

router = APIRouter(prefix="/alarms/persistent", tags=["persistent-alarms"])


@router.post("/")
async def create_persistent_alarm(
    time: str,
    label: str | None = None,
    max_attempts: int = 15,
    interval_seconds: int = 60,
):
    """Cria um alarme persistente."""
    state = get_state()
    alarm_id = state.memory.persistent_alarms.add(
        time=time,
        label=label,
        max_attempts=max_attempts,
        interval_seconds=interval_seconds,
    )
    return {"id": alarm_id, "time": time, "label": label}


@router.get("/")
async def list_persistent_alarms(limit: int = 20):
    """Lista alarmes persistentes."""
    state = get_state()
    alarms = state.memory.persistent_alarms.list(limit=limit)
    return {"alarms": alarms}


@router.get("/pending")
async def get_pending_alarms():
    """Retorna alarmes pendentes (hora passou e não completou)."""
    state = get_state()
    alarms = state.memory.persistent_alarms.get_pending()
    return {"alarms": alarms}


@router.get("/{alarm_id}")
async def get_persistent_alarm(alarm_id: str):
    """Busca um alarme por ID."""
    state = get_state()
    alarm = state.memory.persistent_alarms.get(alarm_id)
    if not alarm:
        raise HTTPException(status_code=404, detail="Alarm not found")
    return alarm


@router.post("/{alarm_id}/complete")
async def complete_persistent_alarm(alarm_id: str):
    """Marca alarme como completado."""
    state = get_state()
    state.memory.persistent_alarms.complete(alarm_id)
    return {"status": "completed"}

