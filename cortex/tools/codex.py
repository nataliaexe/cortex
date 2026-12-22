"""Tools para integração com Codex (mock por enquanto)."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class CodexListProjects(BaseTool):
    """Lista projetos ativos no Codex."""

    name = "codex.list_projects"
    description = "Lista todos os projetos ativos no Codex com status resumido"
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        # Mock - no futuro fará GET http://localhost:8766/codex/projects
        return ToolResult(
            ok=True,
            output="""
Projetos ativos no Codex:
- proj-001: API Gateway (em desenvolvimento, milestone: auth)
- proj-002: CLI Refactor (planejado, milestone: backlog)
        """.strip(),
        )


class CodexProjectStatus(BaseTool):
    """Busca status de um projeto específico."""

    name = "codex.project_status"
    description = "Busca o status atual de um projeto Codex (milestone, tarefas pendentes, última atualização)"
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "ID do projeto"},
        },
        "required": ["project_id"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        project_id = args.get("project_id", "")
        # Mock - no futuro fará GET http://localhost:8766/codex/projects/{id}
        return ToolResult(
            ok=True,
            output=f"""
Status do projeto {project_id}:
- Milestone atual: auth module
- Tarefas pendentes: 3
- Última atualização: 2026-11-03T10:00:00Z
        """.strip(),
        )


class CodexReadDaily(BaseTool):
    """Lê o DAILY.md de um projeto."""

    name = "codex.read_daily"
    description = "Lê o DAILY.md completo de um projeto Codex"
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "project_id": {"type": "string", "description": "ID do projeto"},
        },
        "required": ["project_id"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        project_id = args.get("project_id", "")
        # Mock - no futuro fará GET http://localhost:8766/codex/projects/{id}/daily
        return ToolResult(
            ok=True,
            output=f"""
DAILY.md do projeto {project_id}:
# 2026-11-03

## Feito
- Implementado módulo de autenticação
- Adicionados testes unitários

## Próximo
- Implementar refresh token
- Documentar API
        """.strip(),
        )
