"""Personal assistant data APIs."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server.deps import get_state

router = APIRouter(prefix="/personal", tags=["personal"])


class InboxCreate(BaseModel):
    content: str = Field(min_length=1)
    kind: str = "text"


class CommitmentCreate(BaseModel):
    title: str = Field(min_length=1)
    description: str | None = None
    due_date: str | None = None


class CommitmentSkip(BaseModel):
    reason: str | None = None


class IdeaCreate(BaseModel):
    title: str = Field(min_length=1)
    description: str | None = None
    stage: str = "seed"


class IdeaUpdate(BaseModel):
    stage: str | None = None
    codex_project_id: str | None = None


class LearningCreate(BaseModel):
    title: str = Field(min_length=1)
    description: str | None = None
    objective: str | None = None
    total_minutes_planned: int | None = Field(default=None, gt=0)


class MilestoneCreate(BaseModel):
    title: str = Field(min_length=1)
    description: str | None = None
    target_minutes: int | None = Field(default=None, gt=0)
    due_date: str | None = None


class LearningProgress(BaseModel):
    minutes: int = Field(gt=0)


class FinanceCreate(BaseModel):
    amount: float = Field(gt=0)
    kind: Literal["income", "expense"]
    description: str | None = None
    category: str | None = None
    occurred_at: str | None = None


class FocusSet(BaseModel):
    tasks: list[str] = Field(min_length=1, max_length=3)


class FocusToggle(BaseModel):
    done: bool = True


@router.get("/today")
async def today() -> dict[str, Any]:
    state = get_state()
    memory = state.memory
    current_day = datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    events = memory.store.query(
        "SELECT id, title, start_at, end_at, location FROM calendar_events "
        "WHERE date(start_at) = ? ORDER BY start_at ASC",
        (current_day,),
    )
    commitments = memory.commitments.list(active_only=True, limit=100)
    due = [item for item in commitments if item["due_date"] and item["due_date"].startswith(current_day)]
    overdue = memory.commitments.get_overdue()
    blocks = memory.time_blocks.get_for_day(current_day)
    pending_inbox = memory.inbox.list(status="pending", limit=100)
    ideas = memory.ideas.list(stage="seed", limit=20)
    alarms = memory.persistent_alarms.list(limit=20)
    return {
        "date": current_day,
        "events": [dict(item) for item in events],
        "commitments_due": due,
        "overdue": overdue,
        "time_blocks": blocks,
        "pending_inbox_count": len(pending_inbox),
        "seed_ideas": ideas,
        "alarms": alarms,
        "focus": memory.focus.list_day(current_day),
    }


@router.put("/focus/{day}")
async def set_focus(day: str, payload: FocusSet):
    return get_state().memory.focus.set_day(_valid_day(day), payload.tasks)


@router.post("/focus/{day}/{position}")
async def toggle_focus(day: str, position: int, payload: FocusToggle):
    memory = get_state().memory
    if not memory.focus.mark_done(_valid_day(day), position, payload.done):
        raise HTTPException(status_code=404, detail="tarefa de foco nao encontrada")
    return memory.focus.list_day(day)


def _valid_day(day: str) -> str:
    try:
        return datetime.strptime(day, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise HTTPException(status_code=422, detail="dia deve ser YYYY-MM-DD")


@router.get("/inbox")
async def list_inbox(status: str | None = None, kind: str | None = None, limit: int = 50):
    return get_state().memory.inbox.list(status=status, kind=kind, limit=limit)


@router.post("/inbox")
async def create_inbox_item(payload: InboxCreate):
    memory = get_state().memory
    item_id = memory.inbox.add(payload.content, kind=payload.kind)
    return memory.inbox.get(item_id)


@router.post("/inbox/{item_id}/archive")
async def archive_inbox_item(item_id: str):
    memory = get_state().memory
    if memory.inbox.get(item_id) is None:
        raise HTTPException(status_code=404, detail="Inbox item not found")
    memory.inbox.archive(item_id)
    return memory.inbox.get(item_id)


@router.get("/commitments")
async def list_commitments(status: str | None = None, limit: int = 50):
    return get_state().memory.commitments.list(status=status, active_only=status is None, limit=limit)


@router.post("/commitments")
async def create_commitment(payload: CommitmentCreate):
    memory = get_state().memory
    item_id = memory.commitments.add(payload.title, payload.description, payload.due_date)
    row = memory.store.query_one("SELECT * FROM commitments WHERE id = ?", (item_id,))
    return dict(row)


@router.post("/commitments/{item_id}/complete")
async def complete_commitment(item_id: str):
    memory = get_state().memory
    if memory.store.query_one("SELECT id FROM commitments WHERE id = ?", (item_id,)) is None:
        raise HTTPException(status_code=404, detail="Commitment not found")
    memory.commitments.complete(item_id)
    return {"status": "completed", "id": item_id}


@router.post("/commitments/{item_id}/skip")
async def skip_commitment(item_id: str, payload: CommitmentSkip):
    memory = get_state().memory
    if memory.store.query_one("SELECT id FROM commitments WHERE id = ?", (item_id,)) is None:
        raise HTTPException(status_code=404, detail="Commitment not found")
    memory.commitments.skip(item_id, payload.reason)
    return {"status": "skipped", "id": item_id}


@router.get("/ideas")
async def list_ideas(stage: str | None = None, limit: int = 50):
    return get_state().memory.ideas.list(stage=stage, limit=limit)


@router.post("/ideas")
async def create_idea(payload: IdeaCreate):
    memory = get_state().memory
    idea_id = memory.ideas.add(payload.title, payload.description, payload.stage)
    return memory.ideas.get(idea_id)


@router.patch("/ideas/{idea_id}")
async def update_idea(idea_id: str, payload: IdeaUpdate):
    memory = get_state().memory
    idea = memory.ideas.get(idea_id)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    if payload.stage is not None:
        memory.ideas.update_stage(idea_id, payload.stage)
    if payload.codex_project_id is not None:
        memory.ideas.link_to_codex(idea_id, payload.codex_project_id)
    return memory.ideas.get(idea_id)


@router.get("/learning")
async def list_learning_plans(status: str | None = None):
    return get_state().memory.learning.list_plans(status=status)


@router.post("/learning")
async def create_learning_plan(payload: LearningCreate):
    memory = get_state().memory
    plan_id = memory.learning.create_plan(
        payload.title,
        payload.description,
        payload.objective,
        payload.total_minutes_planned,
    )
    return memory.learning.get_plan(plan_id)


@router.get("/learning/{plan_id}/milestones")
async def list_learning_milestones(plan_id: str):
    memory = get_state().memory
    if memory.learning.get_plan(plan_id) is None:
        raise HTTPException(status_code=404, detail="Learning plan not found")
    return memory.learning.get_milestones(plan_id)


@router.post("/learning/{plan_id}/milestones")
async def create_learning_milestone(plan_id: str, payload: MilestoneCreate):
    memory = get_state().memory
    if memory.learning.get_plan(plan_id) is None:
        raise HTTPException(status_code=404, detail="Learning plan not found")
    milestone_id = memory.learning.add_milestone(
        plan_id,
        payload.title,
        payload.description,
        payload.target_minutes,
        payload.due_date,
    )
    return next(item for item in memory.learning.get_milestones(plan_id) if item["id"] == milestone_id)


@router.post("/learning/{plan_id}/progress")
async def add_learning_progress(plan_id: str, payload: LearningProgress):
    memory = get_state().memory
    if memory.learning.get_plan(plan_id) is None:
        raise HTTPException(status_code=404, detail="Learning plan not found")
    memory.learning.add_minutes(plan_id, payload.minutes)
    return memory.learning.get_plan(plan_id)


@router.get("/finance")
async def list_transactions(kind: str | None = None, category: str | None = None, limit: int = 100):
    return get_state().memory.finance.list(kind=kind, category=category, limit=limit)


@router.post("/finance")
async def create_transaction(payload: FinanceCreate):
    memory = get_state().memory
    transaction_id = memory.finance.add(
        payload.amount,
        payload.kind,
        payload.description,
        payload.category,
        payload.occurred_at,
    )
    row = memory.store.query_one("SELECT * FROM transactions WHERE id = ?", (transaction_id,))
    return dict(row)


@router.get("/finance/summary")
async def finance_summary(month: str | None = None):
    return get_state().memory.finance.get_summary(month=month)
