"""Rotas de auditoria."""

from __future__ import annotations

import json

from fastapi import APIRouter
from pydantic import BaseModel

from server.deps import get_state

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditOut(BaseModel):
    id: str
    ts: str
    tool: str
    args: dict
    decision: str
    reason: str | None = None
    result: str | None = None
    session_id: str | None = None
    project_id: str | None = None


@router.get("", response_model=list[AuditOut])
async def list_audit(
    limit: int = 50,
    decision: str | None = None,
    tool: str | None = None,
    session_id: str | None = None,
) -> list[AuditOut]:
    state = get_state()
    sql = "SELECT * FROM audit WHERE 1=1"
    params: list = []

    if decision:
        sql += " AND decision = ?"
        params.append(decision)
    if tool:
        sql += " AND tool = ?"
        params.append(tool)
    if session_id:
        sql += " AND session_id = ?"
        params.append(session_id)

    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)

    rows = state.memory.store.query(sql, params)
    out = []
    for r in rows:
        try:
            args = json.loads(r["args"] or "{}")
        except Exception:
            args = {}
        out.append(AuditOut(
            id=r["id"],
            ts=r["ts"],
            tool=r["tool"],
            args=args,
            decision=r["decision"],
            reason=r["reason"],
            result=r["result"],
            session_id=r["session_id"],
            project_id=r["project_id"],
        ))
    return out
