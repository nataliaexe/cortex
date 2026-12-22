"""Scheduler em background.

Checa timers e reminders a cada N segundos. Quando vence, dispara
notificacao desktop + som (opcional), marca como fired.

Pode rodar:
  - Como task asyncio dentro do servidor (start_scheduler em lifespan).
  - Como processo standalone: `python -m cortex.scheduler`.
"""

from __future__ import annotations

import asyncio
import subprocess
from datetime import datetime, time as wall_time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from cortex.memory.facade import Memory
from cortex.utils.logging import get_logger

log = get_logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


def _play_sound(kind: str = "normal") -> None:
    """Toca um som de aviso. kind pode ser 'normal', 'critical', 'reminder'."""
    candidates = [
        ("/usr/share/sounds/freedesktop/stereo/complete.oga", "paplay"),
        ("/usr/share/sounds/freedesktop/stereo/bell.oga", "paplay"),
        ("/usr/share/sounds/freedesktop/stereo/message.oga", "paplay"),
        ("/usr/share/sounds/alsa/Front_Center.wav", "aplay"),
    ]
    for path, player in candidates:
        try:
            import os
            if os.path.exists(path):
                subprocess.run(
                    [player, path],
                    timeout=5,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
        except Exception:
            continue


def _push_remote(text: str) -> None:
    """Replica o aviso no Telegram, se o bot estiver pareado."""
    from cortex.integrations.telegram import get_bot

    bot = get_bot()
    if bot is not None:
        bot.push(text)


def _notify(title: str, body: str = "", urgency: str = "normal") -> None:
    """Envia notificacao desktop via notify-send e replica no Telegram."""
    _push_remote(f"{title}\n{body}" if body else title)
    try:
        argv = ["notify-send", "-u", urgency, "-a", "Cortex", title]
        if body:
            argv.append(body)
        subprocess.run(argv, timeout=5, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning("notify_failed", error=str(e))


class SchedulerService:
    """Loop que dispara timers e reminders vencidos."""

    def __init__(
        self,
        memory: Memory,
        check_interval: float = 30.0,
        sound_enabled: bool = True,
    ) -> None:
        self.memory = memory
        self.check_interval = check_interval
        self.sound_enabled = sound_enabled
        self._running = False
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        log.info("scheduler_started", interval_s=self.check_interval)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        log.info("scheduler_stopped")

    async def _run(self) -> None:
        while self._running:
            try:
                await self._tick()
            except Exception as e:
                log.error("scheduler_tick_failed", error=str(e))
            await asyncio.sleep(self.check_interval)

    async def _tick(self) -> None:
        now_iso = _utc_now_iso()

        timers = self.memory.store.query(
            """
            SELECT id, label, fire_at FROM timers
            WHERE fired = 0 AND cancelled = 0 AND fire_at <= ?
            """,
            (now_iso,),
        )
        for t in timers:
            label = t["label"] or "timer"
            self._fire_timer(t["id"], label)

        reminders = self.memory.store.query(
            """
            SELECT id, title, description FROM reminders
            WHERE fired = 0 AND cancelled = 0 AND fire_at <= ?
            """,
            (now_iso,),
        )
        for r in reminders:
            self._fire_reminder(r["id"], r["title"], r["description"])

        self._run_scheduled_reviews()
        # baixa paginas: fora do event loop para nao travar o servidor
        await asyncio.to_thread(self._run_radar)

    def _run_scheduled_reviews(self, now: datetime | None = None) -> None:
        timezone_local = ZoneInfo("America/Sao_Paulo")
        local_now = now or datetime.now(timezone_local)
        if local_now.tzinfo is None:
            local_now = local_now.replace(tzinfo=timezone_local)
        else:
            local_now = local_now.astimezone(timezone_local)

        due_jobs: list[tuple[str, str, str]] = []
        day_key = local_now.date().isoformat()
        if local_now.time() >= wall_time(8, 0):
            due_jobs.append((f"day.briefing:{day_key}", "day.briefing", day_key))
        if local_now.time() >= wall_time(21, 0):
            due_jobs.append((f"day.review:{day_key}", "day.review", day_key))
            if local_now.weekday() == 6:
                year, week, _ = local_now.isocalendar()
                week_key = f"{year}-W{week:02d}"
                due_jobs.append((f"week.planning:{week_key}", "week.planning", week_key))

        self._run_focus_guardian(local_now)

        if not due_jobs:
            return

        from cortex.tools.base import ToolContext
        from cortex.tools.day import DayBriefing, DayReview, WeekPlanning

        tools = {
            "day.briefing": DayBriefing(),
            "day.review": DayReview(),
            "week.planning": WeekPlanning(),
        }
        context = ToolContext(session_id="scheduled-review", memory=self.memory, config=None)

        for job_key, job_name, scheduled_for in due_jobs:
            self.memory.store.execute(
                "INSERT OR IGNORE INTO scheduled_jobs (job_key, job_name, scheduled_for) VALUES (?, ?, ?)",
                (job_key, job_name, scheduled_for),
            )
            job = self.memory.store.query_one(
                "SELECT status FROM scheduled_jobs WHERE job_key = ?",
                (job_key,),
            )
            if job is None or job["status"] == "completed":
                continue

            try:
                result = tools[job_name].run({}, context)
                if not result.ok:
                    raise RuntimeError(result.error or "review tool failed")
                executed_at = _utc_now_iso()
                self.memory.store.execute(
                    "UPDATE scheduled_jobs SET status = 'completed', executed_at = ?, output = ?, error = NULL WHERE job_key = ?",
                    (executed_at, result.output, job_key),
                )
                _notify(f"Cortex - {job_name}", result.output[:1500], urgency="normal")
                log.info("scheduled_review_completed", job=job_name, scheduled_for=scheduled_for)
            except Exception as e:
                self.memory.store.execute(
                    "UPDATE scheduled_jobs SET status = 'failed', error = ? WHERE job_key = ?",
                    (str(e)[:500], job_key),
                )
                log.error("scheduled_review_failed", job=job_name, error=str(e))

    def _claim_job(self, job_key: str, job_name: str, scheduled_for: str) -> bool:
        """Registra o job do dia; True so na primeira vez (evita repetir apos restart)."""
        cur = self.memory.store.execute(
            "INSERT OR IGNORE INTO scheduled_jobs (job_key, job_name, scheduled_for, status, executed_at) "
            "VALUES (?, ?, ?, 'completed', ?)",
            (job_key, job_name, scheduled_for, _utc_now_iso()),
        )
        return cur.rowcount > 0

    def _run_focus_guardian(self, local_now: datetime) -> None:
        """Guardiao do foco: cobra as 3 tarefas de manha e pergunta as de amanha a noite."""
        from datetime import timedelta

        from cortex.integrations.telegram import get_bot
        from cortex.memory.focus import format_tasks

        today = local_now.date()
        today_key = today.isoformat()

        # so dispara dentro da janela, para nao mandar a cobranca da manha as 23h
        # quando o notebook for ligado tarde
        if wall_time(8, 0) <= local_now.time() < wall_time(12, 0):
            if self._claim_job(f"focus.morning:{today_key}", "focus.morning", today_key):
                tasks = self.memory.focus.list_day(today_key)
                if tasks:
                    _notify("Bom dia! Seu foco de hoje", format_tasks(tasks))
                else:
                    _notify("Bom dia!", "Voce nao definiu as 3 tarefas de hoje. Manda /foco t1; t2; t3")

            if self._claim_job(f"contacts.followups:{today_key}", "contacts.followups", today_key):
                from cortex.tools.contacts_tool import format_followups

                due = self.memory.contacts.due_followups(today)
                if due:
                    _notify(
                        "Cortex - follow-ups",
                        format_followups(due) + "\n\nPeca: 'sugere um follow-up pro <nome>'",
                    )

        # sexta a tarde: lembrete do post semanal a partir do diario de pesquisa
        if local_now.weekday() == 4 and wall_time(16, 0) <= local_now.time() < wall_time(21, 0):
            if self._claim_job(f"lab.weekly:{today_key}", "lab.weekly", today_key):
                count = len(self.memory.lab.list(days=7))
                if count:
                    _notify("Cortex - post semanal", f"{count} experimentos no diario esta semana. Peca: 'gera o post semanal'")
                else:
                    _notify("Cortex - diario de pesquisa", "Nada registrado esta semana. O que voce testou no prototipo?")

        if wall_time(21, 0) <= local_now.time() <= wall_time(23, 59):
            if self._claim_job(f"focus.evening:{today_key}", "focus.evening", today_key):
                tasks = self.memory.focus.list_day(today_key)
                recap = ""
                if tasks:
                    done = sum(1 for t in tasks if t["done_at"])
                    recap = f"Hoje: {done}/{len(tasks)} feitas\n{format_tasks(tasks)}\n\n"
                question = recap + "Quais as 3 tarefas de amanha? (uma por linha)"
                bot = get_bot()
                if bot is not None and bot.chat_id is not None:
                    bot.ask_focus((today + timedelta(days=1)).isoformat(), question)
                else:
                    _notify("Cortex - foco de amanha", question)

    def _run_radar(self, now: datetime | None = None) -> None:
        """Radar: checa os sites vigiados 1x por dia e lembra prazos (14/7/2 dias)."""
        from cortex.memory.radar import format_opportunity
        from cortex.tools.radar_tool import check_watches, format_changes

        local_now = (now or datetime.now(ZoneInfo("America/Sao_Paulo"))).astimezone(ZoneInfo("America/Sao_Paulo"))
        if local_now.time() < wall_time(8, 0):
            return
        today = local_now.date()

        if self._claim_job(f"radar.check:{today}", "radar.check", today.isoformat()):
            try:
                changed = check_watches(self.memory)
            except Exception as e:
                log.error("radar_check_failed", error=str(e))
                changed = []
            if changed:
                _notify("Cortex - radar: pagina mudou", format_changes(changed)[:1500])

        for opp, days_left, crossed in self.memory.radar.deadline_reminders(today):
            # registra cada limite cruzado; avisa uma vez mesmo se cruzou varios (notebook desligado)
            newly = [d for d in crossed if self._claim_job(f"radar.deadline:{opp['id']}:{d}", "radar.deadline", today.isoformat())]
            if newly:
                when = {0: "HOJE", 1: "AMANHA"}.get(days_left, f"em {days_left} dias")
                _notify(f"Cortex - prazo {when}", format_opportunity(opp, today), urgency="critical")

    def _fire_timer(self, timer_id: str, label: str) -> None:
        self.memory.store.execute(
            "UPDATE timers SET fired = 1 WHERE id = ? AND fired = 0",
            (timer_id,),
        )
        log.info("timer_fired", id=timer_id, label=label)
        _notify("Cortex - timer", label, urgency="normal")
        if self.sound_enabled:
            _play_sound("normal")

    def _fire_reminder(self, reminder_id: str, title: str, description: str | None) -> None:
        self.memory.store.execute(
            "UPDATE reminders SET fired = 1 WHERE id = ? AND fired = 0",
            (reminder_id,),
        )
        log.info("reminder_fired", id=reminder_id, title=title)
        body = title
        if description:
            body = f"{title} - {description}"
        _notify("Cortex - lembrete", body, urgency="critical")
        if self.sound_enabled:
            _play_sound("reminder")


_service: SchedulerService | None = None


async def start_scheduler(memory: Memory, **kwargs: Any) -> SchedulerService:
    global _service
    if _service is None:
        _service = SchedulerService(memory, **kwargs)
    await _service.start()
    return _service


async def stop_scheduler() -> None:
    global _service
    if _service is not None:
        await _service.stop()
        _service = None
