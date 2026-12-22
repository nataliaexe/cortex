"""Tools do diario de pesquisa."""

from __future__ import annotations

from cortex.memory.lab import format_entry
from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.llm import LLMUnavailable, generate


class LabLog(BaseTool):
    name = "lab.log"
    description = (
        "Registra um experimento no diario de pesquisa do prototipo: o que testou, "
        "o resultado e o proximo passo."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "project": {"type": "string", "description": "nome do projeto/prototipo"},
            "tested": {"type": "string", "description": "o que foi testado"},
            "result": {"type": "string", "description": "o que aconteceu"},
            "next_step": {"type": "string"},
        },
        "required": ["project", "tested"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        entry = ctx.memory.lab.add(args["project"], args["tested"], args.get("result"), args.get("next_step"))
        return ToolResult(ok=True, output="Registrado no diario:\n" + format_entry(entry))


class LabList(BaseTool):
    name = "lab.list"
    description = "Mostra os experimentos registrados no diario de pesquisa (opcional: projeto, ultimos N dias)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"project": {"type": "string"}, "days": {"type": "integer"}},
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        entries = ctx.memory.lab.list(args.get("project"), args.get("days"))
        if not entries:
            return ToolResult(ok=True, output="Nenhum experimento registrado nesse periodo.")
        return ToolResult(ok=True, output="\n".join(format_entry(e) for e in entries))


REPORT_PROMPTS = {
    "contatos": (
        "Escreva uma atualizacao curta de progresso (email) para mentores e contatos "
        "profissionais. Estrutura: o que avancou, o que aprendi, proximos passos, e um pedido "
        "concreto de ajuda se fizer sentido. Tom profissional e caloroso, primeira pessoa."
    ),
    "post": (
        "Escreva um post semanal para LinkedIn sobre o progresso da pesquisa. Primeira pessoa, "
        "honesto (inclua o que deu errado), gancho forte na primeira linha, paragrafos curtos, "
        "sem hashtags em excesso (no maximo 3)."
    ),
}


class LabReport(BaseTool):
    name = "lab.report"
    description = (
        "Gera, a partir do diario de pesquisa, a atualizacao periodica para os contatos "
        "(audience='contatos') ou o post semanal (audience='post')."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "audience": {"type": "string", "enum": list(REPORT_PROMPTS), "default": "post"},
            "days": {"type": "integer", "default": 7, "description": "periodo coberto"},
            "project": {"type": "string"},
            "language": {"type": "string", "default": "pt", "description": "pt ou en"},
        },
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        days = int(args.get("days") or 7)
        entries = ctx.memory.lab.list(args.get("project"), days)
        if not entries:
            return ToolResult(ok=False, error=f"nenhum experimento registrado nos ultimos {days} dias")
        audience = args.get("audience") or "post"
        prompt = (
            f"{REPORT_PROMPTS.get(audience, REPORT_PROMPTS['post'])}\n"
            f"Idioma: {args.get('language') or 'pt'}. Use APENAS os fatos do diario abaixo; "
            f"nao invente resultados.\n\nDiario dos ultimos {days} dias:\n"
            + "\n".join(format_entry(e) for e in reversed(entries))
        )
        try:
            text = await generate(ctx, prompt)
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")
        return ToolResult(ok=True, output=text)
