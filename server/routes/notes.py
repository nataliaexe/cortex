"""Rotas de notas."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server.deps import get_state

router = APIRouter(prefix="/notes", tags=["notes"])


class NoteIn(BaseModel):
    content: str = Field(..., min_length=1)
    title: str | None = None
    tags: list[str] = []
    project_id: str | None = None


class NoteOut(BaseModel):
    id: str
    title: str | None = None
    content: str
    tags: str | None = None
    created_at: str
    updated_at: str
    project_id: str | None = None


@router.get("", response_model=list[NoteOut])
async def list_notes(
    limit: int = 50,
    search: str | None = None,
    tag: str | None = None,
    project_id: str | None = None,
) -> list[NoteOut]:
    state = get_state()
    sql = "SELECT * FROM notes WHERE 1=1"
    params: list = []

    if search:
        sql += " AND (title LIKE ? OR content LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    if tag:
        sql += " AND tags LIKE ?"
        params.append(f"%{tag}%")
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)

    sql += " ORDER BY updated_at DESC LIMIT ?"
    params.append(limit)

    rows = state.memory.store.query(sql, params)
    return [NoteOut(**dict(r)) for r in rows]


@router.post("", response_model=NoteOut, status_code=201)
async def create_note(payload: NoteIn) -> NoteOut:
    state = get_state()
    nid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    title = payload.title or payload.content[:60]
    tags_str = ",".join(payload.tags) if payload.tags else None

    state.memory.store.execute(
        """
        INSERT INTO notes (id, title, content, tags, created_at, updated_at, project_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (nid, title, payload.content, tags_str, now, now, payload.project_id),
    )

    row = state.memory.store.query_one("SELECT * FROM notes WHERE id = ?", (nid,))
    return NoteOut(**dict(row))


@router.delete("/{note_id}", status_code=204)
async def delete_note(note_id: str) -> None:
    state = get_state()
    row = state.memory.store.query_one("SELECT id FROM notes WHERE id = ?", (note_id,))
    if row is None:
        raise HTTPException(status_code=404, detail="nota nao encontrada")
    state.memory.store.execute("DELETE FROM notes WHERE id = ?", (note_id,))
