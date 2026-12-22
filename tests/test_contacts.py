from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from cortex.memory.contacts import AmbiguousContact, ContactsRepo
from cortex.memory.focus import FocusRepo
from cortex.memory.store import Store
from cortex.tools import contacts_tool as tools


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "crm.db")
    yield SimpleNamespace(store=store, contacts=ContactsRepo(store), focus=FocusRepo(store))
    store.close()


def ctx(memory):
    return SimpleNamespace(memory=memory)


def test_find_ignores_accents_and_reports_ambiguity(memory):
    memory.contacts.add("Leíla Souza", organization="CNPEM")
    memory.contacts.add("Renato Lima")
    memory.contacts.add("Renata Alves")
    assert memory.contacts.find("leila")["organization"] == "CNPEM"
    assert memory.contacts.find("souza")["name"] == "Leíla Souza"
    assert memory.contacts.find("Renato Lima")["name"] == "Renato Lima"
    with pytest.raises(AmbiguousContact):
        memory.contacts.find("renat")
    assert memory.contacts.find("ninguem") is None


def test_awaiting_reply_keeps_first_sent_and_clears_on_reply(memory):
    c = memory.contacts.add("Edmar", follow_up_days=5)
    memory.contacts.log_interaction(c["id"], "mandei o pitch", "sent", occurred_at="2026-12-01T10:00:00+00:00")
    memory.contacts.log_interaction(c["id"], "cobrei", "sent", occurred_at="2026-12-04T10:00:00+00:00")
    assert memory.contacts.get(c["id"])["awaiting_reply_since"].startswith("2026-12-01")

    due = memory.contacts.due_followups(date(2026, 12, 6))
    assert due and "sem resposta ha 5 dias" in due[0]["reasons"][0]
    assert memory.contacts.due_followups(date(2026, 12, 5)) == []

    memory.contacts.log_interaction(c["id"], "respondeu, quer call", "received")
    assert memory.contacts.get(c["id"])["awaiting_reply_since"] is None
    assert memory.contacts.due_followups(date(2026, 12, 30)) == []


def test_contact_log_tool_creates_contact_and_next_step(memory):
    result = tools.ContactLog().run(
        {
            "name": "Leila",
            "organization": "CNPEM",
            "summary": "conversamos na feira; ela volta de ferias em janeiro",
            "direction": "meeting",
            "next_step": "marcar reuniao quando voltar de ferias",
            "next_step_due": "2027-01-12",
        },
        ctx(memory),
    )
    assert result.ok and "Contato novo cadastrado" in result.output

    due = memory.contacts.due_followups(date(2027, 1, 12))
    assert "marcar reuniao" in due[0]["reasons"][0]

    shown = tools.ContactShow().run({"name": "leila"}, ctx(memory))
    assert "volta de ferias" in shown.output

    cleared = tools.ContactUpdate().run({"name": "leila", "next_step": "", "next_step_due": ""}, ctx(memory))
    assert cleared.ok and memory.contacts.due_followups(date(2027, 1, 12)) == []

    bad = tools.ContactUpdate().run({"name": "leila", "next_step_due": "qualquer dia"}, ctx(memory))
    assert not bad.ok


def test_contact_add_updates_existing_instead_of_duplicating(memory):
    tools.ContactAdd().run({"name": "Renato", "organization": "Founders Inc"}, ctx(memory))
    tools.ContactAdd().run({"name": "renato", "email": "r@x.test"}, ctx(memory))
    contacts = memory.contacts.list()
    assert len(contacts) == 1 and contacts[0]["email"] == "r@x.test"


def test_morning_followup_notification_once(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *a, **k: notices.append(a))
    c = memory.contacts.add("Renato", next_step="mandar deck", next_step_due="2026-12-18")
    service = SchedulerService(memory, sound_enabled=False)
    morning = datetime(2026, 12, 18, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    service._run_focus_guardian(morning)
    service._run_focus_guardian(morning)
    followups = [n for n in notices if n[0] == "Cortex - follow-ups"]
    assert len(followups) == 1 and "Renato" in followups[0][1] and "mandar deck" in followups[0][1]


@pytest.mark.parametrize(
    "value, offset",
    [("hoje", 0), ("amanha", 1), ("7d", 7), ("+3d", 3), ("em 5 dias", 5), ("2 semanas", 14), ("1w", 7)],
)
def test_resolve_day_accepts_relative_dates(value, offset):
    from datetime import timedelta
    from cortex.tools.focus_tool import TZ, resolve_day

    assert resolve_day(value) == (datetime.now(TZ).date() + timedelta(days=offset)).isoformat()


def test_resolve_day_rejects_garbage():
    from cortex.tools.focus_tool import resolve_day

    with pytest.raises(ValueError):
        resolve_day("semana que vem")
