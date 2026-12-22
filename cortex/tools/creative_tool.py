"""Tools que geram arquivos: mapa mental, planner para imprimir e imagem.

Tudo vai para ~/cortex-arquivo/<tipo>/ e o caminho volta em meta["files"], para o
Telegram mandar o arquivo e a web oferecer o link.
"""

from __future__ import annotations

import base64
import html
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.llm import LLMUnavailable, generate
from cortex.utils.logging import get_logger

log = get_logger(__name__)

OUTPUT_ROOT = Path.home() / "cortex-arquivo"
WEEKDAYS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "arquivo"


def _output_path(kind: str, name: str, ext: str) -> Path:
    folder = OUTPUT_ROOT / kind
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return folder / f"{stamp}-{_slug(name)}.{ext}"


# ---------------------------------------------------------------- mapa mental

MINDMAP_PROMPT = """Crie um mapa mental sobre: {topic}
{notes}
Responda APENAS com o codigo Mermaid, comecando pela linha "mindmap".
Regras do Mermaid mindmap:
- segunda linha: "  root((Titulo curto))"
- hierarquia so por indentacao (2 espacos por nivel), maximo 4 niveis
- de 4 a 7 ramos principais, 2 a 5 itens por ramo, textos curtos (ate 6 palavras)
- NAO use parenteses, colchetes, chaves, dois-pontos ou aspas dentro dos textos dos itens"""

MINDMAP_HTML = """<!doctype html>
<html lang="pt-br"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
  body {{ margin:0; font-family: system-ui, sans-serif; background:#fff; color:#1f1f1f; }}
  header {{ padding:16px 20px; border-bottom:1px solid #eee; }}
  h1 {{ margin:0; font-size:18px; }} small {{ color:#777; }}
  .mermaid {{ padding:16px; display:flex; justify-content:center; }}
  @media print {{ header small {{ display:none; }} }}
</style></head>
<body>
<header><h1>{title}</h1><small>Gerado pelo Cortex em {when}. Ctrl+P para imprimir/salvar PDF.</small></header>
<pre class="mermaid">
{code}
</pre>
<script type="module">
  import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
  mermaid.initialize({{ startOnLoad: true, theme: "default" }});
</script>
</body></html>
"""


def clean_mindmap(code: str) -> str:
    """Tira cercas ``` e garante que comeca em 'mindmap'."""
    code = re.sub(r"```(?:mermaid)?", "", code).strip()
    start = code.find("mindmap")
    if start < 0:
        raise ValueError("o modelo nao devolveu um mapa mental em Mermaid")
    return code[start:].rstrip()


class MindmapCreate(BaseTool):
    name = "mindmap.create"
    description = (
        "Cria um mapa mental sobre um tema (ou a partir de anotacoes) e salva como pagina HTML "
        "para abrir no navegador ou imprimir. Retorna o caminho do arquivo."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "topic": {"type": "string"},
            "notes": {"type": "string", "description": "conteudo base opcional (resumo, aula, anotacoes)"},
            "open": {"type": "boolean", "default": False, "description": "abrir no navegador do notebook"},
        },
        "required": ["topic"],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        notes = f"Baseie-se nestas anotacoes:\n{args['notes'][:6000]}" if args.get("notes") else ""
        try:
            code = clean_mindmap(await generate(ctx, MINDMAP_PROMPT.format(topic=args["topic"], notes=notes)))
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except ValueError as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")
        path = _output_path("mapas", args["topic"], "html")
        path.write_text(
            MINDMAP_HTML.format(
                title=html.escape(args["topic"]),
                when=datetime.now().strftime("%d/%m/%Y %H:%M"),
                code=html.escape(code),
            ),
            encoding="utf-8",
        )
        if args.get("open"):
            _open(path)
        branches = sum(1 for line in code.splitlines() if re.match(r"^ {4}\S", line))
        return ToolResult(ok=True, output=f"Mapa mental salvo ({branches} ramos): {path}", meta={"files": [str(path)]})


def _open(path: Path) -> None:
    import subprocess

    try:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning("open_failed", error=str(e))


# ---------------------------------------------------------------- planner

PLANNER_CSS = """
  @page { size: A4; margin: 12mm; }
  * { box-sizing: border-box; }
  body { font-family: system-ui, sans-serif; color: #222; margin: 0; padding: 16px; }
  h1 { font-size: 20px; margin: 0 0 4px; } .sub { color: #777; font-size: 12px; margin-bottom: 14px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px; }
  .box { border: 1.5px solid #ddd; border-radius: 10px; padding: 10px 12px; break-inside: avoid; min-height: 150px; }
  .box h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: #7c3aed; margin: 0 0 6px; }
  .box.today { border-color: #7c3aed; }
  ul { margin: 0; padding-left: 0; list-style: none; font-size: 12.5px; line-height: 1.55; }
  li::before { content: "☐ "; color: #999; } li.ev::before { content: "• "; } li.done::before { content: "☑ "; }
  li.dl::before { content: "⚑ "; color: #c2410c; }
  .lines { margin-top: 6px; } .lines div { border-bottom: 1px dotted #ccc; height: 20px; }
  .wide { grid-column: 1 / -1; min-height: 0; }
"""


