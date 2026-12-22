"""Rotas de sync para app móvel."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from cortex.config import load_config
from cortex.memory.facade import Memory

router = APIRouter(prefix="/sync", tags=["sync"])


class SyncOperation(BaseModel):
    id: str
    op_type: str  # create/update/delete
    table_name: str
    payload: dict[str, Any]
    created_at: str


class SyncPushRequest(BaseModel):
    operations: list[SyncOperation]


class SyncPushResponse(BaseModel):
    accepted: list[str]
    rejected: list[dict[str, Any]]


class SyncPullItem(BaseModel):
    id: str
    op_type: str
    table_name: str
    payload: dict[str, Any]
    applied_at: str
    source: str


class SyncStatusResponse(BaseModel):
    version: str
    latest_sync: str | None
    tables_status: dict[str, str]


def get_memory() -> Memory:
    cfg = load_config()
    return Memory(cfg.database.path)


@router.post("/push", response_model=SyncPushResponse)
async def sync_push(request: SyncPushRequest):
    """Recebe operações pendentes do celular e aplica no PC."""
    mem = get_memory()

    accepted = []
    rejected = []

    for op in request.operations:
        try:
            # Aplica a operação na tabela correspondente
            if op.table_name == "inbox_items":
                if op.op_type == "create":
                    mem.inbox.add(
                        content=op.payload.get("content", ""),
                        kind=op.payload.get("kind", "text"),
                    )
                elif op.op_type == "update":
                    # Implementar update
                    pass
                elif op.op_type == "delete":
                    mem.inbox.delete(op.id)

            elif op.table_name == "ideas":
                if op.op_type == "create":
                    mem.ideas.add(
                        title=op.payload.get("title", ""),
                        description=op.payload.get("description"),
                        stage=op.payload.get("stage", "seed"),
                    )
                elif op.op_type == "update":
                    # Implementar update
                    pass
                elif op.op_type == "delete":
                    # Implementar delete
                    pass

            # Logga a operação
            mem.sync_log.log_operation(
                op_type=op.op_type,
                table_name=op.table_name,
                payload=op.payload,
                source="mobile",
            )

            accepted.append(op.id)

        except Exception as e:
            rejected.append({
                "id": op.id,
                "reason": str(e),
            })

    mem.close()
    return SyncPushResponse(accepted=accepted, rejected=rejected)


@router.get("/pull", response_model=list[SyncPullItem])
async def sync_pull(since: str | None = None):
    """Retorna mudanças no PC desde um timestamp."""
    mem = get_memory()

    if since is None:
        # Se não informado, retorna últimas 100 ops
        since = "1970-01-01T00:00:00Z"

    changes = mem.sync_log.get_changes_since(since)

    mem.close()

    return [
        SyncPullItem(
            id=c["id"],
            op_type=c["op_type"],
            table_name=c["table_name"],
            payload=json.loads(c["payload"]),
            applied_at=c["applied_at"],
            source=c["source"],
        )
        for c in changes
    ]


@router.get("/status", response_model=SyncStatusResponse)
async def sync_status():
    """Retorna status do sync."""
    mem = get_memory()

    latest = mem.sync_log.get_latest_timestamp()

    tables = {}
    for table in ["inbox_items", "ideas", "notes", "reminders"]:
        latest_table = mem.sync_log.get_latest_timestamp(table)
        tables[table] = latest_table or "never"

    mem.close()

    cfg = load_config()

    return SyncStatusResponse(
        version=cfg.app.version,
        latest_sync=latest,
        tables_status=tables,
    )
