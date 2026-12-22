"""Tools para gerenciar finanças."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class FinanceAdd(BaseTool):
    """Adiciona uma transação financeira."""

    name = "finance.add"
    description = "Registra uma despesa ou renda. Ex: 'gastei 50 no mercado' ou 'recebi 1000 de freelance'."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "amount": {"type": "number", "description": "Valor"},
            "kind": {"type": "string", "description": "Tipo (income/expense)"},
            "description": {"type": "string", "description": "Descrição"},
            "category": {"type": "string", "description": "Categoria"},
        },
        "required": ["amount", "kind"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        tx_id = mem.finance.add(
            amount=args.get("amount"),
            kind=args.get("kind"),
            description=args.get("description"),
            category=args.get("category"),
        )

        return ToolResult(
            ok=True,
            output=f"Transação registrada (ID: {tx_id}): {args.get('kind')} R${args.get('amount')}",
        )


class FinanceReport(BaseTool):
    """Gera relatório financeiro."""

    name = "finance.report"
    description = "Gera relatório financeiro mensal ou geral. Mostra totais por categoria e tipo."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "month": {"type": "string", "description": "Mês (YYYY-MM)"},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:

        mem = ctx.memory

        summary = mem.finance.get_summary(month=args.get("month"))


        lines = [f"# Relatório Financeiro"]
        month = args.get("month")
        if month:
            lines.append(f"## {month}")
        lines.append("")

        lines.append(f"## Total")
        lines.append(f"- Renda: R${summary['total_income']:.2f}")
        lines.append(f"- Despesas: R${summary['total_expense']:.2f}")
        lines.append(f"- Saldo: R${summary['total_income'] - summary['total_expense']:.2f}")

        if summary["by_category"]:
            lines.append("\n## Por Categoria")
            for cat, total in sorted(summary["by_category"].items(), key=lambda x: -x[1]):
                lines.append(f"- {cat}: R${total:.2f}")

        return ToolResult(ok=True, output="\n".join(lines))
