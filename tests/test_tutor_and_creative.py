import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.flashcards import FlashcardsRepo, schedule
from cortex.memory.focus import FocusRepo
from cortex.memory.radar import RadarRepo
from cortex.memory.settings import SettingsRepo
from cortex.memory.store import Store
from cortex.tools import creative_tool, tutor_tool


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "tutor.db")
    yield SimpleNamespace(
        store=store, flashcards=FlashcardsRepo(store), settings=SettingsRepo(store),
        focus=FocusRepo(store), radar=RadarRepo(store), commitments=CommitmentsRepo(store),
    )
    store.close()


class Router:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    async def route(self, task, msgs):
        self.prompts.append(msgs[0].content)
        return SimpleNamespace(text=self.reply)


def test_sm2_intervals_grow_and_reset_on_error():
    ease, interval, reps = 2.5, 0, 0
    seen = []
    for _ in range(4):
        ease, interval, reps, lapsed = schedule(ease, interval, reps, 3)
        seen.append(interval)
    assert seen[0] == 1 and seen[1] == 3 and seen[2] > seen[1] and seen[3] > seen[2]
    ease2, interval2, reps2, lapsed = schedule(ease, interval, reps, 1)
    assert lapsed and interval2 == 1 and reps2 == 0 and ease2 < ease
    with pytest.raises(ValueError):
        schedule(2.5, 0, 0, 7)


def test_due_review_and_weak_cards(memory):
    today = date(2026, 12, 18)
    a = memory.flashcards.add("ENEM", "2+2?", "4", today=today)
    b = memory.flashcards.add("ENEM", "raiz de 9?", "3", today=today)
    memory.flashcards.review(a["id"], 1, today=today)
    memory.flashcards.review(b["id"], 4, today=today)
    assert memory.flashcards.due(today) == []
    assert [c["id"] for c in memory.flashcards.due(today + timedelta(days=1))] == [a["id"], b["id"]] or \
        memory.flashcards.due(today + timedelta(days=1))[0]["id"] == a["id"]
    assert memory.flashcards.weak_cards()[0]["id"] == a["id"]
    [deck] = memory.flashcards.decks(today + timedelta(days=1))
    assert deck["total"] == 2 and deck["lapses"] == 1


def test_generate_parses_cards_and_uses_mistakes(memory):
    wrong = memory.flashcards.add("ENEM", "Questao de logaritmo que errei", "x")
    memory.flashcards.review(wrong["id"], 1)
    router = Router('```json\n[{"front": "log2(8)?", "back": "3"}, {"front": "", "back": "x"}]\n```')
    ctx = SimpleNamespace(memory=memory, router=router)
    result = asyncio.run(tutor_tool.FlashcardsGenerate().run(
        {"topic": "logaritmos", "exam": "enem", "from_mistakes": True, "count": 5}, ctx
    ))
    assert result.ok and "1 cartoes criados no baralho 'ENEM'" in result.output
    assert "logaritmo que errei" in router.prompts[0] and "A-E" in router.prompts[0]


def test_pitch_metrics_and_evaluation(memory):
    m = tutor_tool.pitch_metrics("Um, so like we build, like, an assistant", 4, "en")
    assert m["words"] == 8 and m["wpm"] == 120 and m["fillers"] == {"um": 1, "like": 2}
    ctx = SimpleNamespace(memory=memory, router=Router("Clareza 7/10"))
    out = asyncio.run(tutor_tool.PitchEvaluate().run(
        {"transcript": "We build Cortex " * 50, "duration_seconds": 75, "target_seconds": 60}, ctx
    ))
    assert out.ok and "passou 15s" in out.output and "Clareza 7/10" in out.output


def test_mindmap_writes_html(memory, tmp_path, monkeypatch):
    monkeypatch.setattr(creative_tool, "OUTPUT_ROOT", tmp_path)
    code = "```mermaid\nmindmap\n  root((Fotossintese))\n    Luz\n      Clorofila\n    Produtos\n      Glicose\n```"
    ctx = SimpleNamespace(memory=memory, router=Router(code))
    result = asyncio.run(creative_tool.MindmapCreate().run({"topic": "Fotossíntese"}, ctx))
    assert result.ok and "2 ramos" in result.output
    html = open(result.meta["files"][0]).read()
    assert "mindmap" in html and "```" not in html and "mermaid" in html

    bad = asyncio.run(creative_tool.MindmapCreate().run({"topic": "x"}, SimpleNamespace(memory=memory, router=Router("nao sei"))))
    assert not bad.ok


