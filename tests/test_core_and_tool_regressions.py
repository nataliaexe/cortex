import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.finance import FinanceRepo
from cortex.memory.ideas import IdeasRepo
from cortex.memory.inbox import InboxRepo
from cortex.memory.learning import LearningRepo
from cortex.memory.persistent_alarms import PersistentAlarmsRepo
from cortex.memory.store import Store
from cortex.memory.time_blocks import TimeBlocksRepo
from cortex.config import CortexConfig, LocalModelConfig, ModelsConfig, RouterConfig
from cortex.models.local import ChatMessage
from cortex.nucleus.critic import Critic
from cortex.nucleus.intent_splitter import IntentSplitter, _heuristic_split
from cortex.nucleus.loop import CortexLoop
from cortex.nucleus.modes import get_mode, list_modes
from cortex.nucleus.planner import Plan, PlanStep, Planner, _extract_json
from cortex.nucleus.rate_tracker import RateTracker
from cortex.nucleus.router import AllProvidersFailed, PrivacyGuard, RouteResult
from cortex.tools.base import ToolContext, ToolResult
from cortex.tools.registry import ToolRegistry


class FakeRouter:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def route(self, task, messages, **kwargs):
        self.calls.append((task, messages, kwargs))
        if self.error:
            raise self.error
        return self.result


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
        time_blocks=TimeBlocksRepo(store),
    )
    yield result
    store.close()


@pytest.fixture
def context(memory):
    return ToolContext(session_id="test-session", memory=memory, config=None)


def test_privacy_guard_matches_globs_and_regular_expressions():
    cfg = SimpleNamespace(
        never_send_patterns=["*.pem", "private-note"],
        never_send_regex=[r"\b\d{3}-\d{2}-\d{4}\b"],
    )
    guard = PrivacyGuard(cfg)

    assert guard.is_sensitive("read /tmp/key.pem")[0]
    assert guard.is_sensitive("private-note.txt")[0]
    assert guard.is_sensitive("id 123-45-6789")[0]
    assert guard.is_sensitive("ordinary request") == (False, None)


def test_rate_tracker_tracks_and_expires_cooldowns(monkeypatch):
    import cortex.nucleus.rate_tracker as module

    current = [100.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: current[0])
    tracker = RateTracker()
    tracker.mark_cooldown("groq", seconds=10)

    assert tracker.is_in_cooldown("groq")
    assert tracker.remaining("groq") == 10
    assert tracker.snapshot()["groq"]["hits"] == 1

    current[0] = 111.0
    assert not tracker.is_in_cooldown("groq")
    assert tracker.snapshot() == {}


def test_planner_extracts_json_and_deduplicates_steps():
    result = RouteResult(
        text=(
            'prefix {"goal":"notes","steps":['
            '{"description":"list","tool":"note.list","args":{}},'
            '{"description":"same","tool":"note.list","args":{}},'
            '{"description":"reply","tool":null,"args":{}}]} suffix'
        ),
        provider="fake",
        model="test",
        task="planning",
    )
    planner = Planner(FakeRouter(result=result))
    plan = asyncio.run(planner.plan("show notes"))

    assert plan.goal == "notes"
    assert [step.tool for step in plan.steps] == ["note.list", None]
    assert _extract_json("not json") is None
    assert Plan(goal="x", steps=[PlanStep(description="y")]).to_dict()["steps"][0]["done"] is False


def test_planner_uses_single_step_fallback_when_provider_fails():
    planner = Planner(FakeRouter(error=AllProvidersFailed("planning", [])))
    plan = asyncio.run(planner.plan("prepare plan"))

    assert plan.provider == "fallback"
    assert len(plan.steps) == 1
    assert plan.steps[0].description == "prepare plan"


def test_critic_fails_closed_when_router_is_unavailable():
    critic = Critic(FakeRouter(error=AllProvidersFailed("classification", [])))
    verdict = asyncio.run(critic.review("files.delete", {"path": "sample.txt"}))

    assert not verdict.approved
    assert "indisponivel" in verdict.reason


def test_intent_splitter_short_input_skips_router_and_fallback_splits():
    router = FakeRouter(error=AllProvidersFailed("classification", []))
    splitter = IntentSplitter(router)

    short = asyncio.run(splitter.split("hello"))
    assert short.tasks == ["hello"]
    assert router.calls == []

    text = "list the project files; read the README file"
    assert _heuristic_split(text) == ["list the project files", "read the README file"]
    result = asyncio.run(splitter.split(text))
    assert result.was_multi
    assert result.provider == "fallback"


