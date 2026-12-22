"""Armazenamento SQLite unico do Cortex.

Uma so base. Todas as tabelas. WAL para concorrencia leitura/escrita.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from cortex.utils.logging import get_logger

log = get_logger(__name__)

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    session_id TEXT NOT NULL,
    model_used TEXT,
    policy_decision TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_session_ts ON events(session_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_kind_ts ON events(kind, ts);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    title TEXT,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_session_created
    ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS episodic (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    summary TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT,
    importance REAL DEFAULT 0.5,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_episodic_ts ON episodic(ts DESC);

CREATE TABLE IF NOT EXISTS semantic (
    id TEXT PRIMARY KEY,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT,
    confidence REAL DEFAULT 0.7,
    updated_at TEXT NOT NULL,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_semantic_key ON semantic(key);

CREATE TABLE IF NOT EXISTS working (
    session_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    tool TEXT NOT NULL,
    args TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT,
    result TEXT,
    session_id TEXT,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_tool ON audit(tool);

CREATE TABLE IF NOT EXISTS embeddings (
    id TEXT PRIMARY KEY,
    ref_kind TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_embeddings_ref ON embeddings(ref_kind, ref_id);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS project_sources (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    title TEXT,
    summary TEXT,
    content TEXT,
    indexed_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_sources_project ON project_sources(project_id);
CREATE INDEX IF NOT EXISTS idx_sources_kind ON project_sources(kind);

CREATE TABLE IF NOT EXISTS project_sessions (
    session_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    linked_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_proj_sessions ON project_sessions(project_id);

CREATE TABLE IF NOT EXISTS timers (
    id TEXT PRIMARY KEY,
    label TEXT,
    fire_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    fired INTEGER DEFAULT 0,
    cancelled INTEGER DEFAULT 0,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_timers_fire ON timers(fire_at, fired, cancelled);

CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    fire_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    fired INTEGER DEFAULT 0,
    cancelled INTEGER DEFAULT 0,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_reminders_fire ON reminders(fire_at, fired, cancelled);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    job_key TEXT PRIMARY KEY,
    job_name TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    executed_at TEXT,
    output TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    title TEXT,
    content TEXT NOT NULL,
    tags TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_notes_project ON notes(project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS calendar_events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    location TEXT,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    all_day INTEGER DEFAULT 0,
    source TEXT DEFAULT 'local',
    external_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    project_id TEXT,
    recurrence TEXT DEFAULT 'none',
    recurrence_days TEXT,
    recurrence_until TEXT,
    parent_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_calendar_start ON calendar_events(start_at);
CREATE INDEX IF NOT EXISTS idx_calendar_external ON calendar_events(source, external_id);

CREATE TABLE IF NOT EXISTS usage (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    task TEXT,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0.0,
    session_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage(ts DESC);
CREATE INDEX IF NOT EXISTS idx_usage_provider ON usage(provider, ts DESC);

CREATE TABLE IF NOT EXISTS inbox_items (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    classification TEXT,
    project_id TEXT,
    related_ideas TEXT,
    created_at TEXT NOT NULL,
    processed_at TEXT,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS idx_inbox_status ON inbox_items(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_inbox_kind ON inbox_items(kind, created_at DESC);

CREATE TABLE IF NOT EXISTS commitments (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    due_date TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    skipped_at TEXT,
    skip_reason TEXT,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_commitments_status ON commitments(status, due_date);
CREATE INDEX IF NOT EXISTS idx_commitments_due ON commitments(due_date);

CREATE TABLE IF NOT EXISTS time_blocks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    scheduled_at TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL,
    status TEXT DEFAULT 'suggested',
    accepted_at TEXT,
    completed_at TEXT,
    project_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_time_blocks_scheduled ON time_blocks(scheduled_at, status);

CREATE TABLE IF NOT EXISTS transactions (
    id TEXT PRIMARY KEY,
    amount REAL NOT NULL,
    kind TEXT NOT NULL,
    category TEXT,
    description TEXT,
    occurred_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_transactions_kind ON transactions(kind, category);

CREATE TABLE IF NOT EXISTS learning_plans (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    objective TEXT,
    current_stage TEXT DEFAULT 'not_started',
    total_minutes_planned INTEGER,
    minutes_completed INTEGER DEFAULT 0,
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_status ON learning_plans(current_stage);

CREATE TABLE IF NOT EXISTS learning_milestones (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    target_minutes INTEGER,
    completed_minutes INTEGER DEFAULT 0,
    status TEXT DEFAULT 'pending',
    due_date TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (plan_id) REFERENCES learning_plans(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_milestones_plan ON learning_milestones(plan_id, status);

CREATE TABLE IF NOT EXISTS ideas (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    stage TEXT DEFAULT 'seed',
    links TEXT,
    codex_project_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS idx_ideas_stage ON ideas(stage, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_ideas_codex ON ideas(codex_project_id);

CREATE TABLE IF NOT EXISTS sync_log (
    id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL,
    table_name TEXT NOT NULL,
    payload TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sync_log_time ON sync_log(applied_at DESC);
CREATE INDEX IF NOT EXISTS idx_sync_log_table ON sync_log(table_name, applied_at DESC);

CREATE TABLE IF NOT EXISTS persistent_alarms (
    id TEXT PRIMARY KEY,
    time TEXT NOT NULL,
    label TEXT,
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 15,
    interval_seconds INTEGER DEFAULT 60,
    completed_at TEXT,
    skipped_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_persistent_alarms_time ON persistent_alarms(time, completed_at);

CREATE TABLE IF NOT EXISTS focus_tasks (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    done_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_focus_tasks_day ON focus_tasks(day, position);

CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    organization TEXT,
    context TEXT,
    notes TEXT,
    email TEXT,
    follow_up_days INTEGER NOT NULL DEFAULT 7,
    awaiting_reply_since TEXT,
    next_step TEXT,
    next_step_due TEXT,
    last_contact_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);

CREATE TABLE IF NOT EXISTS contact_interactions (
    id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    occurred_at TEXT NOT NULL,
    direction TEXT NOT NULL,
    channel TEXT,
    summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contact_interactions ON contact_interactions(contact_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS radar_watches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    last_hash TEXT,
    last_text TEXT,
    last_checked_at TEXT,
    last_changed_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    organization TEXT,
    url TEXT,
    deadline TEXT,
    offer TEXT,
    requirements TEXT,
    notes TEXT,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_opportunities_deadline ON opportunities(status, deadline);

CREATE TABLE IF NOT EXISTS answer_snippets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT,
    language TEXT NOT NULL DEFAULT 'pt',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_drafts (
    id TEXT PRIMARY KEY,
    program TEXT NOT NULL,
    opportunity_id TEXT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_application_drafts_program ON application_drafts(program, created_at DESC);

CREATE TABLE IF NOT EXISTS lab_entries (
    id TEXT PRIMARY KEY,
    project TEXT NOT NULL,
    tested TEXT NOT NULL,
    result TEXT,
    next_step TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lab_entries ON lab_entries(project, created_at DESC);

CREATE TABLE IF NOT EXISTS flashcards (
    id TEXT PRIMARY KEY,
    deck TEXT NOT NULL,
    front TEXT NOT NULL,
    back TEXT NOT NULL,
    topic TEXT,
    ease REAL NOT NULL DEFAULT 2.5,
    interval_days INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    due_date TEXT NOT NULL,
    last_reviewed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_flashcards_due ON flashcards(deck, due_date);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class Store:
    """Wrapper fino sobre sqlite3. Conexao por instancia, WAL ativo."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(
                self.db_path,
                isolation_level=None,
                check_same_thread=False,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def execute(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, params)

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> sqlite3.Cursor:
        return self.conn.executemany(sql, seq)

    def query(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> list[sqlite3.Row]:
        cur = self.conn.execute(sql, params)
        return cur.fetchall()

    def query_one(
        self, sql: str, params: Iterable[Any] | dict[str, Any] = ()
    ) -> sqlite3.Row | None:
        cur = self.conn.execute(sql, params)
        return cur.fetchone()