def test_planner_includes_focus_deadlines_and_commitments(memory, tmp_path, monkeypatch):
    monkeypatch.setattr(creative_tool, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(creative_tool, "_events_between", lambda mem, s, e: {s.isoformat(): ["10:00 Aula"]})
    monday = date.today() - timedelta(days=date.today().weekday())
    memory.focus.set_day(monday.isoformat(), ["Edital Thiel"])
    memory.radar.add_opportunity("Falling Walls", deadline=(monday + timedelta(days=2)).isoformat())
    memory.commitments.add("Mandar email Renato")
    result = creative_tool.PlannerCreate().run({"kind": "semana"}, SimpleNamespace(memory=memory))
    html = open(result.meta["files"][0]).read()
    for expected in ("Edital Thiel", "Prazo: Falling Walls", "10:00 Aula", "Mandar email Renato", "Domingo"):
        assert expected in html


def test_image_reports_quota(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(creative_tool.httpx, "post", lambda *a, **k: SimpleNamespace(json=lambda: {"error": {"code": 429}}))
    result = creative_tool.ImageGenerate().run({"prompt": "um gato"}, None)
    assert not result.ok and "faturamento" in result.error


def test_telegram_study_session_and_files(monkeypatch, memory, tmp_path):
    import cortex.integrations.telegram as tg
    from tests.test_focus_and_telegram import FakeTelegram

    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    memory.settings.set("telegram.chat_id", "7")
    memory.sessions = SimpleNamespace(create=lambda title: "s", get=lambda sid: sid)
    memory.flashcards.add("SAT", "What is 3x3?", "9")

    file = tmp_path / "planner.html"
    file.write_text("x")

    class Loop:
        router = None

        async def run_turn(self, sid, text):
            return SimpleNamespace(final_text="Planner pronto", dry_runs_pending=[], tool_calls=[{"files": [str(file)]}])

    bot = tg.TelegramBot("t", memory, Loop())
    fake = FakeTelegram()
    bot._call = fake
    sent_files = []

    async def send_file(chat, path):
        sent_files.append(path)

    bot.send_file = send_file
    msg = lambda text: {"chat": {"id": 7}, "text": text}

    asyncio.run(bot._handle(msg("/estudar")))
    assert "What is 3x3?" in fake.sent[-1][1]
    asyncio.run(bot._handle(msg("acho que 9")))
    assert "Resposta:\n9" in fake.sent[-1][1]
    asyncio.run(bot._handle(msg("talvez")))
    assert "Escolha 1, 2, 3 ou 4" in fake.sent[-1][1]
    asyncio.run(bot._handle(msg("3 bom")))
    assert "Nada para revisar" in fake.sent[-1][1] and memory.settings.get("telegram.mode") is None
    assert memory.flashcards.decks(date.today())[0]["due"] == 0

    asyncio.run(bot._handle(msg("gera o planner da semana")))
    assert fake.sent[-1][1] == "Planner pronto" and sent_files == [str(file)]


def test_spreadsheet_export_finance_with_summary_formulas(tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from cortex.memory.finance import FinanceRepo

    monkeypatch.setattr(creative_tool, "OUTPUT_ROOT", tmp_path)
    store = Store(tmp_path / "f.db")
    mem = SimpleNamespace(store=store, finance=FinanceRepo(store))
    mem.finance.add(35, "expense", description="almoco", category="alimentacao")
    mem.finance.add(1000, "income", description="bolsa", category="bolsa")
    result = asyncio.run(creative_tool.SpreadsheetCreate().run({"source": "financas"}, SimpleNamespace(memory=mem)))
    wb = load_workbook(result.meta["files"][0])
    assert wb.sheetnames == ["Financas", "Resumo"]
    assert wb["Financas"].max_row == 3 and wb["Financas"]["A1"].value == "Data"
    resumo = [[c.value for c in row] for row in wb["Resumo"].iter_rows()]
    assert resumo[-2][1].startswith("=SUM(") and resumo[-1][0] == "SALDO"
    store.close()


def test_spreadsheet_custom_from_llm(tmp_path, monkeypatch, memory):
    from openpyxl import load_workbook

    monkeypatch.setattr(creative_tool, "OUTPUT_ROOT", tmp_path)
    spec = '{"title": "Estudos ENEM", "columns": ["Materia", "Horas"], "rows": [["Mat", 5], ["Fis", 3], ["Total", "=SUM(B2:B3)"]], "notes": "preencha toda semana"}'
    ctx = SimpleNamespace(memory=memory, router=Router(spec))
    result = asyncio.run(creative_tool.SpreadsheetCreate().run({"source": "custom", "description": "estudos"}, ctx))
    wb = load_workbook(result.meta["files"][0])
    assert wb.sheetnames == ["Estudos ENEM", "Como usar"]
    assert wb["Estudos ENEM"]["B4"].value == "=SUM(B2:B3)" and wb["Estudos ENEM"]["B2"].value == 5

    assert not asyncio.run(creative_tool.SpreadsheetCreate().run({"source": "custom"}, ctx)).ok
