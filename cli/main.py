"""Entry point do binario `cortex`."""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from cortex.config import load_config
from cortex.memory.facade import Memory
from cortex.models.registry import ModelRegistry
from cortex.nucleus.loop import CortexLoop
from cortex.nucleus.router import Router
from cortex.tools.registry import register_defaults
from cortex.utils.database import backup_database, restore_database, validate_database
from cortex.utils.logging import configure_logging, get_logger

app = typer.Typer(
    name="cortex",
    help="Assistente pessoal hibrido, governado e offline-first.",
    no_args_is_help=True,
    add_completion=False,
)

console = Console()


@app.command()
def backup(
    destination: Path = typer.Argument(None, help="Arquivo de destino do backup"),
) -> None:
    """Cria uma copia consistente do banco SQLite."""
    cfg = load_config()
    source = Path(cfg.database.path).expanduser()
    if destination is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = source.with_name(f"{source.stem}-{stamp}.sqlite3")
    try:
        result = backup_database(source, destination)
    except Exception as exc:
        console.print(f"[red]Backup falhou: {exc}[/red]")
        raise typer.Exit(code=1)
    console.print(f"Backup criado: {result}")


@app.command()
def restore(
    source: Path = typer.Argument(..., help="Arquivo SQLite de backup"),
    yes: bool = typer.Option(False, "--yes", help="Confirma sem prompt interativo"),
) -> None:
    """Restaura o banco a partir de um backup validado."""
    cfg = load_config()
    destination = Path(cfg.database.path).expanduser()
    if not yes and not typer.confirm(
        f"Feche o Cortex. Restaurar {source} sobre {destination}? Um backup atual sera criado."
    ):
        raise typer.Abort()
    try:
        validate_database(source)
        if destination.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            safety_copy = destination.with_name(f"{destination.stem}-before-restore-{stamp}.sqlite3")
            backup_database(destination, safety_copy)
            console.print(f"Backup de seguranca: {safety_copy}")
        result = restore_database(source, destination)
    except Exception as exc:
        console.print(f"[red]Restore falhou: {exc}[/red]")
        raise typer.Exit(code=1)
    console.print(f"Banco restaurado: {result}")


def _bootstrap():
    cfg = load_config()
    configure_logging(cfg.app.log_file, cfg.app.log_level)
    log = get_logger("cli")
    log.info("cortex_bootstrap", version=cfg.app.version)

    memory = Memory(cfg.database.path)
    registry = ModelRegistry(cfg)
    router = Router(cfg, registry)
    register_defaults()
    loop = CortexLoop(cfg, memory, registry, router)
    return cfg, memory, registry, router, loop


@app.command()
def repl() -> None:
    """Abre o REPL interativo do Cortex."""
    from cli.repl import run_repl

    cfg, memory, registry, router, loop = _bootstrap()
    try:
        asyncio.run(run_repl(loop))
    finally:
        memory.close()


@app.command()
def ask(
    text: str = typer.Argument(..., help="Pergunta unica, sem entrar no REPL"),
    auto_confirm: bool = typer.Option(False, "--auto-confirm", help="Executa tools destrutivas sem pedir confirmacao"),
) -> None:
    """Faz uma pergunta unica e imprime a resposta."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        async def _run():
            sid = memory.sessions.create(title="cli-ask")
            result = await loop.run_turn(sid, text, auto_confirm=auto_confirm)
            console.print(result.final_text)
            if result.tool_calls:
                console.print("\n[dim]tools executadas:[/dim]")
                for tc in result.tool_calls:
                    flag = "OK" if tc["ok"] else "FAIL"
                    console.print(f"  [{flag}] {tc['tool']}")
            if result.dry_runs_pending:
                console.print("\n[yellow]dry-runs pendentes (nao executados):[/yellow]")
                for p in result.dry_runs_pending:
                    console.print(f"  {p.description}")

        asyncio.run(_run())
    finally:
        memory.close()


@app.command("providers")
def providers_cmd(
    test: bool = typer.Option(False, "--test", help="Testa cada provider com uma chamada curta"),
) -> None:
    """Lista providers e status."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        table = Table(title="Providers")
        table.add_column("nome")
        table.add_column("enabled")
        table.add_column("disponivel")
        table.add_column("motivo")

        for s in registry.status():
            table.add_row(
                s.name,
                "sim" if s.enabled else "nao",
                "sim" if s.available else "nao",
                s.reason or "",
            )
        console.print(table)

        if test:
            console.print("\n[bold]testando providers...[/bold]")

            async def _test():
                from cortex.models.local import ChatMessage

                msgs = [ChatMessage(role="user", content="Diga apenas: ok")]
                for s in registry.status():
                    if not s.available:
                        console.print(f"  {s.name}: pulando ({s.reason})")
                        continue
                    try:
                        text = await registry.chat_with(s.name, msgs, temperature=0.1)
                        console.print(f"  {s.name}: OK -> {text.strip()[:40]}")
                    except Exception as e:
                        console.print(f"  {s.name}: FALHOU -> {type(e).__name__}: {str(e)[:80]}")

            asyncio.run(_test())
    finally:
        memory.close()


