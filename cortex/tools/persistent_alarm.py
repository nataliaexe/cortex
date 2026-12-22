"""Tools para alarmes persistentes."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class PersistentAlarmSet(BaseTool):
    """Cria alarme que insiste até você confirmar que está de pé."""

    name = "alarm.persistent_set"
    description = "Cria alarme que insiste até você confirmar que está de pé. Toca a cada 60s até completar ou atingir limite (15 tentativas)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "Horário (HH:MM no formato 24h)"},
            "label": {"type": "string", "description": "Label do alarme"},
            "max_attempts": {"type": "integer", "default": 15, "description": "Máximo de tentativas"},
            "interval_seconds": {"type": "integer", "default": 60, "description": "Intervalo entre tentativas em segundos"},
        },
        "required": ["time"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        alarm_id = mem.persistent_alarms.add(
            time=args.get("time"),
            label=args.get("label"),
            max_attempts=args.get("max_attempts", 15),
            interval_seconds=args.get("interval_seconds", 60),
        )

        return ToolResult(
            ok=True,
            output=f"Alarme persistente criado (ID: {alarm_id}): {args.get('time')} - {args.get('label', 'Sem label')}",
        )


class PersistentAlarmComplete(BaseTool):
    """Marca alarme persistente como completado (você confirmou que está de pé)."""

    name = "alarm.persistent_complete"
    description = "Marca alarme persistente como completado. Use quando você confirmar que está de pé."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "alarm_id": {"type": "string", "description": "ID do alarme"},
        },
        "required": ["alarm_id"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        mem.persistent_alarms.complete(args.get("alarm_id"))

        return ToolResult(
            ok=True,
            output="Alarme marcado como completado. Você está de pé!",
        )


class PersistentAlarmList(BaseTool):
    """Lista alarmes persistentes."""

    name = "alarm.persistent_list"
    description = "Lista todos os alarmes persistentes."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 20},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        alarms = mem.persistent_alarms.list(limit=args.get("limit", 20))


        if not alarms:
            return ToolResult(ok=True, output="Nenhum alarme persistente encontrado.")

        lines = [f"### Alarmes Persistentes ({len(alarms)})\n"]
        for a in alarms:
            status = "completed" if a["completed_at"] else "skipped" if a["skipped_at"] else "pending"
            lines.append(f"{status} {a['time']} - {a['label'] or 'Sem label'}")
            if a["completed_at"]:
                lines.append(f"   Completado em: {a['completed_at']}")
            elif a["skipped_at"]:
                lines.append(f"   Skipado em: {a['skipped_at']} (tentativas: {a['attempts']})")
            else:
                lines.append(f"   Tentativas: {a['attempts']}/{a['max_attempts']}")

        return ToolResult(ok=True, output="\n".join(lines))
