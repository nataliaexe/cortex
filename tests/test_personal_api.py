import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace

import pytest

from cortex.memory.focus import FocusRepo
from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.finance import FinanceRepo
from cortex.memory.ideas import IdeasRepo
from cortex.memory.inbox import InboxRepo
from cortex.memory.learning import LearningRepo
from cortex.memory.persistent_alarms import PersistentAlarmsRepo
from cortex.memory.store import Store
from cortex.memory.sync import SyncLogRepo
from cortex.memory.time_blocks import TimeBlocksRepo


@pytest.fixture
def state(tmp_path):
    store = Store(tmp_path / "api.db")
    memory = SimpleNamespace(
        store=store,
        inbox=InboxRepo(store),
        commitments=CommitmentsRepo(store),
        finance=FinanceRepo(store),
        ideas=IdeasRepo(store),
        learning=LearningRepo(store),
        persistent_alarms=PersistentAlarmsRepo(store),
        focus=FocusRepo(store),
        sync_log=SyncLogRepo(store),
        time_blocks=TimeBlocksRepo(store),
    )
    yield SimpleNamespace(memory=memory)
    store.close()


def test_personal_api_covers_inbox_commitments_ideas_and_today(monkeypatch, state):
    import server.routes.personal as routes

    monkeypatch.setattr(routes, "get_state", lambda: state)
    item = asyncio.run(routes.create_inbox_item(routes.InboxCreate(content="capture")))
    assert item["content"] == "capture"
    assert len(asyncio.run(routes.list_inbox(status="pending"))) == 1
    archived = asyncio.run(routes.archive_inbox_item(item["id"]))
    assert archived["status"] == "archived"

    due = datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat() + "T23:59:00+00:00"
    commitment = asyncio.run(routes.create_commitment(routes.CommitmentCreate(title="Review", due_date=due)))
    assert commitment["title"] == "Review"
    assert len(asyncio.run(routes.list_commitments())) == 1
    assert asyncio.run(routes.complete_commitment(commitment["id"]))["status"] == "completed"

    second = state.memory.commitments.add("Optional")
    assert asyncio.run(routes.skip_commitment(second, routes.CommitmentSkip(reason="later")))["status"] == "skipped"

    idea = asyncio.run(routes.create_idea(routes.IdeaCreate(title="Seed idea")))
    assert idea["stage"] == "seed"
    updated = asyncio.run(routes.update_idea(idea["id"], routes.IdeaUpdate(stage="validating")))
    assert updated["stage"] == "validating"
    assert len(asyncio.run(routes.list_ideas(stage="validating"))) == 1

    dashboard = asyncio.run(routes.today())
    assert dashboard["date"] == datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    assert dashboard["pending_inbox_count"] == 0


def test_personal_api_covers_learning_and_finance(monkeypatch, state):
    import server.routes.personal as routes

    monkeypatch.setattr(routes, "get_state", lambda: state)
    plan = asyncio.run(
        routes.create_learning_plan(
            routes.LearningCreate(title="Python", total_minutes_planned=100)
        )
    )
    assert plan["title"] == "Python"
    milestone = asyncio.run(
        routes.create_learning_milestone(
            plan["id"], routes.MilestoneCreate(title="Tests", target_minutes=30)
        )
    )
    assert milestone["title"] == "Tests"
    assert len(asyncio.run(routes.list_learning_milestones(plan["id"]))) == 1
    progress = asyncio.run(routes.add_learning_progress(plan["id"], routes.LearningProgress(minutes=25)))
    assert progress["minutes_completed"] == 25
    assert len(asyncio.run(routes.list_learning_plans())) == 1

    transaction = asyncio.run(
        routes.create_transaction(
            routes.FinanceCreate(amount=20, kind="expense", category="food")
        )
    )
    assert transaction["amount"] == 20
    assert len(asyncio.run(routes.list_transactions(kind="expense"))) == 1
    summary = asyncio.run(routes.finance_summary())
    assert summary["total_expense"] == 20


def test_persistent_alarm_pending_route_is_not_captured_by_id(monkeypatch, state):
    from starlette.routing import Match
    import server.routes.persistent_alarms as routes

    monkeypatch.setattr(routes, "get_state", lambda: state)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/alarms/persistent/pending",
        "root_path": "",
        "headers": [],
        "query_string": b"",
        "server": ("test", 80),
        "client": ("test", 1),
        "scheme": "http",
    }
    matching = [route for route in routes.router.routes if route.matches(scope)[0] is Match.FULL]

    assert matching[0].endpoint is routes.get_pending_alarms


def test_focus_routes_set_toggle_and_validate(monkeypatch, state):
    import asyncio
    from fastapi import HTTPException
    import server.routes.personal as routes

    monkeypatch.setattr(routes, "get_state", lambda: state)

    tasks = asyncio.run(routes.set_focus("2026-12-18", routes.FocusSet(tasks=["a", "b"])))
    assert [t["title"] for t in tasks] == ["a", "b"]
    toggled = asyncio.run(routes.toggle_focus("2026-12-18", 2, routes.FocusToggle(done=True)))
    assert toggled[1]["done_at"]
    with pytest.raises(HTTPException):
        asyncio.run(routes.toggle_focus("2026-12-18", 7, routes.FocusToggle()))
    with pytest.raises(HTTPException):
        asyncio.run(routes.set_focus("amanha", routes.FocusSet(tasks=["x"])))
