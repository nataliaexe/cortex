"""Tools do CRM pessoal."""

from __future__ import annotations

from datetime import datetime

from cortex.memory.contacts import DIRECTIONS, AmbiguousContact, format_contact
from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.focus_tool import TZ, resolve_day

NAME = {"type": "string", "description": "nome (ou parte do nome) do contato"}
FIELDS = {
    "organization": {"type": "string", "description": "empresa, universidade, programa"},
    "context": {"type": "string", "description": "onde/como se conheceram"},
    "notes": {"type": "string"},
    "email": {"type": "string"},
    "follow_up_days": {"type": "integer", "description": "dias sem resposta ate avisar (padrao 7)"},
    "next_step": {"type": "string", "description": "proximo passo combinado; '' limpa"},
    "next_step_due": {"type": "string", "description": "data do proximo passo: YYYY-MM-DD, 'hoje', 'amanha' ou relativo ('7d', '2 semanas'); '' limpa"},
}


def _fields(args: dict) -> dict:
    fields = {k: args[k] for k in FIELDS if k in args and args[k] is not None}
    for key in ("next_step", "next_step_due"):
        if fields.get(key) == "":
            fields[key] = None
    if fields.get("next_step_due"):
        fields["next_step_due"] = resolve_day(fields["next_step_due"])
    return fields


def _lookup(ctx: ToolContext, name: str):
    try:
        return ctx.memory.contacts.find(name), None
    except AmbiguousContact as e:
        return None, ToolResult(ok=False, error=str(e))


class ContactAdd(BaseTool):
    name = "contact.add"
    description = "Cadastra um contato (pessoa que voce conheceu). Se ja existir, atualiza os dados."
    destructive = False
    schema = {"type": "object", "properties": {"name": NAME, **FIELDS}, "required": ["name"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            fields = _fields(args)
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        existing, error = _lookup(ctx, args["name"])
        if error:
            return error
        if existing and existing["name"].lower() == args["name"].strip().lower():
            contact = ctx.memory.contacts.update(existing["id"], **fields)
            return ToolResult(ok=True, output="Contato atualizado:\n" + format_contact(contact))
        contact = ctx.memory.contacts.add(args["name"], **fields)
        return ToolResult(ok=True, output="Contato cadastrado:\n" + format_contact(contact))


class ContactUpdate(BaseTool):
    name = "contact.update"
    description = "Altera dados de um contato existente (organizacao, notas, proximo passo e data...)."
    destructive = False
    schema = {"type": "object", "properties": {"name": NAME, **FIELDS}, "required": ["name"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        contact, error = _lookup(ctx, args["name"])
        if error:
            return error
        if contact is None:
            return ToolResult(ok=False, error=f"contato '{args['name']}' nao encontrado")
        try:
            contact = ctx.memory.contacts.update(contact["id"], **_fields(args))
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        return ToolResult(ok=True, output=format_contact(contact))


class ContactLog(BaseTool):
    name = "contact.log"
    description = (
        "Registra uma interacao com alguem: 'sent' (voce mandou msg e espera resposta), "
        "'received' (a pessoa respondeu), 'meeting' (conversaram) ou 'note'. "
        "Cria o contato se nao existir. Pode ja definir o proximo passo."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "name": NAME,
            "summary": {"type": "string", "description": "o que foi dito/combinado"},
            "direction": {"type": "string", "enum": list(DIRECTIONS), "default": "note"},
            "channel": {"type": "string", "description": "email, whatsapp, linkedin, presencial..."},
            "organization": FIELDS["organization"],
            "next_step": FIELDS["next_step"],
            "next_step_due": FIELDS["next_step_due"],
        },
        "required": ["name", "summary"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        contact, error = _lookup(ctx, args["name"])
        if error:
            return error
        try:
            fields = _fields(args)
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        created = contact is None
        if created:
            contact = ctx.memory.contacts.add(args["name"], **fields)
        elif fields:
            ctx.memory.contacts.update(contact["id"], **fields)
        try:
            contact = ctx.memory.contacts.log_interaction(
                contact["id"], args["summary"], args.get("direction") or "note", args.get("channel")
            )
        except ValueError as e:
            return ToolResult(ok=False, error=str(e))
        prefix = "Contato novo cadastrado. " if created else ""
        return ToolResult(ok=True, output=prefix + "Interacao registrada:\n" + format_contact(contact))


class ContactShow(BaseTool):
    name = "contact.show"
    description = (
        "Mostra um contato com o historico de interacoes. Use antes de sugerir "
        "um follow-up ou de preparar uma conversa com a pessoa."
    )
    destructive = False
    schema = {"type": "object", "properties": {"name": NAME}, "required": ["name"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        contact, error = _lookup(ctx, args["name"])
        if error:
            return error
        if contact is None:
            return ToolResult(ok=False, error=f"contato '{args['name']}' nao encontrado")
        return ToolResult(ok=True, output=format_contact(contact, ctx.memory.contacts.interactions(contact["id"])))


class ContactList(BaseTool):
    name = "contact.list"
    description = "Lista os contatos, do contato mais recente para o mais antigo."
    destructive = False
    schema = {"type": "object", "properties": {"limit": {"type": "integer", "default": 30}}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        contacts = ctx.memory.contacts.list(limit=int(args.get("limit", 30)))
        if not contacts:
            return ToolResult(ok=True, output="Nenhum contato cadastrado.")
        return ToolResult(ok=True, output="\n\n".join(format_contact(c) for c in contacts))


class ContactFollowups(BaseTool):
    name = "contact.followups"
    description = "Lista quem precisa de follow-up: proximo passo vencido ou sem resposta ha dias demais."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        due = ctx.memory.contacts.due_followups(datetime.now(TZ).date())
        if not due:
            return ToolResult(ok=True, output="Nenhum follow-up pendente.")
        return ToolResult(ok=True, output=format_followups(due))


def format_followups(due: list[dict]) -> str:
    return "\n".join(
        f"- {c['name']}" + (f" ({c['organization']})" if c["organization"] else "") + ": " + "; ".join(c["reasons"])
        for c in due
    )
