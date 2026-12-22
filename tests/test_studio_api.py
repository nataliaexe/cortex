import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from cortex.memory.applications import ApplicationsRepo
from cortex.memory.contacts import ContactsRepo
from cortex.memory.flashcards import FlashcardsRepo
from cortex.memory.lab import LabRepo
from cortex.memory.radar import RadarRepo
from cortex.memory.store import Store


@pytest.fixture
def routes(tmp_path, monkeypatch):
    import cortex.tools.creative_tool as creative
    import server.routes.studio as studio

    store = Store(tmp_path / "studio.db")
    mem = SimpleNamespace(
        store=store, contacts=ContactsRepo(store), radar=RadarRepo(store),
        applications=ApplicationsRepo(store), lab=LabRepo(store), flashcards=FlashcardsRepo(store),
    )
    monkeypatch.setattr(studio, "get_state", lambda: SimpleNamespace(memory=mem))
    out = tmp_path / "arquivo"
    (out / "mapas").mkdir(parents=True)
    (out / "mapas" / "m.html").write_text("<h1>mapa</h1>")
    (tmp_path / "segredo.txt").write_text("nao")
    monkeypatch.setattr(creative, "OUTPUT_ROOT", out)
    yield studio
    store.close()


def run(coro):
    return asyncio.run(coro)


def test_contacts_log_and_followups(routes):
    c = run(routes.create_contact(routes.ContactCreate(name="Renato", next_step="mandar deck", next_step_due="2020-01-01")))
    data = run(routes.list_contacts())
    assert data["followups"] == 1 and data["contacts"][0]["followup_reasons"]
    run(routes.log_contact(c["id"], routes.ContactLog(summary="mandei", direction="sent")))
    assert run(routes.contact_interactions(c["id"]))[0]["summary"] == "mandei"
    with pytest.raises(HTTPException):
        run(routes.log_contact(c["id"], routes.ContactLog(summary="x", direction="talvez")))


def test_opportunities_and_answers_and_lab_and_cards(routes):
    opp = run(routes.create_opportunity(routes.OpportunityCreate(title="Thiel", deadline="2027-01-10")))
    run(routes.patch_opportunity(opp["id"], routes.OpportunityPatch(status="applied")))
    assert run(routes.list_opportunities()) == [] and len(run(routes.list_opportunities("all"))) == 1

    run(routes.save_answer(routes.SnippetSave(title="one-liner", content="Construo o Cortex")))
    assert run(routes.list_answers())["snippets"][0]["title"] == "one-liner"
    run(routes.delete_answer("one-liner"))

    run(routes.create_lab(routes.LabCreate(project="Genesis", tested="sensor")))
    assert run(routes.list_lab())["projects"] == ["Genesis"]

    card = run(routes.create_card(routes.CardCreate(deck="SAT", front="2+2", back="4")))
    assert run(routes.flashcards_due())[0]["id"] == card["id"]
    run(routes.review_card(card["id"], routes.CardReview(grade=3)))
    assert run(routes.flashcards_due()) == []


def test_files_listing_and_no_path_traversal(routes):
    [f] = run(routes.list_files())
    assert f["path"] == "mapas/m.html" and f["kind"] == "mapas"
    assert str(run(routes.get_file("mapas/m.html")).path).endswith("m.html")
    with pytest.raises(HTTPException):
        run(routes.get_file("../segredo.txt"))
