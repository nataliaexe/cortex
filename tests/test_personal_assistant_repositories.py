from datetime import datetime, timedelta, timezone
import json

import pytest

from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.finance import FinanceRepo
from cortex.memory.ideas import IdeasRepo
from cortex.memory.inbox import InboxRepo
from cortex.memory.learning import LearningRepo
from cortex.memory.episodic import EpisodicMemory
from cortex.memory.events_repo import EventsRepo
from cortex.memory.projects import ProjectAlreadyExists, ProjectsRepo
from cortex.memory.persistent_alarms import PersistentAlarmsRepo
from cortex.memory.semantic import SemanticMemory
from cortex.memory.sessions_repo import SessionsRepo
from cortex.memory.store import Store
from cortex.memory.sync import SyncLogRepo
from cortex.memory.time_blocks import TimeBlocksRepo
from cortex.memory.working import WorkingMemory
from cortex.utils.events import Event


@pytest.fixture
def store(tmp_path):
    db = Store(tmp_path / "test.db")
    yield db
    db.close()


def test_schema_creates_personal_assistant_tables(store):
    tables = {
        row["name"]
        for row in store.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {
        "inbox_items",
        "commitments",
        "time_blocks",
        "transactions",
        "learning_plans",
        "learning_milestones",
        "ideas",
        "sync_log",
        "persistent_alarms",
    } <= tables


def test_core_memory_repositories_round_trip_and_project_links(store):
    sessions = SessionsRepo(store)
    working = WorkingMemory(store)
    episodic = EpisodicMemory(store)
    semantic = SemanticMemory(store)
    events = EventsRepo(store)
    projects = ProjectsRepo(store)

    session_id = sessions.create("Regression", metadata={"kind": "test"})
    sessions.add_message(session_id, "user", "remember this")
    assert sessions.get(session_id)["metadata"] == {"kind": "test"}
    assert sessions.messages(session_id)[0]["content"] == "remember this"

    assert working.patch(session_id, {"topic": "memory"}) == {"topic": "memory"}
    assert working.patch(session_id, {"count": 1}) == {"topic": "memory", "count": 1}
    working.clear(session_id)
    assert working.get(session_id) == {}

    episode_id = episodic.add(session_id, "summary", "full content", tags=["test"])
    assert episodic.by_session(session_id)[0]["id"] == episode_id
    assert episodic.recent()[0]["summary"] == "summary"

    semantic.upsert("profile.language", "Portuguese", source="test")
    semantic.upsert("profile.language", "English", source="test", confidence=0.9)
    assert semantic.get("profile.language") == "English"
    assert semantic.search_prefix("profile.")[0]["confidence"] == 0.9
    assert semantic.delete("profile.language")

    event = Event(kind="perception", session_id=session_id, payload={"text": "hello"})
    events.append(event)
    assert events.by_session(session_id)[0]["payload"] == {"text": "hello"}
    assert events.recent()[0]["id"] == event.id

    project_id = projects.create("Test Project", metadata={"stack": "python"})
    assert projects.resolve("Test Project")["id"] == project_id
    with pytest.raises(ProjectAlreadyExists):
        projects.create("Test Project")
    projects.link_session(session_id, project_id)
    assert projects.project_for_session(session_id)["name"] == "Test Project"
    assert projects.sessions_for_project(project_id)[0]["id"] == session_id
    projects.update(project_id, description="updated")
    assert projects.get(project_id)["description"] == "updated"
    assert projects.delete(project_id)


def test_inbox_lifecycle_and_filters(store):
    repo = InboxRepo(store)
    item_id = repo.add("Review draft", kind="text", metadata={"source": "test"})

    assert repo.get(item_id)["status"] == "pending"
    assert len(repo.list(status="pending", kind="text")) == 1

    repo.classify(item_id, "task", project_id="p1", related_ideas=["i1"])
    item = repo.get(item_id)
    assert item["status"] == "processed"
    assert item["classification"] == "task"
    assert json.loads(item["related_ideas"]) == ["i1"]

    repo.archive(item_id)
    assert repo.list(status="archived")[0]["id"] == item_id
    repo.delete(item_id)
    assert repo.get(item_id) is None


def test_commitments_default_list_and_state_transitions(store):
    repo = CommitmentsRepo(store)
    first = repo.add("Prepare review", due_date="2020-01-01T00:00:00+00:00")
    second = repo.add("Send notes")

    assert {row["id"] for row in repo.list()} == {first, second}
    assert {row["id"] for row in repo.list(status="active")} == {first, second}
    assert [row["id"] for row in repo.get_overdue()] == [first]

    repo.complete(first)
    repo.skip(second, "No longer needed")
    assert repo.list(status="completed")[0]["id"] == first
    skipped = repo.list(status="skipped")[0]
    assert skipped["id"] == second
    assert skipped["skip_reason"] == "No longer needed"


def test_time_blocks_create_filter_and_day_lookup(store):
    repo = TimeBlocksRepo(store)
    block_id = repo.suggest(
        "Focus block",
        scheduled_at="2026-11-03T10:00:00+00:00",
        duration_minutes=45,
    )
    assert repo.list(status="suggested")[0]["id"] == block_id
    assert repo.get_for_day("2026-11-03")[0]["duration_minutes"] == 45

    repo.accept(block_id)
    repo.complete(block_id)
    assert repo.list(status="completed")[0]["id"] == block_id


def test_finance_summary_filters_month_and_category(store):
    repo = FinanceRepo(store)
    repo.add(100, "income", category="salary", occurred_at="2026-11-01T10:00:00+00:00")
    repo.add(25, "expense", category="food", occurred_at="2026-11-02T10:00:00+00:00")
    repo.add(30, "expense", category="food", occurred_at="2026-10-02T10:00:00+00:00")

    summary = repo.get_summary("2026-11")
    assert summary["total_income"] == 100
    assert summary["total_expense"] == 25
    assert summary["by_category"] == {"salary": 100, "food": 25}
    assert len(repo.list(kind="expense", category="food")) == 2


def test_learning_plan_and_milestone_progress(store):
    repo = LearningRepo(store)
    plan_id = repo.create_plan("Rust", objective="Build an app", total_minutes_planned=300)
    milestone_id = repo.add_milestone(plan_id, "Ownership", target_minutes=60)

    repo.start_plan(plan_id)
    repo.add_minutes(plan_id, 35)
    repo.complete_milestone(milestone_id, 60)

    plan = repo.get_plan(plan_id)
    assert plan["current_stage"] == "in_progress"
    assert plan["minutes_completed"] == 35
    assert repo.get_milestones(plan_id)[0]["completed_minutes"] == 60
    assert repo.list_plans(status="in_progress")[0]["id"] == plan_id


def test_ideas_search_stage_and_codex_link(store):
    repo = IdeasRepo(store)
    idea_id = repo.add("Voice capture", description="Fast inbox from speech")
    repo.update_stage(idea_id, "validating")
    repo.link_to_codex(idea_id, "project-1")

    assert repo.search_by_text("speech")[0]["id"] == idea_id
    assert repo.list(stage="validating", codex_project_id="project-1")[0]["id"] == idea_id


def test_sync_log_returns_changes_after_cursor(store):
    repo = SyncLogRepo(store)
    repo.log_operation("create", "inbox_items", {"content": "one"}, source="mobile")
    latest = repo.get_latest_timestamp()
    repo.log_operation("update", "ideas", {"title": "two"})

    changes = repo.get_changes_since(latest)
    assert len(changes) == 1
    assert changes[0]["table_name"] == "ideas"
    assert json.loads(changes[0]["payload"]) == {"title": "two"}
    assert repo.get_changes_since("1970-01-01T00:00:00+00:00", "inbox_items")[0]["source"] == "mobile"


def test_persistent_alarm_attempts_due_and_completion(store):
    repo = PersistentAlarmsRepo(store)
    past = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    alarm_id = repo.add(past, label="Take break", max_attempts=3, interval_seconds=30)

    assert repo.get_pending()[0]["id"] == alarm_id
    assert repo.increment_attempts(alarm_id) == 1
    assert repo.get(alarm_id)["attempts"] == 1
    repo.complete(alarm_id)
    assert repo.get_pending() == []


def test_default_tool_registry_exposes_unique_tools_and_contracts():
    from cortex.tools.registry import register_defaults

    registry = register_defaults()
    names = registry.names()
    assert len(names) >= 60
    assert len(names) == len(set(names))
    assert {
        "inbox.add",
        "day.briefing",
        "finance.add",
        "learning.create",
        "idea.add",
        "alarm.persistent_set",
    } <= set(names)

    for tool in registry:
        assert isinstance(tool.schema, dict), tool.name
        assert callable(tool.run), tool.name
        if tool.destructive:
            assert callable(tool.preview), tool.name
