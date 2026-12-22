"""Tools para revisões diárias e time blocking."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class DayBriefing(BaseTool):
    """Gera briefing diário (manhã)."""

    name = "day.briefing"
    description = "Gera briefing diário: eventos, tarefas due, blocos de foco sugeridos."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        mem = ctx.memory

        today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        tomorrow = today + timedelta(days=1)

        # Eventos hoje
        events = mem.store.query(
            """
            SELECT * FROM calendar_events
            WHERE date(start_at) = ?
            ORDER BY start_at ASC
            """,
            (today.isoformat(),),
        )

        # Commitments due hoje
        commitments = mem.commitments.list(active_only=True, limit=20)
        due_today = [c for c in commitments if c["due_date"] and c["due_date"].startswith(today.isoformat())]

        # Time blocks sugeridos para hoje
        blocks = mem.time_blocks.get_for_day(today.isoformat())


        lines = [f"# Briefing Diário - {today.isoformat()}\n"]

        if events:
            lines.append("## Eventos Hoje")
            for ev in events:
                lines.append(f"- {ev['title']} às {ev['start_at'][11:16]}")

        if due_today:
            lines.append("\n## Tarefas Due Hoje")
            for c in due_today:
                lines.append(f"- {c['title']}")

        if blocks:
            lines.append("\n## Blocos de Foco Sugeridos")
            for b in blocks:
                lines.append(f"- {b['title']} ({b['duration_minutes']}min) - {b['status']}")

        lines.append("\n## Prioridade Sugerida")
        if due_today:
            lines.append(f"Focar primeiro em: {due_today[0]['title']}")
        else:
            lines.append("Nenhuma tarefa urgente. Bom para work focado.")

        return ToolResult(ok=True, output="\n".join(lines))


class DayReview(BaseTool):
    """Gera review diário (noite)."""

    name = "day.review"
    description = "Gera review diário: o que foi feito, o que ficou pendente, sugestão para amanhã."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        mem = ctx.memory

        today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        yesterday = today - timedelta(days=1)

        # Commitments completados hoje
        completed = mem.store.query(
            """
            SELECT * FROM commitments
            WHERE date(completed_at) = ?
            """,
            (today.isoformat(),),
        )

        # Time blocks completados hoje
        blocks_completed = mem.store.query(
            """
            SELECT * FROM time_blocks
            WHERE date(completed_at) = ?
            """,
            (today.isoformat(),),
        )

        # Commitments vencidos
        overdue = mem.commitments.get_overdue()


        lines = [f"# Review Diário - {today.isoformat()}\n"]

        if completed:
            lines.append("## Feito Hoje")
            for c in completed:
                lines.append(f"- {c['title']}")

        if blocks_completed:
            lines.append("\n## Foco Hoje")
            total_minutes = sum(b["duration_minutes"] for b in blocks_completed)
            lines.append(f"- {len(blocks_completed)} blocos completados ({total_minutes}min)")

        if overdue:
            lines.append("\n## Pendente/Vencido")
            for c in overdue:
                lines.append(f"- {c['title']} (due: {c['due_date']})")

        lines.append("\n## Para Amanhã")
        if overdue:
            lines.append(f"Priorizar: {overdue[0]['title']}")
        else:
            lines.append("Determine o que é mais importante para amanhã.")

        return ToolResult(ok=True, output="\n".join(lines))


class WeekPlanning(BaseTool):
    """Gera planning semanal (domingo)."""

    name = "week.planning"
    description = "Gera planning semanal: resumo da semana passada, destaques da próxima semana."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        mem = ctx.memory

        today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)

        # Eventos da semana
        events = mem.store.query(
            """
            SELECT COUNT(*) as count FROM calendar_events
            WHERE date(start_at) >= ? AND date(start_at) <= ?
            """,
            (week_start.isoformat(), week_end.isoformat()),
        )

        # Commitments due na semana
        commitments = mem.store.query(
            """
            SELECT * FROM commitments
            WHERE date(due_date) >= ? AND date(due_date) <= ? AND status = 'active'
            """,
            (week_start.isoformat(), week_end.isoformat()),
        )


        lines = [f"# Planning Semanal - {week_start.isoformat()} a {week_end.isoformat()}\n"]

        lines.append("## Resumo da Próxima Semana")
        lines.append(f"- Eventos agendados: {events[0]['count'] if events else 0}")
        lines.append(f"- Commitments due: {len(commitments)}")

        if commitments:
            lines.append("\n## Destaques")
            for c in commitments[:5]:
                lines.append(f"- {c['title']} (due: {c['due_date']})")

        lines.append("\n## Recomendação")
        if len(commitments) > 5:
            lines.append("Muitos commitments. Considere delegar ou adiar alguns.")
        else:
            lines.append("Carga moderada. Bom para work focado.")

        return ToolResult(ok=True, output="\n".join(lines))
