"""Tools para gerenciar learning plans."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class LearningCreate(BaseTool):
    """Cria um learning plan."""

    name = "learning.create"
    description = "Cria um plano de estudo. Ex: 'quero melhorar inglês' ou 'vou fazer hackathon de Go'."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Título do plano"},
            "description": {"type": "string", "description": "Descrição"},
            "objective": {"type": "string", "description": "Objetivo"},
            "total_minutes": {"type": "integer", "description": "Total de minutos planejados"},
        },
        "required": ["title"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        plan_id = mem.learning.create_plan(
            title=args.get("title"),
            description=args.get("description"),
            objective=args.get("objective"),
            total_minutes_planned=args.get("total_minutes"),
        )

        return ToolResult(
            ok=True,
            output=f"Learning plan criado (ID: {plan_id}): {args.get('title')}",
        )


class LearningAddMilestone(BaseTool):
    """Adiciona um milestone a um learning plan."""

    name = "learning.add_milestone"
    description = "Adiciona um milestone (etapa) a um learning plan existente."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "plan_id": {"type": "string", "description": "ID do plano"},
            "title": {"type": "string", "description": "Título do milestone"},
            "description": {"type": "string", "description": "Descrição"},
            "target_minutes": {"type": "integer", "description": "Minutos alvo"},
        },
        "required": ["plan_id", "title"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        milestone_id = mem.learning.add_milestone(
            plan_id=args.get("plan_id"),
            title=args.get("title"),
            description=args.get("description"),
            target_minutes=args.get("target_minutes"),
        )

        return ToolResult(
            ok=True,
            output=f"Milestone adicionado (ID: {milestone_id}): {args.get('title')}",
        )


class LearningProgress(BaseTool):
    """Registra progresso em um learning plan."""

    name = "learning.progress"
    description = "Registra minutos estudados em um learning plan."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "plan_id": {"type": "string", "description": "ID do plano"},
            "minutes": {"type": "integer", "description": "Minutos estudados"},
        },
        "required": ["plan_id", "minutes"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        plan_id = args.get("plan_id")
        minutes = args.get("minutes")

        mem.learning.add_minutes(plan_id, minutes)

        plan = mem.learning.get_plan(plan_id)


        if plan:
            progress = plan["minutes_completed"] / plan["total_minutes_planned"] * 100 if plan["total_minutes_planned"] else 0
            return ToolResult(
                ok=True,
                output=f"Progresso registrado: {minutes}min. Total: {plan['minutes_completed']}min ({progress:.1f}%)",
            )
        return ToolResult(ok=True, output=f"Progresso registrado: {minutes}min")


class LearningList(BaseTool):
    """Lista learning plans."""

    name = "learning.list"
    description = "Lista todos os learning plans, opcionalmente filtrando por status."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "status": {"type": "string", "description": "Filtrar por status"},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        plans = mem.learning.list_plans(status=args.get("status"))


        if not plans:
            return ToolResult(ok=True, output="Nenhum learning plan encontrado.")

        lines = [f"### Learning Plans ({len(plans)})\n"]
        for p in plans:
            stage_label = "not started" if p["current_stage"] == "not_started" else "in progress" if p["current_stage"] == "in_progress" else "completed"
            lines.append(f"{stage_label} {p['title']}")
            if p["objective"]:
                lines.append(f"   Objetivo: {p['objective']}")
            if p["total_minutes_planned"]:
                progress = p["minutes_completed"] / p["total_minutes_planned"] * 100
                lines.append(f"   Progresso: {p['minutes_completed']}/{p['total_minutes_planned']}min ({progress:.1f}%)")

        return ToolResult(ok=True, output="\n".join(lines))
