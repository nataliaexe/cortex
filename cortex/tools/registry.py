"""Registro central de tools.

Toda tool se registra aqui. O nucleo consulta o registry, nunca importa
modulos de tools diretamente. Isso mantem a superficie pequena e permite
ligar/desligar tools por config no futuro.
"""

from __future__ import annotations

from typing import Any, Iterator

from cortex.tools.base import Tool
from cortex.utils.logging import get_logger

log = get_logger(__name__)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool duplicada: {tool.name}")
        self._tools[tool.name] = tool
        log.debug("tool_registered", tool=tool.name)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def require(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"tool nao registrada: {name}")
        return tool

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    def all(self) -> list[Tool]:
        return [self._tools[n] for n in self.names()]

    def catalogue(self) -> list[dict[str, Any]]:
        """Descricao completa para expor em prompts do LLM e na API."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "schema": t.schema,
                "destructive": t.destructive,
                "requires_sandbox": t.requires_sandbox,
            }
            for t in self.all()
        ]

    def __iter__(self) -> Iterator[Tool]:
        return iter(self.all())

    def __len__(self) -> int:
        return len(self._tools)


_global_registry = ToolRegistry()


def get_registry() -> ToolRegistry:
    return _global_registry


def register_defaults() -> ToolRegistry:
    """Registra as tools built-in. Idempotente."""
    reg = get_registry()

    # --- tools de arquivo ---
    from cortex.tools.files import (
        DeleteFileTool,
        ListFilesTool,
        ReadFileTool,
        WriteFileTool,
    )
    from cortex.tools.shell import ShellRunTool

    # --- tools de sistema (volume, brilho, notify, open, clipboard, screenshot,
    #     time, launch, type_text, press_key, wait, list_windows, focus_window) ---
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

    # --- tools de tempo e notas ---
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

    # --- tools de calendario ---
    from cortex.tools.calendar import (
        CalendarAddTool,
        CalendarDeleteTool,
        CalendarFreeTool,
        CalendarListTool,
    )

    # --- tools de pesquisa ---
    from cortex.tools.research import (
        ResearchDeepTool,
        ResearchFetchTool,
        ResearchWebTool,
    )

    # --- tools de Codex (integração) ---
    from cortex.tools.codex import (
        CodexListProjects,
        CodexProjectStatus,
        CodexReadDaily,
    )

    # --- tools de Inbox ---
    from cortex.tools.inbox_tool import (
        InboxAdd,
        InboxList,
        InboxProcess,
    )

    # --- tools de Day (revisões) ---
    from cortex.tools.day import (
        DayBriefing,
        DayReview,
        WeekPlanning,
    )

    # --- tools de Finance ---
    from cortex.tools.finance_tool import (
        FinanceAdd,
        FinanceReport,
    )

    # --- tools de Learning ---
    from cortex.tools.learning_tool import (
        LearningCreate,
        LearningAddMilestone,
        LearningProgress,
        LearningList,
    )

    # --- tools de Ideias ---
    from cortex.tools.idea_tool import (
        IdeaAdd,
        IdeaList,
        IdeaUpdateStage,
        IdeaLinkCodex,
        IdeaSearch,
    )

    # --- tools de Alarmes Persistentes ---
    from cortex.tools.persistent_alarm import (
        PersistentAlarmSet,
        PersistentAlarmComplete,
        PersistentAlarmList,
    )

    # --- tools de Atividade ---
    from cortex.tools.activity import CheckActivity

    # --- tools de Foco ---
    from cortex.tools.focus_tool import FocusDone, FocusList, FocusSet

    # --- tools de Contatos (CRM) ---
    from cortex.tools.contacts_tool import (
        ContactAdd,
        ContactFollowups,
        ContactList,
        ContactLog,
        ContactShow,
        ContactUpdate,
    )

    # --- tools do Radar de oportunidades ---
    from cortex.tools.radar_tool import (
        OpportunityAdd,
        OpportunityList,
        OpportunityUpdate,
        RadarCheck,
        RadarList,
        RadarScanEmail,
        RadarUnwatch,
        RadarWatch,
    )

    # --- tools de Candidaturas e Diario de pesquisa ---
    from cortex.tools.applications_tool import AnswerAdapt, AnswerDrafts, AnswerGet, AnswerList, AnswerSave
    from cortex.tools.lab_tool import LabList, LabLog, LabReport

    # --- tools do Tutor e criativas ---
    from cortex.tools.creative_tool import ImageGenerate, MindmapCreate, PlannerCreate, SpreadsheetCreate
    from cortex.tools.tutor_tool import (
        FlashcardsAdd,
        FlashcardsDue,
        FlashcardsGenerate,
        FlashcardsReview,
        FlashcardsStats,
        PitchEvaluate,
    )

    # --- tools de Email (Gmail somente leitura) ---
    from cortex.tools.gmail import EmailRead, EmailSearch

    builtin: list[Tool] = [
        # arquivos
        ListFilesTool(),
        ReadFileTool(),
        WriteFileTool(),
        DeleteFileTool(),
        ShellRunTool(),
        # sistema
        VolumeTool(),
        BrightnessTool(),
        NotifyTool(),
        OpenTool(),
        ClipboardTool(),
        ScreenshotTool(),
        TimeNowTool(),
        LaunchAppTool(),
        ListWindowsTool(),
        TypeTextTool(),
        PressKeyTool(),
        WaitTool(),
        ActiveWindowTool(),
        FocusWindowTool(),
        # tempo / notas
        TimerSetTool(),
        TimerListTool(),
        TimerCancelTool(),
        ReminderSetTool(),
        ReminderListTool(),
        ReminderCancelTool(),
        NoteAddTool(),
        NoteListTool(),
        NoteSearchTool(),
        NoteDeleteTool(),
        # calendario
        CalendarAddTool(),
        CalendarListTool(),
        CalendarFreeTool(),
        CalendarDeleteTool(),
        # pesquisa
        ResearchWebTool(),
        ResearchFetchTool(),
        ResearchDeepTool(),
        # Codex
        CodexListProjects(),
        CodexProjectStatus(),
        CodexReadDaily(),
        # Inbox
        InboxAdd(),
        InboxList(),
        InboxProcess(),
        # Day
        DayBriefing(),
        DayReview(),
        WeekPlanning(),
        # Finance
        FinanceAdd(),
        FinanceReport(),
        # Learning
        LearningCreate(),
        LearningAddMilestone(),
        LearningProgress(),
        LearningList(),
        # Ideias
        IdeaAdd(),
        IdeaList(),
        IdeaUpdateStage(),
        IdeaLinkCodex(),
        IdeaSearch(),
        # Alarmes Persistentes
        PersistentAlarmSet(),
        PersistentAlarmComplete(),
        PersistentAlarmList(),
        # Atividade
        CheckActivity(),
        # Foco
        FocusSet(),
        FocusList(),
        FocusDone(),
        # Contatos
        ContactAdd(),
        ContactUpdate(),
        ContactLog(),
        ContactShow(),
        ContactList(),
        ContactFollowups(),
        # Radar
        RadarWatch(),
        RadarUnwatch(),
        RadarList(),
        RadarCheck(),
        RadarScanEmail(),
        OpportunityAdd(),
        OpportunityList(),
        OpportunityUpdate(),
        # Candidaturas
        AnswerSave(),
        AnswerList(),
        AnswerGet(),
        AnswerAdapt(),
        AnswerDrafts(),
        # Diario de pesquisa
        LabLog(),
        LabList(),
        LabReport(),
        # Tutor
        FlashcardsGenerate(),
        FlashcardsAdd(),
        FlashcardsDue(),
        FlashcardsReview(),
        FlashcardsStats(),
        PitchEvaluate(),
        # Criativas
        MindmapCreate(),
        PlannerCreate(),
        ImageGenerate(),
        SpreadsheetCreate(),
        # Email
        EmailSearch(),
        EmailRead(),
    ]

    # --- browser tools (opcionais: dependem de playwright) ---
    # NOTA: browser.click e browser.type foram REMOVIDOS propositalmente.
    # O LLM confundia e tentava usar em apps nativos. Se precisar
    # de automacao web especifica, crie uma tool dedicada
    # (ver browser.youtube_play como exemplo).
    try:
        from cortex.tools.browser import (
            BrowserOpenTool,
            BrowserScreenshotTool,
            BrowserSearchGoogleTool,
            YouTubePlayTool,
        )
        builtin.extend([
            YouTubePlayTool(),
            BrowserOpenTool(),
            BrowserSearchGoogleTool(),
            BrowserScreenshotTool(),
        ])
    except ImportError as e:
        log.warning("browser_tools_unavailable", error=str(e))

    for t in builtin:
        if t.name not in reg._tools:
            reg.register(t)

    return reg
