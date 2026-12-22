"""Tools do banco de candidaturas."""

from __future__ import annotations

from cortex.memory.radar import format_opportunity
from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.llm import LLMUnavailable, generate

CATEGORIES = "historia, one-liner, projeto, motivacao, conquistas, desafio, futuro, outro"


class AnswerSave(BaseTool):
    name = "answer.save"
    description = (
        "Guarda uma resposta pronta para reaproveitar em candidaturas (sua historia, "
        "a frase de uma linha, o projeto...). Mesmo titulo substitui a versao anterior."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "ex: 'minha historia', 'one-liner', 'projeto Genesis'"},
            "content": {"type": "string", "description": "o texto completo, exatamente como a usuaria escreveu"},
            "category": {"type": "string", "description": CATEGORIES},
            "language": {"type": "string", "default": "pt", "description": "pt ou en"},
            "replace": {
                "type": "boolean",
                "default": False,
                "description": "true SO se a usuaria pediu para atualizar/substituir a resposta com esse titulo",
            },
        },
        "required": ["title", "content"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        repo = ctx.memory.applications
        title = args["title"].strip()
        existing = repo.get_snippet(title)
        # nunca apaga um texto antigo sem pedido explicito: salva como "titulo (2)"
        if existing and not args.get("replace") and existing["content"].strip() != args["content"].strip():
            n = 2
            while repo.get_snippet(f"{title} ({n})"):
                n += 1
            title = f"{title} ({n})"
        snippet, created = repo.save_snippet(
            title, args["content"], args.get("category"), args.get("language") or "pt"
        )
        verb = "guardada" if created else "atualizada"
        words = len(snippet["content"].split())
        return ToolResult(ok=True, output=f"Resposta '{snippet['title']}' {verb} ({words} palavras).")


class AnswerList(BaseTool):
    name = "answer.list"
    description = "Lista as respostas prontas guardadas (titulo, categoria, tamanho e inicio do texto)."
    destructive = False
    schema = {"type": "object", "properties": {"category": {"type": "string"}}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        snippets = ctx.memory.applications.list_snippets(args.get("category"))
        if not snippets:
            return ToolResult(ok=True, output="Nenhuma resposta guardada ainda.")
        return ToolResult(ok=True, output="\n".join(
            f"- {s['title']} [{s['category'] or 'sem categoria'}, {s['language']}, {len(s['content'].split())} palavras]: "
            f"{s['content'][:90]}..."
            for s in snippets
        ))


class AnswerGet(BaseTool):
    name = "answer.get"
    description = "Mostra o texto completo de uma resposta pronta pelo titulo."
    destructive = False
    schema = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        snippet = ctx.memory.applications.get_snippet(args["title"])
        if snippet is None:
            return ToolResult(ok=False, error=f"resposta '{args['title']}' nao encontrada")
        return ToolResult(ok=True, output=f"{snippet['title']}:\n{snippet['content']}")


ADAPT_PROMPT = """Voce ajuda uma estudante brasileira a escrever candidaturas.
Escreva a resposta para a pergunta abaixo usando SOMENTE fatos presentes nas respostas
prontas dela. Nao invente conquistas, numeros, nomes nem datas. Se faltar informacao,
escreva a melhor resposta possivel com o que existe e, depois de uma linha "---",
liste o que ela deveria acrescentar.

Programa: {program}
{opportunity}Pergunta do formulario: {question}
Limite: {limit}
Idioma da resposta: {language}
Tom: {tone}

Respostas prontas dela:
{snippets}

Escreva so a resposta (e a lista apos '---', se precisar)."""


class AnswerAdapt(BaseTool):
    name = "answer.adapt"
    description = (
        "Escreve a resposta para uma pergunta de formulario de candidatura reaproveitando as "
        "respostas prontas guardadas, no tom do programa e no limite de palavras. Salva o rascunho."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "program": {"type": "string", "description": "programa/edital (ex: Thiel Fellowship)"},
            "question": {"type": "string", "description": "a pergunta do formulario"},
            "max_words": {"type": "integer", "description": "limite de palavras, se houver"},
            "language": {"type": "string", "description": "pt ou en (padrao: idioma da pergunta)"},
            "tone": {"type": "string", "description": "ex: ousado e direto, academico, pessoal"},
        },
        "required": ["program", "question"],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        snippets = ctx.memory.applications.list_snippets()
        if not snippets:
            return ToolResult(
                ok=False,
                error="nenhuma resposta pronta guardada. Guarde primeiro (ex: 'guarda minha historia: ...').",
            )
        opp = ctx.memory.radar.find_opportunity(args["program"])
        prompt = ADAPT_PROMPT.format(
            program=args["program"],
            opportunity=f"Sobre o programa:\n{format_opportunity(opp)}\n" if opp else "",
            question=args["question"],
            limit=f"{args['max_words']} palavras" if args.get("max_words") else "sem limite (seja conciso)",
            language=args.get("language") or "o mesmo da pergunta",
            tone=args.get("tone") or "adequado ao programa",
            snippets="\n\n".join(f"### {s['title']} ({s['category'] or '-'})\n{s['content']}" for s in snippets),
        )
        try:
            answer = await generate(ctx, prompt)
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")
        ctx.memory.applications.save_draft(args["program"], args["question"], answer, opp["id"] if opp else None)
        body = answer.split("\n---", 1)[0]
        count = f" ({len(body.split())} palavras)" if args.get("max_words") else ""
        return ToolResult(ok=True, output=f"Rascunho para {args['program']}{count}, salvo:\n\n{answer}")


class AnswerDrafts(BaseTool):
    name = "answer.drafts"
    description = "Lista os rascunhos de candidatura ja gerados, opcionalmente de um programa."
    destructive = False
    schema = {"type": "object", "properties": {"program": {"type": "string"}}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        drafts = ctx.memory.applications.list_drafts(args.get("program"))
        if not drafts:
            return ToolResult(ok=True, output="Nenhum rascunho encontrado.")
        return ToolResult(ok=True, output="\n\n".join(
            f"{d['created_at'][:10]} {d['program']}\nP: {d['question']}\nR: {d['answer']}" for d in drafts
        ))
