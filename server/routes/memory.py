"""Rotas de memoria: episodica, semantica, projetos, sources."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from server.deps import get_state

router = APIRouter(prefix="/memory", tags=["memory"])


class EpisodicOut(BaseModel):
    id: str
    session_id: str
    ts: str
    summary: str
    content: str
    tags: str | None = None
    importance: float = 0.5
    project_id: str | None = None


class SemanticOut(BaseModel):
    id: str
    key: str
    value: str
    source: str | None = None
    confidence: float = 0.7
    updated_at: str
    project_id: str | None = None


@router.get("/episodic", response_model=list[EpisodicOut])
async def list_episodic(
    limit: int = 50,
    project_id: str | None = None,
) -> list[EpisodicOut]:
    state = get_state()
    if project_id:
        rows = state.memory.store.query(
            "SELECT * FROM episodic WHERE project_id = ? ORDER BY ts DESC LIMIT ?",
            (project_id, limit),
        )
    else:
        rows = state.memory.store.query(
            "SELECT * FROM episodic ORDER BY ts DESC LIMIT ?", (limit,)
        )
    return [EpisodicOut(**dict(r)) for r in rows]


@router.get("/semantic", response_model=list[SemanticOut])
async def list_semantic(
    limit: int = 100,
    project_id: str | None = None,
) -> list[SemanticOut]:
    state = get_state()
    if project_id:
        rows = state.memory.store.query(
            "SELECT * FROM semantic WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
            (project_id, limit),
        )
    else:
        rows = state.memory.store.query(
            "SELECT * FROM semantic ORDER BY updated_at DESC LIMIT ?", (limit,)
        )
    return [SemanticOut(**dict(r)) for r in rows]


@router.get("/stats")
async def memory_stats() -> dict:
    state = get_state()
    out: dict[str, int] = {}
    for table in ["sessions", "messages", "episodic", "semantic", "projects",
                  "project_sources", "embeddings", "notes", "timers", "reminders",
                  "calendar_events", "audit"]:
        try:
            row = state.memory.store.query_one(f"SELECT COUNT(*) AS n FROM {table}")
            out[table] = row["n"] if row else 0
        except Exception:
            out[table] = 0
    return out