def test_modes_and_task_classification():
    assert {mode.name for mode in list_modes()} == {"default", "english"}
    assert get_mode("unknown").name == "default"

    loop = object.__new__(CortexLoop)
    assert loop._classify_task("que horas sao?") == "tool_selection"
    assert loop._classify_task("pesquise sobre astronomia") == "research"
    assert loop._classify_task("corrija esse bug") == "code_generation"
    assert loop._classify_task("ola") == "chat"
    for text in (
        "adiciona na inbox: testar o cortex amanha",
        "gastei 50 reais no mercado",
        "anota essa ideia: app de voz",
        "como foi meu dia?",
        "me acorda com um alarme as 7h",
    ):
        assert loop._classify_task(text) == "tool_selection", text


def test_cortex_loop_records_single_turn_and_updates_memory():
    from cortex.nucleus.intent_splitter import SplitResult

    class Sessions:
        def __init__(self):
            self.messages_by_session = {}

        def add_message(self, session_id, role, content):
            self.messages_by_session.setdefault(session_id, []).append({"role": role, "content": content})

        def messages(self, session_id, limit):
            return self.messages_by_session.get(session_id, [])[-limit:]

    class Working:
        def __init__(self):
            self.state = {}

        def get(self, session_id):
            return self.state.get(session_id)

        def patch(self, session_id, values):
            self.state.setdefault(session_id, {}).update(values)

    class AsyncBus:
        async def publish(self, event):
            return None

    class Splitter:
        async def split(self, text):
            return SplitResult(tasks=[text], was_multi=False)

    class RouterStub:
        async def route(self, task, messages, **kwargs):
            return RouteResult(text="response", provider="local", model="test", task=task)

    class Episodic:
        def __init__(self):
            self.entries = []

        def add(self, **entry):
            self.entries.append(entry)

    class Events:
        def __init__(self):
            self.entries = []

        def append(self, event):
            self.entries.append(event)

    memory = SimpleNamespace(
        sessions=Sessions(),
        working=Working(),
        episodic=Episodic(),
        events=Events(),
        projects=SimpleNamespace(project_for_session=lambda session_id: None),
    )
    loop = object.__new__(CortexLoop)
    loop.cfg = SimpleNamespace(memory=SimpleNamespace(working_window_messages=20))
    loop.memory = memory
    loop.splitter = Splitter()
    loop.router = RouterStub()
    loop.bus = AsyncBus()

    result = asyncio.run(loop.run_turn("session-1", "hello"))

    assert result.final_text == "response"
    assert [message["role"] for message in memory.sessions.messages("session-1", 20)] == ["user", "assistant"]
    assert memory.working.get("session-1")["last_provider"] == "local"
    assert len(memory.episodic.entries) == 1
    assert [event.kind for event in memory.events.entries] == ["perception", "response"]


def test_router_falls_back_and_forces_local_for_sensitive_content(monkeypatch):
    class Client:
        cfg = SimpleNamespace(default_model="remote-model")

    class RegistryStub:
        _errors = {}

        def __init__(self):
            self.calls = []

        def remote(self, provider):
            return Client() if provider != "local" else None

        async def chat_with(self, provider, messages, **kwargs):
            self.calls.append(provider)
            if provider == "groq":
                raise RuntimeError("temporary failure")
            return "answer"

    from cortex.nucleus.router import Router

    monkeypatch.delenv("CORTEX_DISABLE_LOCAL", raising=False)
    registry = RegistryStub()
    cfg = CortexConfig(models=ModelsConfig(local=LocalModelConfig()))
    route_cfg = RouterConfig(tasks={"chat": ["groq", "gemini"]}, never_send_patterns=["*.key"])
    router = Router(cfg, registry, route_cfg)

    normal = asyncio.run(router.route("chat", [ChatMessage(role="user", content="hello")]))
    assert normal.provider == "gemini"
    assert registry.calls == ["groq", "gemini"]

    registry.calls.clear()
    sensitive = asyncio.run(router.route("chat", [ChatMessage(role="user", content="secret.key")]))
    assert sensitive.provider == "local"
    assert sensitive.forced_local_by_privacy
    assert registry.calls == ["local"]


