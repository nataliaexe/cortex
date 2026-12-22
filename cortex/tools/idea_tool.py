"""Tools para gerenciar ideias."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class IdeaAdd(BaseTool):
    """Adiciona uma ideia."""

    name = "idea.add"
    description = "Adiciona uma nova ideia. Pode incluir título, descrição, links e estágio (seed/validating/executing/archived)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Título da ideia"},
            "description": {"type": "string", "description": "Descrição"},
            "stage": {"type": "string", "description": "Estágio (seed/validating/executing/archived)", "default": "seed"},
            "links": {"type": "array", "items": {"type": "string"}, "description": "Links relacionados"},
        },
        "required": ["title"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        idea_id = mem.ideas.add(
            title=args.get("title"),
            description=args.get("description"),
            stage=args.get("stage", "seed"),
            links=args.get("links"),
        )

        return ToolResult(
            ok=True,
            output=f"Ideia adicionada (ID: {idea_id}): {args.get('title')}",
        )


class IdeaList(BaseTool):
    """Lista ideias."""

    name = "idea.list"
    description = "Lista ideias, opcionalmente filtrando por estágio ou projeto Codex."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "stage": {"type": "string", "description": "Filtrar por estágio"},
            "codex_project_id": {"type": "string", "description": "Filtrar por projeto Codex"},
            "limit": {"type": "integer", "default": 20},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        ideas = mem.ideas.list(
            stage=args.get("stage"),
            codex_project_id=args.get("codex_project_id"),
            limit=args.get("limit", 20),
        )


        if not ideas:
            return ToolResult(ok=True, output="Nenhuma ideia encontrada.")

        lines = [f"### Ideias ({len(ideas)})\n"]
        for i in ideas:
            stage_label = "seed" if i["stage"] == "seed" else "validating" if i["stage"] == "validating" else "executing" if i["stage"] == "executing" else "archived"
            lines.append(f"{stage_label} {i['title']}")
            if i["description"]:
                lines.append(f"   {i['description'][:60]}...")

        return ToolResult(ok=True, output="\n".join(lines))


class IdeaUpdateStage(BaseTool):
    """Atualiza o estágio de uma ideia."""

    name = "idea.update_stage"
    description = "Atualiza o estágio de uma ideia (seed/validating/executing/archived)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "idea_id": {"type": "string", "description": "ID da ideia"},
            "stage": {"type": "string", "description": "Novo estágio"},
        },
        "required": ["idea_id", "stage"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        mem.ideas.update_stage(args.get("idea_id"), args.get("stage"))

        return ToolResult(
            ok=True,
            output=f"Estágio da ideia atualizado para: {args.get('stage')}",
        )


class IdeaLinkCodex(BaseTool):
    """Linka uma ideia a um projeto Codex."""

    name = "idea.link_codex"
    description = "Conecta uma ideia a um projeto existente no Codex."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "idea_id": {"type": "string", "description": "ID da ideia"},
            "codex_project_id": {"type": "string", "description": "ID do projeto Codex"},
        },
        "required": ["idea_id", "codex_project_id"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        mem.ideas.link_to_codex(args.get("idea_id"), args.get("codex_project_id"))

        return ToolResult(
            ok=True,
            output=f"Ideia linkada ao projeto Codex: {args.get('codex_project_id')}",
        )


class IdeaSearch(BaseTool):
    """Busca ideias por texto."""

    name = "idea.search"
    description = "Busca ideias por texto no título ou descrição."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Texto para buscar"},
            "limit": {"type": "integer", "default": 10},
        },
        "required": ["query"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        ideas = mem.ideas.search_by_text(
            args.get("query"),
            limit=args.get("limit", 10),
        )


        if not ideas:
            return ToolResult(
                ok=True,
                output=f"Nenhuma ideia encontrada para: {args.get('query')}",
            )

        lines = [f"### Resultados para '{args.get('query')}' ({len(ideas)})\n"]
        for i in ideas:
            lines.append(f"- {i['title']}")
            if i["description"]:
                lines.append(f"  {i['description'][:60]}...")

        return ToolResult(ok=True, output="\n".join(lines))