def _events_between(memory: Any, start: date, end: date) -> dict[str, list[str]]:
    """Eventos por dia (YYYY-MM-DD): banco local + Google Calendar, se autenticado."""
    by_day: dict[str, list[str]] = {}
    rows = memory.store.query(
        "SELECT title, start_at, all_day FROM calendar_events WHERE date(start_at) BETWEEN ? AND ? ORDER BY start_at",
        (start.isoformat(), end.isoformat()),
    )
    seen = set()
    for r in rows:
        day = r["start_at"][:10]
        label = r["title"] if r["all_day"] else f"{_hhmm(r['start_at'])} {r['title']}"
        seen.add((day, r["title"]))
        by_day.setdefault(day, []).append(label)
    try:
        from cortex.tools.google_calendar import GoogleCalendarClient

        client = GoogleCalendarClient()
        if client.has_token():
            tmin = datetime.combine(start, datetime.min.time()).astimezone()
            tmax = datetime.combine(end + timedelta(days=1), datetime.min.time()).astimezone()
            for ev in client.list_events(tmin, tmax):
                day = ev.start_iso[:10] if ev.all_day else datetime.fromisoformat(ev.start_iso).astimezone().date().isoformat()
                if (day, ev.summary) in seen:
                    continue
                label = ev.summary if ev.all_day else f"{_hhmm(ev.start_iso)} {ev.summary}"
                by_day.setdefault(day, []).append(label)
    except Exception as e:
        log.warning("planner_google_events_failed", error=str(e))
    return by_day


