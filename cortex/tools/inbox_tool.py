"""Tools para gerenciar o inbox."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class InboxAdd(BaseTool):
    """Adiciona um item ao inbox."""

    name = "inbox.add"
    description = "Adiciona um item ao inbox (texto, voz, link, imagem)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "Conteúdo do item"},
            "kind": {"type": "string", "description": "Tipo (text/voice/link/image)", "default": "text"},
        },
        "required": ["content"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        mem = ctx.memory

        content = args.get("content", "")
        kind = args.get("kind", "text")

        item_id = mem.inbox.add(content, kind=kind)

        return ToolResult(
            ok=True,
            output=f"Item adicionado ao inbox (ID: {item_id}): {content[:50]}...",
        )


class InboxList(BaseTool):
    """Lista itens do inbox."""

    name = "inbox.list"
    description = "Lista itens do inbox, opcionalmente filtrando por status ou tipo."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "status": {"type": "string", "description": "Filtrar por status"},
            "kind": {"type": "string", "description": "Filtrar por tipo"},
            "limit": {"type": "integer", "default": 20},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        mem = ctx.memory

        status = args.get("status")
        kind = args.get("kind")
        limit = args.get("limit", 20)

        items = mem.inbox.list(status=status, kind=kind, limit=limit)


        if not items:
            return ToolResult(ok=True, output="Nenhum item encontrado.")

        lines = [f"### Inbox ({len(items)} itens)\n"]
        for item in items:
            status_label = "pending" if item["status"] == "pending" else "processed" if item["status"] == "processed" else "archived"
            lines.append(f"{status_label} [{item['kind']}] {item['content'][:60]}...")
            if item["classification"]:
                lines.append(f"   : {item['classification']}")

        return ToolResult(ok=True, output="\n".join(lines))


CLASSIFY_PROMPT = """Classifique cada item da inbox de uma estudante. Hoje e {today}.
Categorias:
- "task": algo que ela precisa fazer (titulo curto no imperativo; due = YYYY-MM-DD se houver prazo, senao null)
- "idea": ideia de projeto, produto, pesquisa
- "opportunity": edital, bolsa, programa, evento com inscricao
- "reference": link/material para consultar depois
- "discard": ruido, duplicado, sem acao

Responda APENAS com JSON: lista de objetos {{"id", "category", "title", "due"}}.

Itens:
{items}"""

VALID_CATEGORIES = ("task", "idea", "opportunity", "reference", "discard")


class InboxProcess(BaseTool):
    """Classifica itens do inbox com o LLM e encaminha cada um para o lugar certo."""

    name = "inbox.process"
    description = (
        "Processa a inbox com o LLM: tarefas viram compromissos, ideias vao para Ideias, "
        "oportunidades para o radar, referencias ficam marcadas, ruido e arquivado."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 15},
        },
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        import json
        import re
        from datetime import datetime

        from cortex.tools.focus_tool import TZ, resolve_day
        from cortex.tools.llm import LLMUnavailable, generate

        mem = ctx.memory
        items = mem.inbox.list(status="pending", limit=int(args.get("limit", 15)))
        if not items:
            return ToolResult(ok=True, output="Nenhum item pendente para processar.")

        listing = "\n".join(f'- id={i["id"]}: {i["content"]}' for i in items)
        prompt = CLASSIFY_PROMPT.format(today=datetime.now(TZ).date().isoformat(), items=listing)
        try:
            reply = await generate(ctx, prompt, task="classification")
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")

        match = re.search(r"\[.*\]", reply, flags=re.DOTALL)
        try:
            decisions = json.loads(match.group(0)) if match else []
        except json.JSONDecodeError:
            decisions = []
        by_id = {i["id"]: i for i in items}
        lines = []
        for d in decisions:
            item = by_id.pop(str(d.get("id")), None)
            category = d.get("category")
            if item is None or category not in VALID_CATEGORIES:
                continue
            title = (d.get("title") or item["content"]).strip()
            if category == "task":
                due = None
                if d.get("due"):
                    try:
                        due = resolve_day(str(d["due"]))
                    except ValueError:
                        pass
                mem.commitments.add(title, description=item["content"], due_date=due)
                lines.append(f"tarefa -> compromissos: {title}" + (f" (ate {due})" if due else ""))
            elif category == "idea":
                mem.ideas.add(title, description=item["content"])
                lines.append(f"ideia -> ideias: {title}")
            elif category == "opportunity":
                mem.radar.add_opportunity(title, notes=item["content"], source="inbox")
                lines.append(f"oportunidade -> radar: {title}")
            elif category == "reference":
                lines.append(f"referencia (fica na inbox processada): {title}")
            if category == "discard":
                mem.inbox.archive(item["id"])
                lines.append(f"arquivado: {item['content'][:60]}")
            else:
                mem.inbox.classify(item["id"], classification=category)

        output = f"Processados {len(items) - len(by_id)} de {len(items)} itens:\n" + "\n".join(lines)
        if by_id:
            output += f"\n\n{len(by_id)} itens o modelo nao classificou; continuam pendentes."
        return ToolResult(ok=True, output=output)
