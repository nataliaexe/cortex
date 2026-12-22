from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.finance import FinanceRepo
from cortex.memory.ideas import IdeasRepo
from cortex.memory.focus import FocusRepo
from cortex.memory.inbox import InboxRepo
from cortex.memory.learning import LearningRepo
from cortex.memory.persistent_alarms import PersistentAlarmsRepo
from cortex.memory.settings import SettingsRepo
from cortex.memory.store import Store
from cortex.memory.sync import SyncLogRepo
from cortex.memory.time_blocks import TimeBlocksRepo
from cortex.tools.base import ToolContext


@pytest.fixture
def memory(tmp_path):
    store = Store(tmp_path / "tools.db")
    result = SimpleNamespace(
        store=store,
        inbox=InboxRepo(store),
        commitments=CommitmentsRepo(store),
        finance=FinanceRepo(store),
        ideas=IdeasRepo(store),
        learning=LearningRepo(store),
        persistent_alarms=PersistentAlarmsRepo(store),
        sync_log=SyncLogRepo(store),
        time_blocks=TimeBlocksRepo(store),
        focus=FocusRepo(store),
        settings=SettingsRepo(store),
    )
    yield result
    store.close()


def make_context(memory, roots):
    return ToolContext(
        session_id="test-session",
        memory=memory,
        config=SimpleNamespace(
            tools=SimpleNamespace(
                files=SimpleNamespace(allowed_roots=[str(roots)], max_read_bytes=5),
                shell=SimpleNamespace(
                    forbid_shell_meta=True,
                    allowlist_argv0=["echo"],
                    timeout_seconds=2,
                ),
            )
        ),
    )


def test_file_tools_read_write_list_delete_and_enforce_root(tmp_path, memory):
    from cortex.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool

    ctx = make_context(memory, tmp_path)
    target = tmp_path / "notes" / "sample.txt"

    written = WriteFileTool().run({"path": str(target), "content": "abcdef"}, ctx)
    assert written.ok
    assert target.read_text() == "abcdef"
    assert ReadFileTool().run({"path": str(target), "max_bytes": 3}, ctx).output == "abc"
    assert ReadFileTool().run({"path": str(target)}, ctx).meta["truncated"]
    assert "notes/" in ListFilesTool().run({"path": str(tmp_path)}, ctx).output

    denied = ReadFileTool().run({"path": "/etc/passwd"}, ctx)
    assert not denied.ok
    assert "fora das raizes" in denied.error

    assert DeleteFileTool().run({"path": str(target)}, ctx).ok
    assert not target.exists()


def test_shell_tool_blocks_meta_characters_and_runs_allowlisted_argv(monkeypatch, memory, tmp_path):
    import cortex.tools.shell as shell_module
    from cortex.tools.shell import ShellRunTool

    ctx = make_context(memory, tmp_path)
    tool = ShellRunTool()
    blocked = tool.run({"argv": ["echo", "one;two"]}, ctx)
    assert not blocked.ok
    assert "meta-caractere" in blocked.error

    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(shell_module.subprocess, "run", fake_run)
    result = tool.run({"argv": ["echo", "safe"]}, ctx)
    assert result.ok
    assert result.output == "ok"
    assert calls[0][1]["shell"] is False


def test_timer_reminder_and_note_tools_lifecycle(memory):
    from cortex.tools.time import (
        NoteAddTool,
        NoteDeleteTool,
        NoteListTool,
        NoteSearchTool,
        ReminderCancelTool,
        ReminderListTool,
        ReminderSetTool,
        TimerCancelTool,
        TimerListTool,
        TimerSetTool,
    )

    ctx = ToolContext(session_id="test-session", memory=memory, config=None)
    timer = TimerSetTool().run({"when": "2h", "label": "stretch"}, ctx)
    assert timer.ok
    timer_id = timer.meta["timer_id"]
    assert "stretch" in TimerListTool().run({}, ctx).output
    assert TimerCancelTool().run({"timer_id": timer_id[:8]}, ctx).ok

    reminder = ReminderSetTool().run({"title": "call", "when": "3h"}, ctx)
    assert reminder.ok
    reminder_id = reminder.meta["reminder_id"]
    assert "call" in ReminderListTool().run({}, ctx).output
    assert ReminderCancelTool().run({"reminder_id": reminder_id[:8]}, ctx).ok

    note = NoteAddTool().run({"title": "test", "content": "regression note", "tags": ["suite"]}, ctx)
    assert note.ok
    note_id = note.meta["note_id"]
    assert "test" in NoteListTool().run({"tag": "suite"}, ctx).output
    assert "regression note" in NoteSearchTool().run({"query": "regression"}, ctx).output
    assert NoteDeleteTool().run({"note_id": note_id[:8]}, ctx).ok