@app.command("tools")
def tools_cmd() -> None:
    """Lista tools registradas."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        table = Table(title="Tools")
        table.add_column("nome")
        table.add_column("destrutiva")
        table.add_column("descricao")
        for t in loop.tool_registry.all():
            table.add_row(
                t.name,
                "sim" if t.destructive else "nao",
                t.description[:70],
            )
        console.print(table)
    finally:
        memory.close()


@app.command("audit")
def audit_cmd(
    limit: int = typer.Option(20, "--limit", "-n", help="Quantas entradas mostrar"),
    decision: str = typer.Option(None, "--decision", help="Filtrar por decisao (allow|deny|dry_run)"),
) -> None:
    """Mostra a trilha de auditoria."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        if decision:
            rows = loop.authorizer.store.query(
                "SELECT * FROM audit WHERE decision = ? ORDER BY ts DESC LIMIT ?",
                (decision, limit),
            )
        else:
            rows = loop.authorizer.store.query(
                "SELECT * FROM audit ORDER BY ts DESC LIMIT ?",
                (limit,),
            )
        table = Table(title="Auditoria")
        table.add_column("ts")
        table.add_column("tool")
        table.add_column("decision")
        table.add_column("motivo")
        for r in rows:
            table.add_row(r["ts"][:19], r["tool"], r["decision"], (r["reason"] or "")[:60])
        console.print(table)
    finally:
        memory.close()


@app.command("usage")
def usage_cmd(
    month: str = typer.Option(None, "--month", help="Mes no formato YYYY-MM"),
) -> None:
    """Mostra tokens e custo estimado por provider."""
    cfg = load_config()
    memory = Memory(cfg.database.path)
    try:
        selected_month = month or datetime.now().strftime("%Y-%m")
        if len(selected_month) != 7 or selected_month[4] != "-":
            console.print("[red]Use o formato YYYY-MM[/red]")
            raise typer.Exit(code=2)
        rows = memory.store.query(
            """SELECT provider, SUM(prompt_tokens) AS prompt_tokens,
                      SUM(completion_tokens) AS completion_tokens,
                      SUM(total_tokens) AS total_tokens, SUM(cost_usd) AS cost_usd
               FROM usage WHERE ts LIKE ? GROUP BY provider ORDER BY cost_usd DESC""",
            (f"{selected_month}-%",),
        )
        table = Table(title=f"Uso por provider - {selected_month}")
        table.add_column("provider")
        table.add_column("prompt tokens", justify="right")
        table.add_column("completion tokens", justify="right")
        table.add_column("total tokens", justify="right")
        table.add_column("custo USD", justify="right")
        for row in rows:
            table.add_row(
                row["provider"],
                str(row["prompt_tokens"] or 0),
                str(row["completion_tokens"] or 0),
                str(row["total_tokens"] or 0),
                f"${row['cost_usd'] or 0:.4f}",
            )
        console.print(table)
    finally:
        memory.close()