def test_router_records_remote_token_usage_and_estimated_cost(tmp_path, monkeypatch):
    class RegistryStub:
        _errors = {}

        def remote(self, provider):
            return SimpleNamespace(
                cfg=SimpleNamespace(
                    default_model="remote-model",
                    cost_input_per_mtok=2.0,
                    cost_output_per_mtok=4.0,
                ),
                last_usage=SimpleNamespace(
                    prompt_tokens=5,
                    completion_tokens=10,
                    total_tokens=15,
                ),
            )

        async def chat_with(self, provider, messages, **kwargs):
            return "answer"

    from cortex.nucleus.router import Router

    monkeypatch.delenv("CORTEX_DISABLE_LOCAL", raising=False)
    store = Store(tmp_path / "usage.db")
    router = Router(
        CortexConfig(models=ModelsConfig(local=LocalModelConfig())),
        RegistryStub(),
        RouterConfig(tasks={"chat": ["groq"]}),
    )
    router.memory = SimpleNamespace(store=store)

    result = asyncio.run(router.route("chat", [ChatMessage(role="user", content="hello")]))
    row = store.query_one("SELECT * FROM usage WHERE provider = 'groq'")

    assert result.provider == "groq"
    assert row["total_tokens"] == 15
    assert row["cost_usd"] == pytest.approx(0.00005)
    store.close()


def test_vosk_model_is_lazy_and_whisper_failure_uses_fallback(monkeypatch):
    from cortex.voice.session import VoiceSession
    from cortex.voice.stt import STTEngine, TranscriptionResult
    import cortex.voice.whisper_client as whisper_module

    engine = STTEngine(language="pt")
    assert engine._models == {}
    assert engine._vosk_module is None

    class MissingWhisper:
        def __init__(self):
            raise whisper_module.WhisperUnavailable("offline")

    class Fallback:
        def transcribe_once(self, **kwargs):
            return TranscriptionResult("local text", "pt", 1.0)

    monkeypatch.setattr(whisper_module, "WhisperClient", MissingWhisper)
    session = VoiceSession(None, None, None, "test", allow_vosk_fallback=True)
    monkeypatch.setattr(session, "_new_vosk_engine", lambda: Fallback())

    result = session._transcribe_whisper_only()

    assert result.text == "local text"


def test_registry_rejects_duplicate_names():
    registry = ToolRegistry()
    tool = ToolResult(ok=True)

    class ExampleTool:
        name = "example"

    first = ExampleTool()
    registry.register(first)
    assert registry.get("example") is first
    with pytest.raises(ValueError):
        registry.register(ExampleTool())
    assert len(registry) == 1
    assert tool.to_dict()["ok"] is True


def test_personal_assistant_tools_use_context_memory(context):
    from cortex.tools.day import DayBriefing, DayReview, WeekPlanning
    from cortex.tools.finance_tool import FinanceAdd, FinanceReport
    from cortex.tools.idea_tool import IdeaAdd, IdeaLinkCodex, IdeaList, IdeaSearch, IdeaUpdateStage
    from cortex.tools.inbox_tool import InboxAdd, InboxList
    from cortex.tools.learning_tool import LearningAddMilestone, LearningCreate, LearningList, LearningProgress
    from cortex.tools.persistent_alarm import PersistentAlarmComplete, PersistentAlarmList, PersistentAlarmSet

    inbox_add = InboxAdd().run({"content": "capture item", "kind": "text"}, context)
    assert inbox_add.ok
    inbox_id = context.memory.inbox.list()[0]["id"]
    assert "capture item" in InboxList().run({}, context).output

    assert FinanceAdd().run({"amount": 42, "kind": "expense", "category": "food"}, context).ok
    assert "42.00" in FinanceReport().run({}, context).output

    assert LearningCreate().run({"title": "Python", "total_minutes": 120}, context).ok
    plan_id = context.memory.learning.list_plans()[0]["id"]
    assert LearningAddMilestone().run({"plan_id": plan_id, "title": "Tests"}, context).ok
    assert LearningProgress().run({"plan_id": plan_id, "minutes": 30}, context).ok
    assert "Python" in LearningList().run({}, context).output

    assert IdeaAdd().run({"title": "Voice notes", "description": "capture speech"}, context).ok
    idea_id = context.memory.ideas.list()[0]["id"]
    assert IdeaUpdateStage().run({"idea_id": idea_id, "stage": "validating"}, context).ok
    assert IdeaLinkCodex().run({"idea_id": idea_id, "codex_project_id": "project-a"}, context).ok
    assert "Voice notes" in IdeaList().run({}, context).output
    assert "Voice notes" in IdeaSearch().run({"query": "speech"}, context).output

    alarm_time = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert PersistentAlarmSet().run({"time": alarm_time, "label": "Wake up"}, context).ok
    alarm_id = context.memory.persistent_alarms.list()[0]["id"]
    assert "Wake up" in PersistentAlarmList().run({}, context).output
    assert PersistentAlarmComplete().run({"alarm_id": alarm_id}, context).ok

    assert "# Briefing" in DayBriefing().run({}, context).output
    assert "# Review" in DayReview().run({}, context).output
    assert "Planning Semanal" in WeekPlanning().run({}, context).output


