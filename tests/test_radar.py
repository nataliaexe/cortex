import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from cortex.memory.radar import RadarRepo
from cortex.memory.store import Store
from cortex.tools import radar_tool

TZ = ZoneInfo("America/Sao_Paulo")


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "radar.db")
    yield SimpleNamespace(store=store, radar=RadarRepo(store))
    store.close()


def test_first_check_is_baseline_and_changes_report_new_lines(memory):
    w = memory.radar.add_watch("Thiel", "https://thiel.test")
    page = "Thiel Fellowship\nApplications are currently closed for this cycle.\nFooter"
    assert memory.radar.record_check(w["id"], page) == []
    assert memory.radar.record_check(w["id"], page + "\n") == []  # so espaco: nao muda

    added = memory.radar.record_check(
        w["id"], page.replace("currently closed for this cycle", "now OPEN until March 15, 2027")
    )
    assert added == ["Applications are now OPEN until March 15, 2027."]
    assert memory.radar.get_watch(w["id"])["last_changed_at"]

    # falha de download nao apaga a linha de base
    assert memory.radar.record_check(w["id"], None, "timeout") == []
    assert memory.radar.get_watch(w["id"])["last_error"] == "timeout"


def test_short_noise_lines_are_ignored(memory):
    w = memory.radar.add_watch("x", "https://x.test")
    memory.radar.record_check(w["id"], "Visitantes: 100\nTexto fixo bem comprido do edital")
    assert memory.radar.record_check(w["id"], "Visitantes: 101\nTexto fixo bem comprido do edital") == []


def test_add_watch_dedupes_by_url_and_remove_by_name(memory):
    memory.radar.add_watch("Falling Walls", "https://fw.test")
    memory.radar.add_watch("FW de novo", "https://fw.test")
    assert len(memory.radar.list_watches()) == 1
    assert memory.radar.remove_watch("falling walls") == 1


def test_opportunity_dedupe_and_deadline_thresholds(memory):
    opp, created = memory.radar.add_opportunity("Thiel Fellowship", deadline="2027-01-20")
    again, created_again = memory.radar.add_opportunity("thiel fellowship", offer="US$200k")
    assert created and not created_again and again["offer"] == "US$200k"

    assert memory.radar.deadline_reminders(date(2027, 1, 1)) == []
    [(o, days, crossed)] = memory.radar.deadline_reminders(date(2027, 1, 13))
    assert days == 7 and crossed == [14, 7]
    assert memory.radar.deadline_reminders(date(2027, 1, 21)) == []

    memory.radar.update_opportunity(opp["id"], status="applied")
    assert memory.radar.deadline_reminders(date(2027, 1, 18)) == []
    with pytest.raises(ValueError):
        memory.radar.update_opportunity(opp["id"], status="talvez")


def test_scheduler_radar_notifies_each_threshold_once(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *a, **k: notices.append(a))
    monkeypatch.setattr(radar_tool, "fetch_page", lambda url: "pagina estavel do programa")
    memory.radar.add_opportunity("Falling Walls Lab", deadline="2027-02-10")
    service = SchedulerService(memory, sound_enabled=False)

    # notebook ficou desligado e so ligou faltando 5 dias: um aviso so (limites 14 e 7 juntos)
    service._run_radar(datetime(2027, 2, 5, 10, 0, tzinfo=TZ))
    service._run_radar(datetime(2027, 2, 5, 15, 0, tzinfo=TZ))
    assert [n[0] for n in notices] == ["Cortex - prazo em 5 dias"]

    service._run_radar(datetime(2027, 2, 8, 9, 0, tzinfo=TZ))
    assert notices[-1][0] == "Cortex - prazo em 2 dias"
    service._run_radar(datetime(2027, 2, 9, 9, 0, tzinfo=TZ))
    assert len(notices) == 2


def test_scheduler_radar_reports_page_change(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *a, **k: notices.append(a))
    w = memory.radar.add_watch("FAPEMIG", "https://fapemig.test")
    memory.radar.record_check(w["id"], "Chamadas abertas: nenhuma no momento")
    monkeypatch.setattr(radar_tool, "fetch_page", lambda url: "Chamadas abertas: Chamada 12/2027 - Bolsas de iniciacao cientifica")
    SchedulerService(memory, sound_enabled=False)._run_radar(datetime(2027, 3, 1, 9, 0, tzinfo=TZ))
    assert notices and "FAPEMIG mudou" in notices[0][1] and "Chamada 12/2027" in notices[0][1]


def test_parse_opportunities_tolerates_wrapping():
    text = 'Aqui:\n```json\n[{"title": "Foresight Fellowship", "deadline": "2027-03-01"}, {"title": ""}]\n```'
    assert radar_tool.parse_opportunities(text) == [{"title": "Foresight Fellowship", "deadline": "2027-03-01"}]
    assert radar_tool.parse_opportunities("nada aqui") == []
    assert radar_tool.parse_opportunities("[nao e json]") == []


def test_scan_email_extracts_and_stores(monkeypatch, memory):
    from cortex.tools import gmail

    monkeypatch.setattr(gmail, "_target_accounts", lambda account: ["eu@gmail.com"])

    class Call:
        def __init__(self, v):
            self.v = v

        def execute(self):
            return self.v

    messages = SimpleNamespace(
        list=lambda **kw: Call({"messages": [{"id": "n1"}]}),
        get=lambda **kw: Call({"payload": {"mimeType": "text/plain", "headers": [{"name": "Subject", "value": "Founders Inc weekly"}],
                                           "body": {"data": "QXBwbHkgYnkgSmFu"}}}),
    )
    monkeypatch.setattr(gmail, "_service", lambda a: SimpleNamespace(users=lambda: SimpleNamespace(messages=lambda: messages)))

    prompts = []

    class Router:
        async def route(self, task, msgs):
            prompts.append(msgs[0].content)
            return SimpleNamespace(text='[{"title": "Founders Inc Residency", "organization": "Founders Inc", "deadline": "2027-01-31", "offer": "US$100k"}]')

    ctx = SimpleNamespace(memory=memory, router=Router())
    result = asyncio.run(radar_tool.RadarScanEmail().run({}, ctx))
    assert result.ok and "NOVA: Founders Inc Residency" in result.output
    assert "Founders Inc weekly" in prompts[0]
    assert memory.radar.list_opportunities()[0]["deadline"] == "2027-01-31"

    no_router = asyncio.run(radar_tool.RadarScanEmail().run({}, SimpleNamespace(memory=memory, router=None)))
    assert not no_router.ok
