"""Fachada de memoria: um ponto de entrada para o nucleo."""

from __future__ import annotations

from pathlib import Path

from cortex.memory.episodic import EpisodicMemory
from cortex.memory.events_repo import EventsRepo
from cortex.memory.semantic import SemanticMemory
from cortex.memory.embeddings import EmbeddingStore
from cortex.memory.projects import ProjectsRepo
from cortex.memory.sources import SourcesRepo
from cortex.memory.sessions_repo import SessionsRepo
from cortex.memory.store import Store
from cortex.memory.working import WorkingMemory
from cortex.memory.inbox import InboxRepo
from cortex.memory.commitments import CommitmentsRepo
from cortex.memory.time_blocks import TimeBlocksRepo
from cortex.memory.finance import FinanceRepo
from cortex.memory.learning import LearningRepo
from cortex.memory.ideas import IdeasRepo
from cortex.memory.sync import SyncLogRepo
from cortex.memory.persistent_alarms import PersistentAlarmsRepo
from cortex.memory.applications import ApplicationsRepo
from cortex.memory.contacts import ContactsRepo
from cortex.memory.lab import LabRepo
from cortex.memory.flashcards import FlashcardsRepo
from cortex.memory.focus import FocusRepo
from cortex.memory.radar import RadarRepo
from cortex.memory.settings import SettingsRepo
from cortex.models.local import LocalClient


class Memory:
    """Fachada unica de memoria. Toda persistencia passa por aqui."""

    def __init__(self, db_path: str | Path) -> None:
        self.store = Store(db_path)
        self.events = EventsRepo(self.store)
        self.sessions = SessionsRepo(self.store)
        self.projects = ProjectsRepo(self.store)
        self.episodic = EpisodicMemory(self.store)
        self.semantic = SemanticMemory(self.store)
        self.working = WorkingMemory(self.store)
        self.embeddings = EmbeddingStore(self.store)
        # SourcesRepo precisa de um LocalClient. Passamos um novo (leve) aqui.
        # O loop pode passar o mesmo client depois; por ora um proprio serve.
        from cortex.config import load_config as _lc
        _cfg = _lc()
        self._local_for_sources = LocalClient(_cfg.models.local)
        self.sources = SourcesRepo(self.store, self.embeddings, self._local_for_sources)
        # Novos repositórios
        self.inbox = InboxRepo(self.store)
        self.commitments = CommitmentsRepo(self.store)
        self.time_blocks = TimeBlocksRepo(self.store)
        self.finance = FinanceRepo(self.store)
        self.learning = LearningRepo(self.store)
        self.ideas = IdeasRepo(self.store)
        self.sync_log = SyncLogRepo(self.store)
        self.persistent_alarms = PersistentAlarmsRepo(self.store)
        self.focus = FocusRepo(self.store)
        self.contacts = ContactsRepo(self.store)
        self.radar = RadarRepo(self.store)
        self.applications = ApplicationsRepo(self.store)
        self.lab = LabRepo(self.store)
        self.flashcards = FlashcardsRepo(self.store)
        self.settings = SettingsRepo(self.store)

    def close(self) -> None:
        self.store.close()