def test_codex_mock_tools_are_read_only_and_include_requested_project(context):
    from cortex.tools.codex import CodexListProjects, CodexProjectStatus, CodexReadDaily

    assert CodexListProjects().run({}, context).ok
    status = CodexProjectStatus().run({"project_id": "sample"}, context)
    daily = CodexReadDaily().run({"project_id": "sample"}, context)
    assert "sample" in status.output
    assert "sample" in daily.output


def test_activity_tool_uses_requested_timeout(monkeypatch, context):
    import cortex.utils.activity as activity_module
    from cortex.tools.activity import CheckActivity

    received = []

    class FakeDetector:
        def check_all(self, timeout_seconds):
            received.append(timeout_seconds)
            return {"keyboard": True, "mouse": False}

    monkeypatch.setattr(activity_module, "ActivityDetector", FakeDetector)
    result = CheckActivity().run({"timeout_seconds": 12}, context)

    assert result.ok
    assert received == [12]
    assert "active: keyboard" in result.output
    assert "active" in result.output


def test_every_registered_tool_has_a_policy_rule():
    import yaml
    from pathlib import Path
    from cortex.tools.registry import register_defaults

    policy = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "policy.yaml").read_text())
    covered: set[str] = set()
    for rule in policy["rules"]:
        tool = (rule.get("match") or {}).get("tool")
        covered.update(tool if isinstance(tool, list) else [tool])
    missing = sorted(t.name for t in register_defaults().all() if t.name not in covered)
    assert not missing, f"tools sem regra no policy.yaml (caem no default deny): {missing}"


def test_files_write_policy_only_allows_cortex_arquivo():
    from pathlib import Path
    from cortex.governance.authorizer import Authorizer

    policy = Path(__file__).resolve().parent.parent / "config" / "policy.yaml"
    auth = Authorizer(store=None, policy_path=policy)
    decide = lambda path: auth.authorize("files.write", {"path": path, "content": "x"}).decision

    assert decide("/home/nana/cortex-arquivo/notas/hoje.md") == "allow"
    assert decide("/home/nana/cortex-arquivo-falso/x.md") == "dry_run"
    assert decide("/home/nana/cortex-arquivo/../.bashrc") == "dry_run"
    assert decide("/home/nana/Documentos/x.md") == "dry_run"
    assert auth.authorize("files.delete", {"path": "/home/nana/cortex-arquivo/x"}).decision == "dry_run"


def test_tomorrow_uses_local_date_late_at_night(monkeypatch):
    """22h em Sao Paulo ja e 01h UTC do dia seguinte: 'amanha' deve ser o dia seguinte LOCAL."""
    import time as _time
    from datetime import datetime, timezone

    import cortex.tools.calendar as cal
    import cortex.tools.time as tm

    monkeypatch.setenv("TZ", "America/Sao_Paulo")
    _time.tzset()
    try:
        late = datetime(2026, 12, 17, 22, 15).astimezone()  # 01:15 UTC de 18/12
        for mod in (cal, tm):
            monkeypatch.setattr(mod, "_local_now", lambda: late)
            monkeypatch.setattr(mod, "_utc_now", lambda: late.astimezone(timezone.utc))
        expected = datetime(2026, 12, 18, 13, 0, tzinfo=timezone.utc)  # 18/12 10:00 local
        assert tm._parse_absolute("amanha 10:00") == expected
        assert cal._parse_when("amanha 10h") == expected
    finally:
        monkeypatch.undo()
        _time.tzset()
