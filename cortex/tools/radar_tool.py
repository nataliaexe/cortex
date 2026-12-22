"""Tools do radar de oportunidades."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from cortex.memory.radar import STATUSES, format_opportunity
from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.focus_tool import TZ, resolve_day
from cortex.utils.logging import get_logger

log = get_logger(__name__)

# por conta, para uma caixa cheia de propaganda nao esconder as outras
MAX_EMAILS_PER_ACCOUNT = 4
MAX_EMAIL_CHARS = 4000


def fetch_page(url: str) -> str | None:
    from cortex.tools.research import _fetch_url_sync

    text = _fetch_url_sync(url, timeout=20.0)
    return text or None


def check_watches(memory: Any) -> list[tuple[dict[str, Any], list[str]]]:
    """Checa todos os sites vigiados. Retorna [(site, linhas_novas)] dos que mudaram."""
    changed = []
    for watch in memory.radar.list_watches():
        text = fetch_page(watch["url"])
        added = memory.radar.record_check(watch["id"], text)
        if added:
            changed.append((watch, added))
    return changed


def format_changes(changed: list[tuple[dict[str, Any], list[str]]]) -> str:
    parts = []
    for watch, added in changed:
        preview = "\n".join(f"  + {line[:160]}" for line in added[:6])
        more = f"\n  (+{len(added) - 6} linhas)" if len(added) > 6 else ""
        parts.append(f"{watch['name']} mudou: {watch['url']}\n{preview}{more}")
    return "\n\n".join(parts)


def _today():
    return datetime.now(TZ).date()


class RadarWatch(BaseTool):
    name = "radar.watch"
    description = (
        "Passa a vigiar a pagina de um programa/edital: o Cortex checa todo dia e avisa "
        "quando o conteudo muda (ex: inscricoes abriram)."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "nome do programa"},
            "url": {"type": "string", "description": "pagina a vigiar (de preferencia a de inscricoes)"},
        },
        "required": ["name", "url"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        url = args["url"].strip()
        if not url.startswith(("http://", "https://")):
            return ToolResult(ok=False, error="url deve comecar com http:// ou https://")
        watch = ctx.memory.radar.add_watch(args["name"], url)
        text = fetch_page(url)
        ctx.memory.radar.record_check(watch["id"], text)
        if text is None:
            return ToolResult(
                ok=True,
                output=f"Vigiando {watch['name']}, mas a pagina nao abriu agora; tento de novo amanha.",
            )
        return ToolResult(ok=True, output=f"Vigiando {watch['name']} ({url}). Aviso quando mudar.")


class RadarUnwatch(BaseTool):
    name = "radar.unwatch"
    description = "Para de vigiar a pagina de um programa (pelo nome ou url)."
    destructive = False
    schema = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        removed = ctx.memory.radar.remove_watch(args["name"])
        if not removed:
            return ToolResult(ok=False, error=f"nao estou vigiando '{args['name']}'")
        return ToolResult(ok=True, output=f"Parei de vigiar {args['name']}.")


class RadarList(BaseTool):
    name = "radar.list"
    description = "Lista as paginas vigiadas pelo radar e quando mudaram pela ultima vez."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        watches = ctx.memory.radar.list_watches()
        if not watches:
            return ToolResult(ok=True, output="Nenhuma pagina vigiada.")
        lines = []
        for w in watches:
            status = f"mudou em {w['last_changed_at'][:10]}" if w["last_changed_at"] else "sem mudancas"
            if w["last_error"]:
                status += f" | erro na ultima checagem: {w['last_error']}"
            lines.append(f"- {w['name']}: {w['url']} ({status})")
        return ToolResult(ok=True, output="\n".join(lines))


class RadarCheck(BaseTool):
    name = "radar.check"
    description = "Checa agora todas as paginas vigiadas e mostra o que mudou desde a ultima vez."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        changed = check_watches(ctx.memory)
        if not changed:
            return ToolResult(ok=True, output="Nenhuma pagina vigiada mudou.")
        return ToolResult(ok=True, output=format_changes(changed))


OPP_FIELDS = {
    "organization": {"type": "string"},
    "deadline": {"type": "string", "description": "prazo: YYYY-MM-DD ou relativo ('2 semanas')"},
    "url": {"type": "string"},
    "offer": {"type": "string", "description": "o que o programa oferece"},
    "requirements": {"type": "string"},
    "notes": {"type": "string"},
}


def _opp_fields(args: dict) -> dict:
    fields = {k: args[k] for k in OPP_FIELDS if args.get(k)}
    if fields.get("deadline"):
        fields["deadline"] = resolve_day(fields["deadline"])
    return fields


class OpportunityAdd(BaseTool):
    name = "opportunity.add"
    description = (
        "Registra uma oportunidade (edital, bolsa, programa, fellowship) com prazo. "
        "O Cortex lembra 14, 7 e 2 dias antes do prazo."
    )
    destructive = False
    schema = {"type": "object", "properties": {"title": {"type": "string"}, **OPP_FIELDS}, "required": ["title"]}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            fields = _opp_fields(args)
        except ValueError as e:
            return ToolResult(ok=False, error=f"prazo invalido: {e}")
        opp, created = ctx.memory.radar.add_opportunity(args["title"], source="manual", **fields)
        verb = "registrada" if created else "atualizada"
        return ToolResult(ok=True, output=f"Oportunidade {verb}:\n{format_opportunity(opp, _today())}")


class OpportunityList(BaseTool):
    name = "opportunity.list"
    description = "Lista oportunidades por prazo (padrao: abertas). status: open, applied, dismissed, closed ou 'all'."
    destructive = False
    schema = {"type": "object", "properties": {"status": {"type": "string", "default": "open"}}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        status = args.get("status") or "open"
        opps = ctx.memory.radar.list_opportunities(None if status == "all" else status)
        if not opps:
            return ToolResult(ok=True, output="Nenhuma oportunidade encontrada.")
        today = _today()
        return ToolResult(ok=True, output="\n\n".join(format_opportunity(o, today) for o in opps))


class OpportunityUpdate(BaseTool):
    name = "opportunity.update"
    description = (
        "Atualiza uma oportunidade pelo titulo: marcar como 'applied' (me inscrevi), "
        "'dismissed' (nao vou), 'closed', ou mudar prazo/notas."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "titulo ou organizacao da oportunidade"},
            "status": {"type": "string", "enum": list(STATUSES)},
            **OPP_FIELDS,
        },
        "required": ["title"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        opp = ctx.memory.radar.find_opportunity(args["title"])
        if opp is None:
            return ToolResult(ok=False, error=f"oportunidade '{args['title']}' nao encontrada (ou ambigua)")
        try:
            fields = _opp_fields(args)
            if args.get("status"):
                fields["status"] = args["status"]
            opp = ctx.memory.radar.update_opportunity(opp["id"], **fields)
        except ValueError as e:
            return ToolResult(ok=False, error=str(e))
        return ToolResult(ok=True, output=format_opportunity(opp, _today()))


EXTRACTION_PROMPT = """Voce extrai oportunidades (editais, bolsas, fellowships, programas, \
competicoes, chamadas) de emails. Hoje e {today}.

