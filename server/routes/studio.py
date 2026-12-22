"""APIs dos modulos de vida/estudo: contatos, radar, candidaturas, diario, flashcards, arquivos."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from server.deps import get_state

router = APIRouter(prefix="/studio", tags=["studio"])


def _memory():
    return get_state().memory


# ---------- contatos ----------

class ContactCreate(BaseModel):
    name: str = Field(min_length=1)
    organization: str | None = None
    context: str | None = None
    email: str | None = None
    next_step: str | None = None
    next_step_due: str | None = None


class ContactLog(BaseModel):
    summary: str = Field(min_length=1)
    direction: str = "note"
    channel: str | None = None


@router.get("/contacts")
async def list_contacts() -> dict[str, Any]:
    mem = _memory()
    due = {c["id"]: c["reasons"] for c in mem.contacts.due_followups(date.today())}
    contacts = [{**c, "followup_reasons": due.get(c["id"], [])} for c in mem.contacts.list(limit=500)]
    return {"contacts": contacts, "followups": len(due)}


@router.post("/contacts")
async def create_contact(payload: ContactCreate):
    return _memory().contacts.add(payload.name, **payload.model_dump(exclude={"name"}, exclude_none=True))


@router.get("/contacts/{contact_id}/interactions")
async def contact_interactions(contact_id: str):
    return _memory().contacts.interactions(contact_id, limit=50)


@router.post("/contacts/{contact_id}/log")
async def log_contact(contact_id: str, payload: ContactLog):
    mem = _memory()
    if mem.contacts.get(contact_id) is None:
        raise HTTPException(status_code=404, detail="contato nao encontrado")
    try:
        return mem.contacts.log_interaction(contact_id, payload.summary, payload.direction, payload.channel)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ---------- radar ----------

class OpportunityCreate(BaseModel):
    title: str = Field(min_length=1)
    organization: str | None = None
    deadline: str | None = None
    url: str | None = None
    offer: str | None = None
    requirements: str | None = None


class OpportunityPatch(BaseModel):
    status: str | None = None
    deadline: str | None = None
    notes: str | None = None


class WatchCreate(BaseModel):
    name: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")


@router.get("/opportunities")
async def list_opportunities(status: str = "open"):
    return _memory().radar.list_opportunities(None if status == "all" else status)


@router.post("/opportunities")
async def create_opportunity(payload: OpportunityCreate):
    opp, _ = _memory().radar.add_opportunity(payload.title, source="web", **payload.model_dump(exclude={"title"}, exclude_none=True))
    return opp


@router.patch("/opportunities/{opp_id}")
async def patch_opportunity(opp_id: str, payload: OpportunityPatch):
    mem = _memory()
    if mem.radar.get_opportunity(opp_id) is None:
        raise HTTPException(status_code=404, detail="oportunidade nao encontrada")
    try:
        return mem.radar.update_opportunity(opp_id, **payload.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/watches")
async def list_watches():
    return [{k: v for k, v in w.items() if k != "last_text"} for w in _memory().radar.list_watches()]


@router.post("/watches")
async def create_watch(payload: WatchCreate):
    import asyncio

    from cortex.tools.radar_tool import fetch_page

    mem = _memory()
    watch = mem.radar.add_watch(payload.name, payload.url)
    text = await asyncio.to_thread(fetch_page, payload.url)
    mem.radar.record_check(watch["id"], text)
    return {k: v for k, v in mem.radar.get_watch(watch["id"]).items() if k != "last_text"}


@router.delete("/watches/{watch_id}")
async def delete_watch(watch_id: str):
    mem = _memory()
    watch = mem.radar.get_watch(watch_id)
    if watch is None:
        raise HTTPException(status_code=404, detail="pagina nao encontrada")
    mem.radar.remove_watch(watch["url"])
    return {"ok": True}


# ---------- candidaturas ----------

class SnippetSave(BaseModel):
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)
    category: str | None = None
    language: str = "pt"


@router.get("/answers")
async def list_answers():
    mem = _memory()
    return {"snippets": mem.applications.list_snippets(), "drafts": mem.applications.list_drafts(limit=30)}


@router.put("/answers")
async def save_answer(payload: SnippetSave):
    snippet, _ = _memory().applications.save_snippet(payload.title, payload.content, payload.category, payload.language)
    return snippet


@router.delete("/answers/{title}")
async def delete_answer(title: str):
    if not _memory().applications.delete_snippet(title):
        raise HTTPException(status_code=404, detail="resposta nao encontrada")
    return {"ok": True}


# ---------- diario ----------

class LabCreate(BaseModel):
    project: str = Field(min_length=1)
    tested: str = Field(min_length=1)
    result: str | None = None
    next_step: str | None = None


@router.get("/lab")
async def list_lab(project: str | None = None):
    mem = _memory()
    return {"entries": mem.lab.list(project, limit=200), "projects": mem.lab.projects()}


@router.post("/lab")
async def create_lab(payload: LabCreate):
    return _memory().lab.add(payload.project, payload.tested, payload.result, payload.next_step)


# ---------- flashcards ----------

class CardCreate(BaseModel):
    deck: str = Field(min_length=1)
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)


class CardReview(BaseModel):
    grade: int = Field(ge=1, le=4)


@router.get("/flashcards/decks")
async def flashcard_decks():
    return _memory().flashcards.decks(date.today())


@router.get("/flashcards/due")
async def flashcards_due(deck: str | None = None, limit: int = 50):
    return _memory().flashcards.due(date.today(), deck, limit)


@router.post("/flashcards")
async def create_card(payload: CardCreate):
    return _memory().flashcards.add(payload.deck, payload.front, payload.back)


@router.post("/flashcards/{card_id}/review")
async def review_card(card_id: str, payload: CardReview):
    try:
        return _memory().flashcards.review(card_id, payload.grade)
    except LookupError:
        raise HTTPException(status_code=404, detail="cartao nao encontrado")


# ---------- arquivos gerados (~/cortex-arquivo) ----------

@router.get("/files")
async def list_files():
    from cortex.tools.creative_tool import OUTPUT_ROOT

    if not OUTPUT_ROOT.is_dir():
        return []
    files = [p for p in OUTPUT_ROOT.rglob("*") if p.is_file() and not p.name.startswith(".")]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "path": str(p.relative_to(OUTPUT_ROOT)),
            "kind": p.parent.name if p.parent != OUTPUT_ROOT else "outros",
            "size": p.stat().st_size,
            "modified": p.stat().st_mtime,
        }
        for p in files[:300]
    ]


@router.get("/files/{path:path}")
async def get_file(path: str):
    from cortex.tools.creative_tool import OUTPUT_ROOT

    target = (OUTPUT_ROOT / path).resolve()
    if not target.is_relative_to(OUTPUT_ROOT.resolve()) or not target.is_file():
        raise HTTPException(status_code=404, detail="arquivo nao encontrado")
    return FileResponse(target)