def _hhmm(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


def build_planner(memory: Any, start: date, days: int) -> str:
    end = start + timedelta(days=days - 1)
    events = _events_between(memory, start, end)
    deadlines: dict[str, list[str]] = {}
    for opp in memory.radar.list_opportunities("open"):
        if opp["deadline"] and start.isoformat() <= opp["deadline"][:10] <= end.isoformat():
            deadlines.setdefault(opp["deadline"][:10], []).append(f"Prazo: {opp['title']}")
    commitments = [c for c in memory.commitments.list(active_only=True, limit=200)]
    today = date.today()

    boxes = []
    for i in range(days):
        day = start + timedelta(days=i)
        key = day.isoformat()
        items = [f'<li class="dl">{html.escape(d)}</li>' for d in deadlines.get(key, [])]
        items += [f'<li class="ev">{html.escape(e)}</li>' for e in events.get(key, [])]
        for t in memory.focus.list_day(key):
            items.append(f'<li class="{"done" if t["done_at"] else ""}">{html.escape(t["title"])}</li>')
        items += [
            f"<li>{html.escape(c['title'])}</li>"
            for c in commitments
            if c["due_date"] and c["due_date"][:10] == key
        ]
        blank = max(0, 5 - len(items))
        boxes.append(
            f'<div class="box{" today" if day == today else ""}"><h2>{WEEKDAYS[day.weekday()]} {day.strftime("%d/%m")}</h2>'
            f'<ul>{"".join(items)}</ul><div class="lines">{"<div></div>" * blank}</div></div>'
        )

    undated = [c for c in commitments if not c["due_date"]][:10]
    extra = ""
    if undated:
        extra = '<div class="box wide"><h2>Pendências sem data</h2><ul>' + "".join(
            f"<li>{html.escape(c['title'])}</li>" for c in undated
        ) + "</ul></div>"
    extra += '<div class="box wide"><h2>Notas</h2><div class="lines">' + "<div></div>" * 6 + "</div></div>"

    title = "Planner do dia" if days == 1 else f"Planner da semana {start.strftime('%d/%m')} a {end.strftime('%d/%m')}"
    return (
        f'<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>{title}</title>'
        f"<style>{PLANNER_CSS}</style></head><body><h1>{title}</h1>"
        f'<div class="sub">Gerado pelo Cortex em {datetime.now().strftime("%d/%m/%Y %H:%M")} · Ctrl+P para imprimir ou salvar PDF</div>'
        f'<div class="grid">{"".join(boxes)}{extra}</div></body></html>'
    )


class PlannerCreate(BaseTool):
    name = "planner.create"
    description = (
        "Gera um planner para imprimir (HTML, Ctrl+P vira PDF) com eventos da agenda, tarefas de "
        "foco, compromissos e prazos do radar. kind='semana' (padrao) ou 'dia'."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["semana", "dia"], "default": "semana"},
            "start": {"type": "string", "description": "inicio: 'hoje', 'amanha' ou YYYY-MM-DD (semana comeca na segunda)"},
            "open": {"type": "boolean", "default": False},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from cortex.tools.focus_tool import resolve_day

        kind = args.get("kind") or "semana"
        try:
            start = date.fromisoformat(resolve_day(args.get("start") or ("hoje")))
        except ValueError as e:
            return ToolResult(ok=False, error=f"data invalida: {e}")
        days = 1
        if kind == "semana":
            start -= timedelta(days=start.weekday())
            days = 7
        path = _output_path("planners", f"{kind}-{start.isoformat()}", "html")
        path.write_text(build_planner(ctx.memory, start, days), encoding="utf-8")
        if args.get("open"):
            _open(path)
        return ToolResult(ok=True, output=f"Planner salvo: {path}", meta={"files": [str(path)]})


# ---------------------------------------------------------------- imagem

IMAGE_MODELS = ("gemini-3.1-flash-image", "gemini-2.5-flash-image")


class ImageGenerate(BaseTool):
    name = "image.generate"
    description = "Gera uma imagem a partir de uma descricao (Gemini) e salva como PNG."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"prompt": {"type": "string", "description": "descricao detalhada da imagem"}},
        "required": ["prompt"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            return ToolResult(ok=False, error="GEMINI_API_KEY nao definida")
        payload = {
            "contents": [{"parts": [{"text": args["prompt"]}]}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
        }
        last_error = ""
        for model in IMAGE_MODELS:
            try:
                r = httpx.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": key}, json=payload, timeout=90,
                )
                data = r.json()
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
                continue
            if "error" in data:
                err = data["error"]
                last_error = (
                    "a cota gratuita do Gemini nao inclui geracao de imagem; ative o faturamento "
                    "em aistudio.google.com para liberar"
                    if err.get("code") == 429 else f"{err.get('code')}: {err.get('message', '')[:150]}"
                )
                continue
            for part in data.get("candidates", [{}])[0].get("content", {}).get("parts", []):
                if "inlineData" in part:
                    path = _output_path("imagens", args["prompt"], "png")
                    path.write_bytes(base64.b64decode(part["inlineData"]["data"]))
                    return ToolResult(ok=True, output=f"Imagem salva: {path}", meta={"files": [str(path)]})
            last_error = "o modelo nao devolveu imagem"
        return ToolResult(ok=False, error=f"nao consegui gerar a imagem: {last_error}")


# ---------------------------------------------------------------- planilha

EXPORTS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    # fonte -> (SQL, [(coluna, titulo)])
    "financas": (
        "SELECT occurred_at, kind, category, description, amount FROM transactions ORDER BY occurred_at",
        [("occurred_at", "Data"), ("kind", "Tipo"), ("category", "Categoria"), ("description", "Descricao"), ("amount", "Valor (R$)")],
    ),
    "contatos": (
        "SELECT name, organization, context, email, next_step, next_step_due, last_contact_at, awaiting_reply_since FROM contacts ORDER BY name",
        [("name", "Nome"), ("organization", "Organizacao"), ("context", "Onde conheceu"), ("email", "Email"),
         ("next_step", "Proximo passo"), ("next_step_due", "Data"), ("last_contact_at", "Ultimo contato"),
         ("awaiting_reply_since", "Esperando resposta desde")],
    ),
    "oportunidades": (
        "SELECT title, organization, deadline, status, offer, requirements, url FROM opportunities ORDER BY deadline IS NULL, deadline",
        [("title", "Oportunidade"), ("organization", "Organizacao"), ("deadline", "Prazo"), ("status", "Status"),
         ("offer", "Oferece"), ("requirements", "Requisitos"), ("url", "Link")],
    ),
    "flashcards": (
        "SELECT deck, front, back, due_date, repetitions, lapses FROM flashcards ORDER BY deck, due_date",
        [("deck", "Baralho"), ("front", "Pergunta"), ("back", "Resposta"), ("due_date", "Proxima revisao"),
         ("repetitions", "Acertos seguidos"), ("lapses", "Erros")],
    ),
    "foco": (
        "SELECT day, position, title, done_at FROM focus_tasks ORDER BY day DESC, position",
        [("day", "Dia"), ("position", "#"), ("title", "Tarefa"), ("done_at", "Feita em")],
    ),
    "diario": (
        "SELECT created_at, project, tested, result, next_step FROM lab_entries ORDER BY created_at",
        [("created_at", "Data"), ("project", "Projeto"), ("tested", "O que testei"), ("result", "Resultado"), ("next_step", "Proximo passo")],
    ),
}