@app.command("sessions")
def sessions_cmd(
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """Lista sessoes."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        table = Table(title="Sessoes")
        table.add_column("id")
        table.add_column("created")
        table.add_column("updated")
        table.add_column("title")
        for s in memory.sessions.list(limit=limit):
            table.add_row(
                s["id"][:8],
                s["created_at"][:19],
                s["updated_at"][:19],
                (s.get("title") or "")[:40],
            )
        console.print(table)
    finally:
        memory.close()


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="host do servidor"),
    port: int = typer.Option(8765, "--port", "-p", help="porta do servidor"),
    reload: bool = typer.Option(False, "--reload", help="recarrega automaticamente em dev"),
) -> None:
    """Sobe o servidor HTTP do Cortex (FastAPI + uvicorn)."""
    try:
        import uvicorn
    except ImportError:
        console.print("[red]uvicorn nao instalado. Rode: pip install 'uvicorn[standard]'[/red]")
        raise typer.Exit(code=1)

    console.print(f"[cyan]Cortex server[/cyan] em [bold]http://{host}:{port}[/bold]")
    console.print(f"[dim]docs:[/dim] [cyan]http://{host}:{port}/docs[/cyan]")
    console.print("[dim]Ctrl+C para parar[/dim]")
    console.print()

    uvicorn.run(
        "server.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


calendar_app = typer.Typer(help="Comandos de calendario (local + Google).", no_args_is_help=True)
app.add_typer(calendar_app, name="calendar")


@calendar_app.command("auth")
def calendar_auth() -> None:
    """Autentica no Google Calendar (abre navegador na primeira vez)."""
    from cortex.tools.google_calendar import GoogleCalendarClient, GoogleCalendarNotConfigured

    client = GoogleCalendarClient()
    if not client.is_configured():
        console.print("[red]credenciais nao encontradas em data/google_credentials.json[/red]")
        raise typer.Exit(code=1)

    console.print("[cyan]Abrindo navegador para autorizar...[/cyan]")
    try:
        # forca fluxo interativo
        client._load_credentials(allow_interactive=True)
        console.print("[green]Autorizado. Token salvo em data/google_token.json[/green]")
    except Exception as e:
        console.print(f"[red]erro: {type(e).__name__}: {e}[/red]")
        raise typer.Exit(code=1)


email_app = typer.Typer(help="Gmail (somente leitura).", no_args_is_help=True)
app.add_typer(email_app, name="email")


@email_app.command("auth")
def email_auth() -> None:
    """Adiciona uma conta de Gmail (somente leitura). Rode uma vez por conta."""
    from cortex.tools import gmail

    console.print("[cyan]Abrindo navegador: escolha a conta a adicionar...[/cyan]")
    try:
        account = gmail.authorize()
    except Exception as e:
        console.print(f"[red]erro: {type(e).__name__}: {e}[/red]")
        raise typer.Exit(code=1)
    console.print(f"[green]{account} autorizada.[/green] Contas: {', '.join(gmail.accounts())}")


@email_app.command("list")
def email_list() -> None:
    """Lista as contas de Gmail autorizadas."""
    from cortex.tools import gmail

    found = gmail.accounts()
    if not found:
        console.print("nenhuma conta. Rode `cortex email auth`.")
    for account in found:
        console.print(f"- {account}")


@email_app.command("remove")
def email_remove(account: str) -> None:
    """Remove o acesso do Cortex a uma conta (apaga o token local)."""
    from cortex.tools import gmail

    if gmail.remove(account):
        console.print(f"[green]{account} removida.[/green]")
    else:
        console.print(f"[yellow]{account} nao estava autorizada.[/yellow]")


@calendar_app.command("status")
def calendar_status() -> None:
    """Mostra o status do calendario (local + Google)."""
    from cortex.config import load_config
    from cortex.memory.facade import Memory
    from cortex.tools.google_calendar import GoogleCalendarClient

    cfg = load_config()
    mem = Memory(cfg.database.path)

    try:
        local_count = mem.store.query_one("SELECT COUNT(*) AS n FROM calendar_events")["n"]
    except Exception:
        local_count = 0

    console.print(f"[cyan]Eventos locais:[/cyan] {local_count}")

    gc = GoogleCalendarClient()
    if not gc.is_configured():
        console.print("[yellow]Google: nao configurado (falta data/google_credentials.json)[/yellow]")
    elif not gc.has_token():
        console.print("[yellow]Google: configurado, mas sem token. Rode `cortex calendar auth`[/yellow]")
    else:
        console.print("[green]Google: autenticado[/green]")

    mem.close()


@calendar_app.command("sync")
def calendar_sync(
    days_ahead: int = typer.Option(30, "--days", "-d", help="quantos dias buscar"),
) -> None:
    """Sincroniza eventos do Google para o banco local."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    from cortex.config import load_config
    from cortex.memory.facade import Memory
    from cortex.tools.google_calendar import GoogleCalendarClient

    cfg = load_config()
    mem = Memory(cfg.database.path)

    gc = GoogleCalendarClient()
    if not gc.has_token():
        console.print("[red]sem token Google. Rode `cortex calendar auth` primeiro.[/red]")
        mem.close()
        raise typer.Exit(code=1)

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days_ahead)

    try:
        events = gc.list_events(time_min=now, time_max=end, max_results=250)
    except Exception as e:
        console.print(f"[red]erro ao listar: {type(e).__name__}: {e}[/red]")
        mem.close()
        raise typer.Exit(code=1)

    inserted = 0
    updated = 0
    for ev in events:
        # verifica se ja existe por (source=google, external_id=ev.id)
        existing = mem.store.query_one(
            "SELECT id FROM calendar_events WHERE source = 'google' AND external_id = ?",
            (ev.id,),
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        if existing:
            mem.store.execute(
                """
                UPDATE calendar_events
                SET title = ?, description = ?, location = ?, start_at = ?, end_at = ?, all_day = ?, updated_at = ?
                WHERE id = ?
                """,
                (ev.summary, ev.description, ev.location, ev.start_iso, ev.end_iso, 1 if ev.all_day else 0, now_iso, existing["id"]),
            )
            updated += 1
        else:
            import uuid
            mem.store.execute(
                """
                INSERT INTO calendar_events
                  (id, title, description, location, start_at, end_at, all_day, source, external_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'google', ?, ?, ?)
                """,
                (str(uuid.uuid4()), ev.summary, ev.description, ev.location, ev.start_iso, ev.end_iso, 1 if ev.all_day else 0, ev.id, now_iso, now_iso),
            )
            inserted += 1

    console.print(f"[green]Sincronizados {len(events)} eventos: {inserted} novos, {updated} atualizados[/green]")
    mem.close()


@app.command()
def scheduler() -> None:
    """Roda o scheduler em foreground (dispara timers e reminders)."""
    import asyncio
    from cortex.scheduler.service import SchedulerService

    cfg, memory, registry, router, loop = _bootstrap()

    async def _run():
        sched = SchedulerService(memory, check_interval=30.0, sound_enabled=True)
        await sched.start()
        console.print("[cyan]Scheduler rodando. Ctrl+C para parar.[/cyan]")
        try:
            while True:
                await asyncio.sleep(3600)
        except asyncio.CancelledError:
            pass
        finally:
            await sched.stop()
            memory.close()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        console.print()
        console.print("[dim]scheduler parado[/dim]")


@app.command()
def doctor() -> None:
    """Diagnostico rapido: providers, tools, memoria, calendario."""
    from cortex.tools.google_calendar import GoogleCalendarClient
    from rich.table import Table

    cfg, memory, registry, router, loop = _bootstrap()

    console.print("[bold cyan]Cortex - diagnostico[/bold cyan]")
    console.print(f"[dim]versao:[/dim] {cfg.app.version}")
    console.print()

    try:
        validate_database(Path(cfg.database.path).expanduser())
        console.print("[bold]Banco SQLite:[/bold] [green]integridade OK[/green]")
    except Exception as e:
        console.print(f"[bold]Banco SQLite:[/bold] [red]erro: {e}[/red]")

    # providers
    console.print("[bold]Providers[/bold]")
    table = Table(show_header=False, box=None)
    for s in registry.status():
        flag = "[green]OK[/green]" if s.available else "[red]X [/red]"
        table.add_row(flag, s.name, s.reason or "")
    console.print(table)
    console.print()

    # tools
    tools = loop.tool_registry.all()
    console.print(f"[bold]Tools registradas:[/bold] {len(tools)}")
    for t in tools:
        mark = "[red]D[/red]" if t.destructive else "[green]S[/green]"
        console.print(f"  {mark} {t.name}")
    console.print()

    # memoria
    try:
        sessions = len(memory.sessions.list(limit=1000))
        projects = len(memory.projects.list(limit=1000))
        console.print(f"[bold]Memoria:[/bold] {sessions} sessoes, {projects} projetos")
    except Exception as e:
        console.print(f"[red]memoria com erro: {e}[/red]")

    # calendario
    gc = GoogleCalendarClient()
    if not gc.is_configured():
        console.print("[bold]Google Calendar:[/bold] [dim]nao configurado[/dim]")
    elif not gc.has_token():
        console.print("[bold]Google Calendar:[/bold] [yellow]configurado, sem token. Rode `cortex calendar auth`[/yellow]")
    else:
        console.print("[bold]Google Calendar:[/bold] [green]autenticado[/green]")

    # timers/reminders ativos
    timers = memory.store.query(
        "SELECT COUNT(*) AS n FROM timers WHERE fired = 0 AND cancelled = 0"
    )[0]["n"]
    reminders = memory.store.query(
        "SELECT COUNT(*) AS n FROM reminders WHERE fired = 0 AND cancelled = 0"
    )[0]["n"]
    console.print(f"[bold]Agendamentos ativos:[/bold] {timers} timers, {reminders} reminders")

    memory.close()


@app.command()
def voice(
    no_vosk: bool = typer.Option(False, "--no-vosk", help="Desativa o fallback Vosk"),
    vosk: bool = typer.Option(False, "--vosk", help="Habilita fallback offline Vosk"),
    threshold: float = typer.Option(0.5, "--threshold", help="Wake word threshold (default: 0.5)"),
    language: str = typer.Option("pt", "--language", help="Idioma (default: pt)"),
) -> None:
    """Inicia o daemon de voz do Cortex."""
    from cortex.voice.daemon import VoiceDaemon

    use_vosk = vosk or not no_vosk

    if not use_vosk:
        console.print("[yellow]Modo low-RAM ativado[/yellow]")
        console.print("[dim]Whisper remoto, sem fallback offline Vosk[/dim]")
    else:
        console.print("[cyan]Fallback offline Vosk habilitado sob demanda[/cyan]")

    daemon = VoiceDaemon(
        wake_threshold=threshold,
        language=language,
        mode="default",
        use_vosk=use_vosk,
    )

    def _signal_handler(signum, frame):
        console.print("\n[dim]Parando daemon...[/dim]")
        daemon.stop()
        sys.exit(0)

    import signal
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    try:
        daemon.start()
    except KeyboardInterrupt:
        daemon.stop()


inbox_app = typer.Typer(help="Comandos de inbox.", no_args_is_help=True)
app.add_typer(inbox_app, name="inbox")


@inbox_app.command("add")
def inbox_add_cmd(content: str = typer.Argument(..., help="Conteúdo do item")) -> None:
    """Adiciona um item ao inbox."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        item_id = memory.inbox.add(content)
        console.print(f"[green]Item adicionado (ID: {item_id})[/green]")
    finally:
        memory.close()


@inbox_app.command("list")
def inbox_list_cmd(
    status: str = typer.Option(None, "--status", help="Filtrar por status (pending/processed/archived)"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """Lista itens do inbox."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        items = memory.inbox.list(status=status, limit=limit)

        if not items:
            console.print("[dim]Nenhum item encontrado.[/dim]")
            return

        table = Table(title=f"Inbox ({len(items)} itens)")
        table.add_column("ID", max_width=8)
        table.add_column("Status")
        table.add_column("Tipo")
        table.add_column("Conteúdo", max_width=50)

        for item in items:
            table.add_row(
                item["id"][:8],
                item["status"],
                item["kind"],
                item["content"][:50],
            )
        console.print(table)
    finally:
        memory.close()


commitments_app = typer.Typer(help="Comandos de commitments.", no_args_is_help=True)
app.add_typer(commitments_app, name="commitments")


@commitments_app.command("add")
def commitment_add_cmd(
    title: str = typer.Argument(..., help="Título do commitment"),
    description: str = typer.Option(None, "--description", "-d"),
    due_date: str = typer.Option(None, "--due", help="Data limite (ISO format)"),
) -> None:
    """Adiciona um commitment."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        cid = memory.commitments.add(title, description, due_date)
        console.print(f"[green]Commitment adicionado (ID: {cid})[/green]")
    finally:
        memory.close()


@commitments_app.command("list")
def commitment_list_cmd(
    status: str = typer.Option(None, "--status", help="Filtrar por status"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """Lista commitments."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        items = memory.commitments.list(status=status, limit=limit)

        if not items:
            console.print("[dim]Nenhum commitment encontrado.[/dim]")
            return

        table = Table(title=f"Commitments ({len(items)})")
        table.add_column("ID", max_width=8)
        table.add_column("Título", max_width=30)
        table.add_column("Status")
        table.add_column("Due")

        for item in items:
            table.add_row(
                item["id"][:8],
                item["title"][:30],
                item["status"],
                item["due_date"] or "-",
            )
        console.print(table)
    finally:
        memory.close()


finance_app = typer.Typer(help="Comandos de finanças.", no_args_is_help=True)
app.add_typer(finance_app, name="finance")


@finance_app.command("add")
def finance_add_cmd(
    amount: float = typer.Argument(..., help="Valor"),
    kind: str = typer.Argument(..., help="Tipo (income/expense)"),
    description: str = typer.Option(None, "--description", "-d"),
    category: str = typer.Option(None, "--category", "-c"),
) -> None:
    """Adiciona uma transação."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        tx_id = memory.finance.add(amount, kind, description, category)
        console.print(f"[green]Transação registrada (ID: {tx_id})[/green]")
    finally:
        memory.close()


@finance_app.command("report")
def finance_report_cmd(
    month: str = typer.Option(None, "--month", "-m", help="Mês (YYYY-MM)"),
) -> None:
    """Gera relatório financeiro."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        summary = memory.finance.get_summary(month=month)

        console.print(f"[bold cyan]Relatório Financeiro[/bold cyan]")
        if month:
            console.print(f"[dim]{month}[/dim]\n")

        console.print(f"[green]Renda:[/green] R${summary['total_income']:.2f}")
        console.print(f"[red]Despesas:[/red] R${summary['total_expense']:.2f}")
        console.print(f"[cyan]Saldo:[/cyan] R${summary['total_income'] - summary['total_expense']:.2f}\n")

        if summary["by_category"]:
            console.print("[bold]Por Categoria:[/bold]")
            for cat, total in sorted(summary["by_category"].items(), key=lambda x: -x[1]):
                console.print(f"  {cat}: R${total:.2f}")
    finally:
        memory.close()


ideas_app = typer.Typer(help="Comandos de ideias.", no_args_is_help=True)
app.add_typer(ideas_app, name="ideas")


@ideas_app.command("add")
def idea_add_cmd(
    title: str = typer.Argument(..., help="Título da ideia"),
    description: str = typer.Option(None, "--description", "-d"),
    stage: str = typer.Option("seed", "--stage", "-s", help="Estágio (seed/validating/executing/archived)"),
) -> None:
    """Adiciona uma ideia."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        idea_id = memory.ideas.add(title, description, stage)
        console.print(f"[green]Ideia adicionada (ID: {idea_id})[/green]")
    finally:
        memory.close()


@ideas_app.command("list")
def idea_list_cmd(
    stage: str = typer.Option(None, "--stage", "-s", help="Filtrar por estágio"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """Lista ideias."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        items = memory.ideas.list(stage=stage, limit=limit)

        if not items:
            console.print("[dim]Nenhuma ideia encontrada.[/dim]")
            return

        table = Table(title=f"Ideias ({len(items)})")
        table.add_column("ID", max_width=8)
        table.add_column("Título", max_width=30)
        table.add_column("Estágio")
        table.add_column("Descrição", max_width=40)

        for item in items:
            table.add_row(
                item["id"][:8],
                item["title"][:30],
                item["stage"],
                (item["description"] or "")[:40],
            )
        console.print(table)
    finally:
        memory.close()


learning_app = typer.Typer(help="Comandos de learning plans.", no_args_is_help=True)
app.add_typer(learning_app, name="learning")


@learning_app.command("create")
def learning_create_cmd(
    title: str = typer.Argument(..., help="Título do plano"),
    description: str = typer.Option(None, "--description", "-d"),
    objective: str = typer.Option(None, "--objective", "-o"),
    total_minutes: int = typer.Option(None, "--minutes", "-m"),
) -> None:
    """Cria um learning plan."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        plan_id = memory.learning.create_plan(title, description, objective, total_minutes)
        console.print(f"[green]Learning plan criado (ID: {plan_id})[/green]")
    finally:
        memory.close()


@learning_app.command("list")
def learning_list_cmd(
    status: str = typer.Option(None, "--status", "-s", help="Filtrar por status"),
) -> None:
    """Lista learning plans."""
    cfg, memory, registry, router, loop = _bootstrap()
    try:
        plans = memory.learning.list_plans(status=status)

        if not plans:
            console.print("[dim]Nenhum learning plan encontrado.[/dim]")
            return

        table = Table(title=f"Learning Plans ({len(plans)})")
        table.add_column("ID", max_width=8)
        table.add_column("Título", max_width=30)
        table.add_column("Status")
        table.add_column("Progresso")

        for p in plans:
            progress = f"{p['minutes_completed']}/{p['total_minutes_planned']}min" if p["total_minutes_planned"] else "-"
            table.add_row(
                p["id"][:8],
                p["title"][:30],
                p["current_stage"],
                progress,
            )
        console.print(table)
    finally:
        memory.close()


if __name__ == "__main__":
    app()
