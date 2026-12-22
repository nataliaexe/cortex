import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from cortex.memory.contacts import ContactsRepo
from cortex.memory.flashcards import FlashcardsRepo
from cortex.memory.focus import FocusRepo, parse_tasks
from cortex.memory.inbox import InboxRepo
from cortex.memory.settings import SettingsRepo
from cortex.memory.store import Store

TZ = ZoneInfo("America/Sao_Paulo")


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "focus.db")
    sessions = {}

    def create(title):
        sessions[title] = title
        return title

    yield SimpleNamespace(
        store=store,
        focus=FocusRepo(store),
        contacts=ContactsRepo(store),
        settings=SettingsRepo(store),
        inbox=InboxRepo(store),
        flashcards=FlashcardsRepo(store),
        sessions=SimpleNamespace(create=create, get=sessions.get),
    )
    store.close()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1. estudar fisica\n2) mandar email pro Renato\n3 - treinar pitch", ["estudar fisica", "mandar email pro Renato", "treinar pitch"]),
        ("a; b; c; d", ["a", "b", "c"]),
        ("revisar edital, ligar CNPEM", ["revisar edital", "ligar CNPEM"]),
        ("- so uma coisa", ["so uma coisa"]),
    ],
)
def test_parse_tasks(text, expected):
    assert parse_tasks(text) == expected


def test_focus_repo_replace_and_mark_done(memory):
    memory.focus.set_day("2026-12-18", ["a", "b"])
    tasks = memory.focus.set_day("2026-12-18", ["x", "y", "z", "w"])
    assert [t["title"] for t in tasks] == ["x", "y", "z"]
    assert memory.focus.mark_done("2026-12-18", 2)
    assert not memory.focus.mark_done("2026-12-18", 9)
    assert [bool(t["done_at"]) for t in memory.focus.list_day("2026-12-18")] == [False, True, False]


def test_focus_guardian_morning_and_evening_fire_once(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *a, **k: notices.append(a))
    service = SchedulerService(memory, sound_enabled=False)
    memory.focus.set_day("2026-12-18", ["edital Thiel", "follow-up Leila"])

    morning = datetime(2026, 12, 18, 8, 30, tzinfo=TZ)
    service._run_focus_guardian(morning)
    service._run_focus_guardian(morning)
    assert len(notices) == 1 and "edital Thiel" in notices[0][1]

    # notebook ligado so a tarde: nao manda a cobranca da manha atrasada
    service._run_focus_guardian(datetime(2026, 12, 19, 15, 0, tzinfo=TZ))
    assert len(notices) == 1

    memory.focus.mark_done("2026-12-18", 1)
    service._run_focus_guardian(datetime(2026, 12, 18, 21, 10, tzinfo=TZ))
    assert len(notices) == 2 and "1/2 feitas" in notices[1][1]


class FakeTelegram:
    """Substitui as chamadas HTTP do bot."""

    def __init__(self):
        self.sent = []

    async def __call__(self, method, **params):
        if method == "sendMessage":
            self.sent.append((params["chat_id"], params["text"]))
        return {}


def make_bot(monkeypatch, memory, cortex_reply="resposta do loop"):
    import cortex.integrations.telegram as tg

    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(tg, "_desktop_notify", lambda *a: None)

    class Loop:
        def __init__(self):
            self.inputs = []
            self.tool_calls = []
            self.router = None

        async def run_turn(self, session_id, text):
            self.inputs.append(text)
            return SimpleNamespace(final_text=cortex_reply, dry_runs_pending=[], tool_calls=self.tool_calls)

    bot = tg.TelegramBot("token", memory, Loop())
    fake = FakeTelegram()
    bot._call = fake
    return bot, fake


def msg(chat_id, text):
    return {"chat": {"id": chat_id}, "text": text}


def test_telegram_requires_pairing_code_and_ignores_other_chats(monkeypatch, memory):
    bot, fake = make_bot(monkeypatch, memory)

    asyncio.run(bot._handle(msg(111, "oi")))
    assert bot.chat_id is None
    code = bot._pairing_codes[111]

    asyncio.run(bot._handle(msg(111, "000000" if code != "000000" else "111111")))
    assert bot.chat_id is None

    asyncio.run(bot._handle(msg(111, bot._pairing_codes[111])))
    assert bot.chat_id == 111

    asyncio.run(bot._handle(msg(999, "me mostra minhas financas")))
    assert all(chat == 111 for chat, _ in fake.sent)
    assert bot.cortex_loop.inputs == []