Responda APENAS com um JSON: uma lista de objetos com as chaves
"title", "organization", "deadline" (YYYY-MM-DD ou null), "url", "offer", "requirements".
Inclua so oportunidades com inscricao/candidatura possivel. Ignore propaganda generica,
recibos e notificacoes. Se nao houver nenhuma, responda [].

EMAILS:
{emails}"""


def parse_opportunities(text: str) -> list[dict[str, Any]]:
    """Extrai a lista JSON da resposta do modelo (tolera ```json e texto em volta)."""
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [d for d in data if isinstance(d, dict) and str(d.get("title") or "").strip()]


class RadarScanEmail(BaseTool):
    name = "radar.scan_email"
    description = (
        "Le newsletters/emails recentes do Gmail, extrai oportunidades (prazo, o que oferece, "
        "requisitos) e registra no radar. Ex de query: 'from:f.inc newer_than:14d', "
        "'subject:(edital OR fellowship OR bolsa) newer_than:7d'."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "default": (
                    "newer_than:7d (edital OR chamada OR bolsa OR inscricoes OR prazo OR fellowship "
                    "OR scholarship OR \"financial aid\" OR application OR apply OR deadline)"
                ),},
            "account": {"type": "string", "description": "conta do Gmail; omita para todas"},
        },
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from cortex.models.local import ChatMessage
        from cortex.tools import gmail

        if ctx.router is None:
            return ToolResult(ok=False, error="radar.scan_email precisa do LLM (rode pelo chat)")
        query = args.get("query") or self.schema["properties"]["query"]["default"]
        try:
            targets = gmail._target_accounts(args.get("account"))
        except gmail.GmailNotAuthorized as e:
            return ToolResult(ok=False, error=str(e))

        emails: list[str] = []
        subjects: list[str] = []
        for account in targets:
            try:
                svc = gmail._service(account)
                refs = svc.users().messages().list(userId="me", q=query, maxResults=MAX_EMAILS_PER_ACCOUNT).execute()
                for ref in refs.get("messages", []):
                    msg = svc.users().messages().get(userId="me", id=ref["id"], format="full").execute()
                    subjects.append(f"{account}: {gmail._header(msg, 'Subject')[:80]}")
                    body = gmail.extract_body(msg.get("payload", {}))[:MAX_EMAIL_CHARS]
                    emails.append(
                        f"--- email {account}:{ref['id']}\nde: {gmail._header(msg, 'From')}\n"
                        f"assunto: {gmail._header(msg, 'Subject')}\ndata: {gmail._header(msg, 'Date')}\n\n{body}"
                    )
            except Exception as e:
                log.warning("radar_scan_account_failed", account=account, error=str(e))
        if not emails:
            return ToolResult(ok=True, output=f"Nenhum email encontrado para: {query}")

        prompt = EXTRACTION_PROMPT.format(today=_today().isoformat(), emails="\n\n".join(emails))
        try:
            result = await ctx.router.route("chat", [ChatMessage(role="user", content=prompt)])
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")

        found = parse_opportunities(result.text)
        lines, today = [], _today()
        for item in found:
            fields = {k: str(item[k]).strip() for k in ("organization", "url", "offer", "requirements") if item.get(k)}
            deadline = item.get("deadline")
            if deadline:
                try:
                    fields["deadline"] = resolve_day(str(deadline))
                except ValueError:
                    pass
            opp, created = ctx.memory.radar.add_opportunity(str(item["title"]).strip(), source="email", **fields)
            lines.append(("NOVA: " if created else "atualizada: ") + format_opportunity(opp, today))
        read = f"Li {len(emails)} emails:\n" + "\n".join(f"  - {s}" for s in subjects)
        if not lines:
            return ToolResult(ok=True, output=read + "\n\nNenhuma oportunidade com inscricao encontrada.")
        return ToolResult(ok=True, output=read + "\n\n" + "\n\n".join(lines))
