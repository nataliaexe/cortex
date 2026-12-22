import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from cortex.memory.applications import ApplicationsRepo
from cortex.memory.lab import LabRepo
from cortex.memory.radar import RadarRepo
from cortex.memory.store import Store
from cortex.tools import applications_tool as apps
from cortex.tools import lab_tool as lab


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "apps.db")
    yield SimpleNamespace(
        store=store,
        applications=ApplicationsRepo(store),
        radar=RadarRepo(store),
        lab=LabRepo(store),
    )
    store.close()


class Router:
    def __init__(self, reply):
        self.reply = reply
        self.prompts = []

    async def route(self, task, msgs):
        self.prompts.append(msgs[0].content)
        return SimpleNamespace(text=self.reply)


def test_snippets_save_replace_and_fold_lookup(memory):
    _, created = memory.applications.save_snippet("Minha História", "versao 1", "historia")
    snippet, created_again = memory.applications.save_snippet("minha historia", "versao 2")
    assert created and not created_again
    assert snippet["content"] == "versao 2" and snippet["category"] == "historia"
    assert len(memory.applications.list_snippets()) == 1
    assert memory.applications.delete_snippet("MINHA HISTORIA")


def test_adapt_uses_snippets_and_radar_and_saves_draft(memory):
    memory.applications.save_snippet("one-liner", "Construo um assistente pessoal offline-first.", "one-liner")
    memory.radar.add_opportunity("Thiel Fellowship", offer="US$200k", requirements="ate 22 anos")
    router = Router("Eu construo o Cortex, um assistente offline-first.\n---\n- acrescente metricas de uso")
    ctx = SimpleNamespace(memory=memory, router=router)

    result = asyncio.run(apps.AnswerAdapt().run(
        {"program": "thiel", "question": "What are you building?", "max_words": 50, "tone": "ousado"}, ctx
    ))
    assert result.ok and "(7 palavras)" in result.output
    prompt = router.prompts[0]
    assert "assistente pessoal offline-first" in prompt and "US$200k" in prompt and "50 palavras" in prompt
    [draft] = memory.applications.list_drafts("thiel")
    assert draft["opportunity_id"] and draft["question"] == "What are you building?"


def test_adapt_requires_snippets_and_router(memory):
    assert not asyncio.run(apps.AnswerAdapt().run({"program": "x", "question": "y"}, SimpleNamespace(memory=memory, router=Router(""))) ).ok
    memory.applications.save_snippet("a", "b")
    no_llm = asyncio.run(apps.AnswerAdapt().run({"program": "x", "question": "y"}, SimpleNamespace(memory=memory, router=None)))
    assert not no_llm.ok and "LLM" in no_llm.error


def test_lab_log_list_and_report(memory):
    ctx = SimpleNamespace(memory=memory, router=Router("Semana 1: o sensor funcionou."))
    lab.LabLog().run({"project": "Genesis", "tested": "sensor de umidade", "result": "leitura estavel", "next_step": "calibrar"}, ctx)
    lab.LabLog().run({"project": "Outro", "tested": "x"}, ctx)
    assert len(memory.lab.list("genesis")) == 1 and memory.lab.projects() == ["Genesis", "Outro"]

    report = asyncio.run(lab.LabReport().run({"audience": "contatos", "project": "genesis"}, ctx))
    assert report.ok and report.output == "Semana 1: o sensor funcionou."
    assert "sensor de umidade" in ctx.router.prompts[0] and "mentores" in ctx.router.prompts[0]
    assert "Outro" not in ctx.router.prompts[0]

    empty = asyncio.run(lab.LabReport().run({"project": "inexistente"}, ctx))
    assert not empty.ok


def test_friday_weekly_post_nudge_once(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.memory.contacts import ContactsRepo
    from cortex.memory.focus import FocusRepo
    from cortex.scheduler.service import SchedulerService

    memory.focus = FocusRepo(memory.store)
    memory.contacts = ContactsRepo(memory.store)
    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *a, **k: notices.append(a))
    memory.lab.add("Genesis", "teste")
    service = SchedulerService(memory, sound_enabled=False)
    friday = datetime(2026, 12, 18, 17, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    service._run_focus_guardian(friday)
    service._run_focus_guardian(friday)
    weekly = [n for n in notices if n[0] == "Cortex - post semanal"]
    assert len(weekly) == 1 and "1 experimentos" in weekly[0][1]


def test_inbox_process_routes_each_category(tmp_path):
    import json
    from cortex.memory.commitments import CommitmentsRepo
    from cortex.memory.ideas import IdeasRepo
    from cortex.memory.inbox import InboxRepo
    from cortex.tools.inbox_tool import InboxProcess

    store = Store(tmp_path / "inbox.db")
    mem = SimpleNamespace(
        store=store, inbox=InboxRepo(store), commitments=CommitmentsRepo(store),
        ideas=IdeasRepo(store), radar=RadarRepo(store),
    )
    ids = {k: mem.inbox.add(text) for k, text in {
        "task": "mandar email pro Renato ate sexta",
        "idea": "app que treina pitch",
        "opp": "edital FAPEMIG IC",
        "junk": "asdf",
        "skip": "item que o modelo esquece",
    }.items()}
    reply = json.dumps([
        {"id": ids["task"], "category": "task", "title": "Mandar email pro Renato", "due": "2026-12-18"},
        {"id": ids["idea"], "category": "idea", "title": "App de pitch"},
        {"id": ids["opp"], "category": "opportunity", "title": "FAPEMIG IC"},
        {"id": ids["junk"], "category": "discard"},
        {"id": "inventado", "category": "task"},
    ])
    ctx = SimpleNamespace(memory=mem, router=Router(f"```json\n{reply}\n```"))
    result = asyncio.run(InboxProcess().run({}, ctx))

    assert result.ok and "Processados 4 de 5" in result.output
    assert mem.commitments.list()[0]["due_date"] == "2026-12-18"
    assert mem.ideas.list()[0]["title"] == "App de pitch"
    assert mem.radar.list_opportunities()[0]["title"] == "FAPEMIG IC"
    assert mem.inbox.get(ids["junk"])["status"] == "archived"
    assert mem.inbox.get(ids["skip"])["status"] == "pending"
    store.close()


def test_answer_save_never_overwrites_without_replace(memory):
    ctx = SimpleNamespace(memory=memory)
    apps.AnswerSave().run({"title": "minha historia", "content": "versao A"}, ctx)
    out = apps.AnswerSave().run({"title": "minha historia", "content": "versao B"}, ctx)
    assert "minha historia (2)" in out.output
    apps.AnswerSave().run({"title": "minha historia", "content": "versao C"}, ctx)
    titles = {s["title"]: s["content"] for s in memory.applications.list_snippets()}
    assert titles == {"minha historia": "versao A", "minha historia (2)": "versao B", "minha historia (3)": "versao C"}

    apps.AnswerSave().run({"title": "minha historia", "content": "versao nova", "replace": True}, ctx)
    assert memory.applications.get_snippet("minha historia")["content"] == "versao nova"
    # mesmo texto de novo nao duplica
    apps.AnswerSave().run({"title": "minha historia", "content": "versao nova"}, ctx)
    assert len(memory.applications.list_snippets()) == 3