def test_calendar_tools_add_list_find_free_and_delete(memory):
    from cortex.tools.calendar import CalendarAddTool, CalendarDeleteTool, CalendarFreeTool, CalendarListTool

    ctx = ToolContext(session_id="test-session", memory=memory, config=None)
    event = CalendarAddTool().run(
        {"title": "Planning", "start": "amanha 14:00", "end": "amanha 15:00"},
        ctx,
    )
    assert event.ok
    event_id = event.meta["event_id"]
    assert "Planning" in CalendarListTool().run({"range": "amanha"}, ctx).output
    free = CalendarFreeTool().run({"range": "amanha", "duration": 30}, ctx)
    assert free.ok
    assert CalendarDeleteTool().run({"event_id": event_id[:8]}, ctx).ok


def test_system_tools_use_wrapped_platform_commands(monkeypatch, memory, tmp_path):
    import cortex.tools.system as system_module
    from cortex.tools.system import (
        ActiveWindowTool,
        BrightnessTool,
        ClipboardTool,
        FocusWindowTool,
        LaunchAppTool,
        ListWindowsTool,
        NotifyTool,
        OpenTool,
        PressKeyTool,
        ScreenshotTool,
        TimeNowTool,
        TypeTextTool,
        VolumeTool,
        WaitTool,
    )

    ctx = ToolContext(session_id="test-session", memory=memory, config=None)
    commands = []

    def fake_run(argv, timeout=10):
        commands.append(argv)
        if argv[0] == "pactl" and argv[1] == "get-sink-volume":
            return 0, "Volume: 55%", ""
        if argv[:2] == ["brightnessctl", "get"]:
            return 0, "50", ""
        if argv[:2] == ["brightnessctl", "max"]:
            return 0, "100", ""
        if argv[:2] == ["xdotool", "search"]:
            return 0, "123\n", ""
        if argv[1:3] == ["getactivewindow", "getwindowname"]:
            return 0, "Firefox", ""
        if argv[1:2] == ["getactivewindow"]:
            return 0, "123", ""
        if argv[1:2] == ["getwindowname"]:
            return 0, "Firefox", ""
        return 0, "ok", ""

    monkeypatch.setattr(system_module, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(system_module, "_run", fake_run)
    monkeypatch.setattr(system_module._time, "sleep", lambda seconds: None)
    monkeypatch.setattr(system_module.subprocess, "run", lambda argv, **kwargs: SimpleNamespace(
        returncode=0,
        stdout="Firefox" if "getwindowname" in argv else "123\n",
        stderr="",
    ))
    monkeypatch.setattr(system_module.subprocess, "Popen", lambda argv, **kwargs: None)
    monkeypatch.setattr(system_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(system_module.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("DISPLAY", ":99")

    assert "55%" in VolumeTool().run({"action": "get"}, ctx).output
    assert VolumeTool().run({"action": "set", "level": 35}, ctx).ok
    assert "50%" in BrightnessTool().run({"action": "get"}, ctx).output
    assert BrightnessTool().run({"action": "up"}, ctx).ok
    assert NotifyTool().run({"title": "test"}, ctx).ok
    assert OpenTool().run({"target": "https://example.test"}, ctx).ok
    assert ClipboardTool().run({"action": "set", "text": "test"}, ctx).ok
    assert ScreenshotTool().run({"name": "test"}, ctx).ok
    assert TimeNowTool().run({}, ctx).meta["iso"]
    assert LaunchAppTool().run({"app": "firefox"}, ctx).ok
    assert TypeTextTool().run({"text": "safe"}, ctx).ok
    assert PressKeyTool().run({"key": "ctrl+s"}, ctx).ok
    assert WaitTool().run({"seconds": 0}, ctx).ok
    assert ActiveWindowTool().run({}, ctx).output == "Firefox"
    assert FocusWindowTool().run({"title": "Firefox"}, ctx).ok
    assert "Firefox" in ListWindowsTool().run({}, ctx).output
    assert commands


def test_research_tools_use_mocked_search_and_fetch(monkeypatch, memory):
    import cortex.tools.research as research_module
    from cortex.tools.research import ResearchDeepTool, ResearchFetchTool, ResearchWebTool

    ctx = ToolContext(session_id="test-session", memory=memory, config=None)
    hits = [
        {"title": "Result", "href": "https://example.test/page", "body": "Summary"},
        {"title": "Second", "href": "https://example.test/other", "body": "More"},
    ]
    calls = []
    monkeypatch.setattr(research_module, "_ddg_search", lambda query, **kwargs: calls.append(query) or hits)
    monkeypatch.setattr(research_module, "_fetch_url_sync", lambda url: "page content")

    web = ResearchWebTool().run({"query": "sample", "max_results": 2}, ctx)
    assert web.ok
    assert web.meta["count"] == 2

    fetched = ResearchFetchTool().run({"url": "https://example.test/page", "max_chars": 4}, ctx)
    assert fetched.ok
    assert fetched.meta["truncated"]

    deep = ResearchDeepTool().run({"query": "sample", "variants": 1, "fetch_top": 1}, ctx)
    assert deep.ok
    assert deep.meta["pages_fetched"] == 1
    assert len(calls) == 3


def test_browser_tools_use_mocked_page_operations(monkeypatch, memory, tmp_path):
    import time
    import cortex.tools.browser as browser_module
    from cortex.tools.browser import (
        BrowserOpenTool,
        BrowserSearchGoogleTool,
        BrowserScreenshotTool,
        YouTubePlayTool,
    )

    ctx = ToolContext(session_id="test-session", memory=memory, config=None)
    navigated = []
    monkeypatch.setattr(browser_module, "_browser_goto", navigated.append)
    monkeypatch.setattr(browser_module, "_browser_title", lambda: "Example")
    monkeypatch.setattr(browser_module, "_browser_text", lambda: "Readable page")
    monkeypatch.setattr(browser_module, "_browser_html", lambda: "<main>html</main>")
    monkeypatch.setattr(
        browser_module,
        "_browser_eval",
        lambda script: [{
            "title": "Search result",
            "url": "https://example.test/result",
            "snippet": "A snippet",
        }] if "querySelectorAll" in script else None,
    )
    monkeypatch.setattr(browser_module, "_browser_screenshot", lambda path: navigated.append(path))
    monkeypatch.setattr(browser_module, "_youtube_first_video_url", lambda query: "https://video.test/watch")
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    opened = BrowserOpenTool().run({"url": "https://example.test", "extract": "text"}, ctx)
    searched = BrowserSearchGoogleTool().run({"query": "sample"}, ctx)
    played = YouTubePlayTool().run({"query": "music"}, ctx)
    screenshot = BrowserScreenshotTool().run({"path": str(tmp_path / "page.png")}, ctx)

    assert opened.ok and "Readable page" in opened.output
    assert searched.ok and "Search result" in searched.output
    assert played.ok and played.meta["url"] == "https://video.test/watch"
    assert screenshot.ok
    assert navigated[0] == "https://example.test"


def test_scheduler_fires_due_timers_and_reminders_once(monkeypatch, memory):
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    now = datetime.now(timezone.utc)
    memory.store.execute(
        "INSERT INTO timers (id, label, fire_at, created_at) VALUES (?, ?, ?, ?)",
        ("timer-1", "stretch", (now - timedelta(minutes=1)).isoformat(), now.isoformat()),
    )
    memory.store.execute(
        "INSERT INTO reminders (id, title, description, fire_at, created_at) VALUES (?, ?, ?, ?, ?)",
        ("reminder-1", "call", "team", (now - timedelta(minutes=1)).isoformat(), now.isoformat()),
    )
    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *args, **kwargs: notices.append(args))
    monkeypatch.setattr(SchedulerService, "_run_scheduled_reviews", lambda self: None)
    monkeypatch.setattr(SchedulerService, "_run_radar", lambda self: None)

    service = SchedulerService(memory, sound_enabled=False)
    import asyncio
    asyncio.run(service._tick())
    asyncio.run(service._tick())

    assert memory.store.query_one("SELECT fired FROM timers WHERE id = 'timer-1'")["fired"] == 1
    assert memory.store.query_one("SELECT fired FROM reminders WHERE id = 'reminder-1'")["fired"] == 1
    assert len(notices) == 2


def test_scheduler_runs_daily_and_weekly_reviews_once(monkeypatch, memory):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import cortex.scheduler.service as scheduler_module
    from cortex.scheduler.service import SchedulerService

    notices = []
    monkeypatch.setattr(scheduler_module, "_notify", lambda *args, **kwargs: notices.append(args))
    service = SchedulerService(memory, sound_enabled=False)
    sunday_evening = datetime(2026, 11, 8, 21, 5, tzinfo=ZoneInfo("America/Sao_Paulo"))

    service._run_scheduled_reviews(sunday_evening)
    service._run_scheduled_reviews(sunday_evening)

    jobs = memory.store.query("SELECT job_name, status FROM scheduled_jobs ORDER BY job_name")
    assert [row["job_name"] for row in jobs] == ["day.briefing", "day.review", "focus.evening", "week.planning"]
    assert all(row["status"] == "completed" for row in jobs)
    assert len(notices) == 4


def test_sync_routes_push_pull_and_status(monkeypatch, memory):
    import asyncio
    import server.routes.sync as sync_module
    from server.routes.sync import SyncOperation, SyncPushRequest

    memory.close = lambda: None
    monkeypatch.setattr(sync_module, "get_memory", lambda: memory)
    monkeypatch.setattr(
        sync_module,
        "load_config",
        lambda: SimpleNamespace(app=SimpleNamespace(version="test")),
    )
    operation = SyncOperation(
        id="operation-1",
        op_type="create",
        table_name="inbox_items",
        payload={"content": "from mobile", "kind": "text"},
        created_at="2026-11-03T00:00:00+00:00",
    )

    pushed = asyncio.run(sync_module.sync_push(SyncPushRequest(operations=[operation])))
    assert pushed.accepted == ["operation-1"]
    assert pushed.rejected == []
    assert memory.inbox.list()[0]["content"] == "from mobile"

    pulled = asyncio.run(sync_module.sync_pull("1970-01-01T00:00:00+00:00"))
    assert len(pulled) == 1
    assert pulled[0].source == "mobile"
    status = asyncio.run(sync_module.sync_status())
    assert status.version == "test"
    assert status.tables_status["inbox_items"] != "never"


def test_persistent_alarm_routes_lifecycle(monkeypatch, memory):
    import asyncio
    import server.routes.persistent_alarms as alarm_routes

    monkeypatch.setattr(
        alarm_routes,
        "get_state",
        lambda: SimpleNamespace(memory=memory),
    )
    alarm_time = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

    created = asyncio.run(alarm_routes.create_persistent_alarm(alarm_time, label="wake"))
    assert created["label"] == "wake"
    alarm_id = created["id"]
    assert len(asyncio.run(alarm_routes.list_persistent_alarms())["alarms"]) == 1
    assert asyncio.run(alarm_routes.get_persistent_alarm(alarm_id))["label"] == "wake"
    assert asyncio.run(alarm_routes.complete_persistent_alarm(alarm_id))["status"] == "completed"