def test_telegram_pairing_locks_out_after_failures(monkeypatch, memory):
    bot, fake = make_bot(monkeypatch, memory)
    for _ in range(10):
        asyncio.run(bot._handle(msg(5, "123")))
    sent_before = len(fake.sent)
    asyncio.run(bot._handle(msg(5, "123")))
    assert len(fake.sent) == sent_before


def test_telegram_routes_commands_focus_answer_and_free_text(monkeypatch, memory):
    bot, fake = make_bot(monkeypatch, memory)
    memory.settings.set("telegram.chat_id", "42")

    asyncio.run(bot._handle(msg(42, "/i ler newsletter da Founders Inc")))
    assert memory.inbox.list()[0]["content"] == "ler newsletter da Founders Inc"

    memory.settings.set("telegram.awaiting_focus_day", "2026-12-19")
    asyncio.run(bot._handle(msg(42, "1. edital\n2. pitch\n3. SAT")))
    assert [t["title"] for t in memory.focus.list_day("2026-12-19")] == ["edital", "pitch", "SAT"]
    assert memory.settings.get("telegram.awaiting_focus_day") is None

    asyncio.run(bot._handle(msg(42, "quanto gastei esse mes?")))
    assert bot.cortex_loop.inputs == ["quanto gastei esse mes?"]
    assert fake.sent[-1] == (42, "resposta do loop")


def test_gmail_body_prefers_plain_and_converts_html():
    import base64
    from cortex.tools.gmail import extract_body

    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")
    html_only = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": enc(
            "<p>Inscricoes ate <b>15/01</b></p><a href=\"https://x.test/edital\">edital</a><style>p{}</style>"
        )}},
    ]}
    text = extract_body(html_only)
    assert "Inscricoes ate 15/01" in text and "edital (https://x.test/edital)" in text and "p{}" not in text

    both = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": enc("versao texto")}},
        {"mimeType": "text/html", "body": {"data": enc("<p>versao html</p>")}},
    ]}
    assert extract_body(both) == "versao texto"


def test_gmail_searches_all_accounts_and_reads_by_id(monkeypatch, tmp_path):
    from cortex.tools import gmail

    monkeypatch.setattr(gmail, "TOKENS_DIR", tmp_path)
    for account in ("pessoal@gmail.com", "trabalho@gmail.com", "quebrada@gmail.com"):
        (tmp_path / f"{account}.json").write_text("{}")

    inboxes = {
        "pessoal@gmail.com": {"m1": "Edital Thiel aberto"},
        "trabalho@gmail.com": {"m2": "Reuniao CNPEM"},
    }

    class Call:
        def __init__(self, value):
            self.value = value

        def execute(self):
            if isinstance(self.value, Exception):
                raise self.value
            return self.value

    def fake_service(account):
        if account not in inboxes:
            raise RuntimeError("token revogado")
        box = inboxes[account]

        def get(userId, id, **kw):
            if id not in box:
                return Call(RuntimeError("404"))
            headers = [{"name": "Subject", "value": box[id]}, {"name": "From", "value": "x"}]
            return Call({"id": id, "snippet": "", "payload": {"headers": headers, "mimeType": "text/plain"}})

        messages = SimpleNamespace(
            list=lambda **kw: Call({"messages": [{"id": i} for i in box]}),
            get=get,
        )
        return SimpleNamespace(users=lambda: SimpleNamespace(messages=lambda: messages))

    monkeypatch.setattr(gmail, "_service", fake_service)

    result = gmail.EmailSearch().run({"query": "is:unread"}, None)
    assert result.ok and result.meta["count"] == 2
    assert "## pessoal@gmail.com" in result.output and "Reuniao CNPEM" in result.output
    assert "quebrada@gmail.com: RuntimeError" in result.output

    only = gmail.EmailSearch().run({"account": "trabalho@gmail.com"}, None)
    assert "Edital Thiel" not in only.output

    read = gmail.EmailRead().run({"id": "m2"}, None)
    assert read.ok and "conta: trabalho@gmail.com" in read.output

    assert not gmail.EmailSearch().run({"account": "outra@gmail.com"}, None).ok
    assert gmail.EmailRead().run({"id": "m1", "account": "CONTA_DO_EMAIL"}, None).ok