CUSTOM_SHEET_PROMPT = """Monte uma planilha para: {description}
Hoje e {today}. Responda APENAS com JSON:
{{"title": "nome curto", "columns": ["Col A", "Col B", ...],
  "rows": [[...], [...]], "notes": "instrucoes curtas de uso (opcional)"}}
Regras: 5 a 30 linhas de exemplo/estrutura uteis; numeros como numeros (nao texto);
pode usar formulas do Excel em ingles comecando com "=" (ex: "=SUM(C2:C10)"), referenciando
as celulas certas sabendo que a linha 1 e o cabecalho."""


def write_xlsx(path: Path, sheets: list[tuple[str, list[str], list[list[Any]]]]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    header_fill = PatternFill("solid", fgColor="7C3AED")
    for title, columns, rows in sheets:
        ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "", title)[:31] or "Planilha")
        ws.append(columns)
        for row in rows:
            ws.append(list(row) + [None] * (len(columns) - len(row)))
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center")
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = ws.dimensions
        for i, col in enumerate(columns, start=1):
            values = [str(col)] + [str(r[i - 1]) for r in rows if i - 1 < len(r) and r[i - 1] is not None]
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, max(len(v) for v in values) + 2))
    wb.save(path)


def _finance_summary(memory: Any) -> tuple[str, list[str], list[list[Any]]]:
    rows = memory.store.query(
        "SELECT category, SUM(CASE WHEN kind='expense' THEN amount ELSE 0 END) AS gastos, "
        "SUM(CASE WHEN kind='income' THEN amount ELSE 0 END) AS receitas FROM transactions GROUP BY category ORDER BY gastos DESC"
    )
    data = [[r["category"] or "(sem categoria)", r["gastos"], r["receitas"]] for r in rows]
    n = len(data) + 1
    data.append(["TOTAL", f"=SUM(B2:B{n})", f"=SUM(C2:C{n})"])
    data.append(["SALDO", f"=C{n + 1}-B{n + 1}", None])
    return "Resumo", ["Categoria", "Gastos (R$)", "Receitas (R$)"], data


class SpreadsheetCreate(BaseTool):
    name = "spreadsheet.create"
    description = (
        "Gera uma planilha Excel (.xlsx). source exporta dados do Cortex: financas, contatos, "
        "oportunidades, flashcards, foco, diario. source='custom' cria uma planilha nova a partir "
        "de description (ex: 'controle de estudos para o ENEM', 'orcamento mensal')."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "source": {"type": "string", "enum": [*EXPORTS, "custom"]},
            "description": {"type": "string", "description": "o que a planilha custom deve ter"},
            "open": {"type": "boolean", "default": False},
        },
        "required": ["source"],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        import json

        source = args["source"]
        if source in EXPORTS:
            sql, cols = EXPORTS[source]
            rows = [[r[k] for k, _ in cols] for r in ctx.memory.store.query(sql)]
            sheets = [(source.capitalize(), [t for _, t in cols], rows)]
            if source == "financas":
                sheets.append(_finance_summary(ctx.memory))
            name, summary = source, f"{len(rows)} linhas exportadas"
        elif source == "custom":
            if not args.get("description"):
                return ToolResult(ok=False, error="descreva a planilha em 'description'")
            try:
                reply = await generate(ctx, CUSTOM_SHEET_PROMPT.format(
                    description=args["description"], today=date.today().isoformat()
                ))
                match = re.search(r"\{.*\}", reply, flags=re.DOTALL)
                spec = json.loads(match.group(0)) if match else {}
            except LLMUnavailable as e:
                return ToolResult(ok=False, error=str(e))
            except (json.JSONDecodeError, Exception) as e:
                return ToolResult(ok=False, error=f"o modelo nao devolveu uma planilha valida: {e}")
            columns = [str(c) for c in spec.get("columns") or []]
            if not columns:
                return ToolResult(ok=False, error="o modelo nao devolveu colunas; tente descrever melhor")
            rows = [r if isinstance(r, list) else [r] for r in spec.get("rows") or []]
            sheets = [(spec.get("title") or "Planilha", columns, rows)]
            if spec.get("notes"):
                sheets.append(("Como usar", ["Instrucoes"], [[line] for line in str(spec["notes"]).splitlines() if line.strip()]))
            name, summary = spec.get("title") or args["description"], f"{len(columns)} colunas, {len(rows)} linhas"
        else:
            return ToolResult(ok=False, error=f"source invalida: {source}")

        path = _output_path("planilhas", name, "xlsx")
        write_xlsx(path, sheets)
        if args.get("open"):
            _open(path)
        return ToolResult(ok=True, output=f"Planilha salva ({summary}): {path}", meta={"files": [str(path)]})
