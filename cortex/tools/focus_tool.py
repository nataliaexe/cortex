"""Tools do Guardiao do foco: as 3 tarefas do dia."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from cortex.memory.focus import format_tasks
from cortex.tools.base import BaseTool, ToolContext, ToolResult

TZ = ZoneInfo("America/Sao_Paulo")

DAY_SCHEMA = {
    "type": "string",
    "description": "'hoje', 'amanha', data YYYY-MM-DD ou relativo como '7d' ou '2 semanas'",
}


_RELATIVE = re.compile(r"^(?:em\s+|daqui a\s+|\+)?(\d+)\s*(d|dias?|days?|w|sem|semanas?|weeks?)$")


def resolve_day(value: str | None, default: str = "hoje") -> str:
    """Aceita 'hoje', 'amanha', YYYY-MM-DD ou relativo ('7d', '+3d', '2 semanas', 'em 5 dias')."""
    value = (value or default).strip().lower()
    today = datetime.now(TZ).date()
    if value in ("hoje", "today"):
        return today.isoformat()
    if value in ("amanha", "amanhã", "tomorrow"):
        return (today + timedelta(days=1)).isoformat()
    relative = _RELATIVE.match(value)
    if relative:
        amount, unit = int(relative.group(1)), relative.group(2)
        days = amount * 7 if unit[0] in ("w", "s") else amount
        return (today + timedelta(days=days)).isoformat()
    return datetime.strptime(value[:10], "%Y-%m-%d").date().isoformat()


def default_planning_day() -> str:
    """De tarde/noite o planejamento vale para amanha; de manha, para hoje."""
    return "amanha" if datetime.now(TZ).hour >= 15 else "hoje"


class FocusSet(BaseTool):
    name = "focus.set"
    description = (
        "Define as 3 tarefas de foco de um dia (substitui as anteriores). "
        "Use quando o usuario disser as tarefas principais de hoje/amanha."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "tasks": {"type": "array", "items": {"type": "string"}, "description": "ate 3 tarefas"},
            "day": DAY_SCHEMA,
        },
        "required": ["tasks"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            day = resolve_day(args.get("day"), default_planning_day())
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        tasks = ctx.memory.focus.set_day(day, list(args.get("tasks") or []))
        if not tasks:
            return ToolResult(ok=False, error="nenhuma tarefa informada")
        return ToolResult(ok=True, output=f"Foco de {day}:\n{format_tasks(tasks)}")


class FocusList(BaseTool):
    name = "focus.list"
    description = "Mostra as 3 tarefas de foco de um dia e quais ja foram feitas."
    destructive = False
    schema = {"type": "object", "properties": {"day": DAY_SCHEMA}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            day = resolve_day(args.get("day"))
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        tasks = ctx.memory.focus.list_day(day)
        if not tasks:
            return ToolResult(ok=True, output=f"Nenhuma tarefa de foco definida para {day}.")
        return ToolResult(ok=True, output=f"Foco de {day}:\n{format_tasks(tasks)}")


class FocusDone(BaseTool):
    name = "focus.done"
    description = "Marca uma tarefa de foco (1, 2 ou 3) como feita, ou desfaz com done=false."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "position": {"type": "integer", "description": "numero da tarefa (1-3)"},
            "done": {"type": "boolean", "default": True},
            "day": DAY_SCHEMA,
        },
        "required": ["position"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            day = resolve_day(args.get("day"))
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        if not ctx.memory.focus.mark_done(day, int(args["position"]), bool(args.get("done", True))):
            return ToolResult(ok=False, error=f"tarefa {args['position']} nao existe em {day}")
        return ToolResult(ok=True, output=f"Foco de {day}:\n{format_tasks(ctx.memory.focus.list_day(day))}")
