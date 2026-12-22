"""Bot do Telegram: conversar com o Cortex pelo celular e receber avisos.

Seguranca: o bot so atende UM chat, pareado com um codigo de 6 digitos que aparece
como notificacao no notebook (prova de acesso fisico). Mensagens de qualquer outro
chat sao ignoradas. TELEGRAM_CHAT_ID no .env pula o pareamento.

Comandos:
  /hoje         briefing do dia
  /foco [t1; t2; t3]  mostra ou define as 3 tarefas de foco
  /i <texto>    captura rapida na inbox (sem passar pelo LLM)
  /estudar [baralho]  sessao de flashcards com botoes de avaliacao
  /pitch [segundos]   o proximo audio e avaliado como pitch
  /parar        sai do modo estudo/pitch
Qualquer outro texto (ou audio) vai para o loop cognitivo. Arquivos gerados
pelas tools (planner, mapa mental, imagem) sao enviados no chat.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx

from cortex.utils.logging import get_logger

log = get_logger(__name__)

API = "https://api.telegram.org"
MAX_MESSAGE = 4000
MAX_PAIRING_FAILURES = 5

CHAT_ID_KEY = "telegram.chat_id"
AWAITING_FOCUS_KEY = "telegram.awaiting_focus_day"

HELP = (
    "Oi! Sou o Cortex.\n\n"
    "Fale comigo normalmente (texto ou audio), ou use:\n"
    "/hoje - briefing do dia\n"
    "/foco - suas 3 tarefas de hoje\n"
    "/foco t1; t2; t3 - define as tarefas de hoje\n"
    "/i texto - joga direto na inbox\n"
    "/estudar - revisar flashcards\n"
    "/pitch 60 - mande um audio e eu avalio o pitch\n"
    "/parar - sai do modo estudo/pitch"
)

MODE_KEY = "telegram.mode"
GRADE_KEYBOARD = {
    "keyboard": [[{"text": "1 errei"}, {"text": "2 dificil"}, {"text": "3 bom"}, {"text": "4 facil"}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
NO_KEYBOARD = {"remove_keyboard": True}


def _desktop_notify(title: str, body: str) -> None:
    try:
        subprocess.run(
            ["notify-send", "-u", "critical", "-a", "Cortex", title, body],
            timeout=5, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        log.warning("notify_failed", error=str(e))


class TelegramBot:
    def __init__(self, token: str, memory: Any, loop: Any) -> None:
        self.token = token
        self.memory = memory
        self.cortex_loop = loop
        self._client = httpx.AsyncClient(timeout=70)
        self._task: asyncio.Task | None = None
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._pairing_codes: dict[int, str] = {}
        self._pairing_failures: dict[int, int] = {}
        self._offset = 0

    # ---------- ciclo de vida ----------

    async def start(self) -> None:
        self._event_loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._poll_forever())
        log.info("telegram_started", paired=self.chat_id is not None)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        await self._client.aclose()

    @property
    def chat_id(self) -> int | None:
        value = os.environ.get("TELEGRAM_CHAT_ID") or self.memory.settings.get(CHAT_ID_KEY)
        return int(value) if value else None

    # ---------- envio ----------

    async def _call(self, method: str, **params: Any) -> dict[str, Any]:
        r = await self._client.post(f"{API}/bot{self.token}/{method}", json=params)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"telegram {method}: {data.get('description')}")
        return data["result"]

    async def send(self, chat_id: int, text: str, reply_markup: dict | None = None) -> None:
        text = text.strip() or "(sem resposta)"
        chunks = [text[i : i + MAX_MESSAGE] for i in range(0, len(text), MAX_MESSAGE)]
        for n, chunk in enumerate(chunks):
            params: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup and n == len(chunks) - 1:
                params["reply_markup"] = reply_markup
            await self._call("sendMessage", **params)

    async def send_file(self, chat_id: int, path: str) -> None:
        file = Path(path)
        if not file.is_file():
            return
        method, field = ("sendPhoto", "photo") if file.suffix.lower() in (".png", ".jpg", ".jpeg") else ("sendDocument", "document")
        r = await self._client.post(
            f"{API}/bot{self.token}/{method}",
            data={"chat_id": str(chat_id)},
            files={field: (file.name, file.read_bytes())},
        )
        if not r.json().get("ok"):
            log.warning("telegram_send_file_failed", path=path, error=r.text[:200])

    def push(self, text: str) -> None:
        """Envia um aviso ao chat pareado. Seguro de chamar de codigo sincrono ou de outra thread."""
        chat_id = self.chat_id
        if chat_id is None or self._event_loop is None:
            return
        coro = self._safe_send(chat_id, text)
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._event_loop:
            self._event_loop.create_task(coro)
        else:
            asyncio.run_coroutine_threadsafe(coro, self._event_loop)

    async def _safe_send(self, chat_id: int, text: str) -> None:
        try:
            await self.send(chat_id, text)
        except Exception as e:
            log.warning("telegram_push_failed", error=str(e))

    def ask_focus(self, day: str, text: str) -> None:
        """Pergunta as tarefas de foco; a proxima resposta livre vira o foco de `day`."""
        if self.chat_id is None:
            return
        self.memory.settings.set(AWAITING_FOCUS_KEY, day)
        self.push(text)

    # ---------- recebimento ----------

    async def _poll_forever(self) -> None:
        backoff = 1
        while True:
            try:
                updates = await self._call(
                    "getUpdates", offset=self._offset, timeout=50, allowed_updates=["message"]
                )
                backoff = 1
                for update in updates:
                    self._offset = update["update_id"] + 1
                    message = update.get("message")
                    if message:
                        asyncio.create_task(self._handle_safely(message))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("telegram_poll_failed", error=str(e), retry_in=backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _handle_safely(self, message: dict[str, Any]) -> None:
        chat_id = message["chat"]["id"]
        try:
            await self._handle(message)
        except Exception as e:
            log.error("telegram_handle_failed", error=str(e))
            await self._safe_send(chat_id, f"Deu erro aqui: {e}")

    async def _handle(self, message: dict[str, Any]) -> None:
        chat_id = message["chat"]["id"]
        paired = self.chat_id
        if paired is None:
            await self._handle_pairing(chat_id, (message.get("text") or "").strip())
            return
        if chat_id != paired:
            log.warning("telegram_unknown_chat_ignored", chat_id=chat_id)
            return

        duration = None
        if message.get("voice") or message.get("audio"):
            audio = message.get("voice") or message["audio"]
            duration = audio.get("duration")
            mode = self.memory.settings.get(MODE_KEY) or ""
            language = "en" if mode.startswith("pitch") else "pt"
            text = await self._transcribe(audio, language=language)
            if not text:
                await self.send(chat_id, "Nao consegui entender o audio.")
                return
            await self.send(chat_id, f"🎤 {text}")
        else:
            text = (message.get("text") or "").strip()
        if not text:
            return

        mode_reply = await self._handle_mode(text, duration)
        if mode_reply is not None:
            reply, markup = mode_reply
            await self.send(chat_id, reply, reply_markup=markup)
            return

        reply = await self._reply_to(text)
        if isinstance(reply, tuple):
            reply, files = reply
        else:
            files = []
        if reply:  # "" = o comando ja respondeu sozinho (ex: /estudar)
            await self.send(chat_id, reply)
        for path in files:
            await self.send_file(chat_id, path)

    async def _handle_pairing(self, chat_id: int, text: str) -> None:
        if self._pairing_failures.get(chat_id, 0) >= MAX_PAIRING_FAILURES:
            return
        expected = self._pairing_codes.get(chat_id)
        if expected and secrets.compare_digest(text, expected):
            self.memory.settings.set(CHAT_ID_KEY, str(chat_id))
            self._pairing_codes.pop(chat_id, None)
            log.info("telegram_paired", chat_id=chat_id)
            await self.send(chat_id, "Pareado! ✅\n\n" + HELP)
            return
        if expected:
            self._pairing_failures[chat_id] = self._pairing_failures.get(chat_id, 0) + 1
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._pairing_codes[chat_id] = code
        _desktop_notify("Cortex - pareamento do Telegram", f"Codigo: {code}")
        log.info("telegram_pairing_code_issued", chat_id=chat_id, code=code)
        await self.send(chat_id, "Para parear, me mande o codigo de 6 digitos que apareceu no notebook.")

    async def _reply_to(self, text: str) -> str:
        from cortex.memory.focus import format_tasks, parse_tasks
        from cortex.tools.focus_tool import resolve_day

        command, _, rest = text.partition(" ")
        command = command.split("@")[0].lower()
        rest = rest.strip()

        if command in ("/start", "/help", "/ajuda"):
            return HELP
        if command == "/hoje":
            return self._run_tool("day.briefing", {})
        if command == "/i":
            if not rest:
                return "Uso: /i texto"
            self.memory.inbox.add(rest, kind="text", metadata={"source": "telegram"})
            return "📥 Na inbox."
        if command == "/estudar":
            self.memory.settings.set(MODE_KEY, f"study:{rest}")
            reply, markup = self._next_card(rest)
            await self.send(self.chat_id, reply, reply_markup=markup)
            return ""
        if command == "/pitch":
            target = int(rest) if rest.isdigit() else 60
            self.memory.settings.set(MODE_KEY, f"pitch:{target}")
            return f"Modo pitch ({target}s). Mande um audio com o seu pitch (em ingles). /parar para sair."
        if command == "/parar":
            self.memory.settings.delete(MODE_KEY)
            return "Ok, sai do modo estudo/pitch."
        if command == "/foco":
            if rest:
                return self._run_tool("focus.set", {"tasks": parse_tasks(rest), "day": "hoje"})
            return self._run_tool("focus.list", {})

        # resposta a pergunta noturna "quais as 3 tarefas de amanha?"
        awaiting_day = self.memory.settings.get(AWAITING_FOCUS_KEY)
        if awaiting_day:
            self.memory.settings.delete(AWAITING_FOCUS_KEY)
            tasks = parse_tasks(text)
            if tasks:
                saved = self.memory.focus.set_day(resolve_day(awaiting_day), tasks)
                return f"Anotado. Te cobro amanha de manha 💪\n{format_tasks(saved)}"

        return await self._ask_cortex(text)

    def _run_tool(self, name: str, args: dict[str, Any]) -> str:
        from cortex.tools.base import ToolContext
        from cortex.tools.registry import get_registry

        tool = get_registry().require(name)
        result = tool.run(args, ToolContext(session_id=self._session_id(), memory=self.memory, config=None))
        return result.output if result.ok else f"Erro: {result.error}"

    async def _run_async_tool(self, name: str, args: dict[str, Any]) -> str:
        from cortex.tools.base import ToolContext
        from cortex.tools.registry import get_registry

        ctx = ToolContext(
            session_id=self._session_id(), memory=self.memory, config=None,
            router=getattr(self.cortex_loop, "router", None),
        )
        result = await get_registry().require(name).run(args, ctx)
        return result.output if result.ok else f"Erro: {result.error}"

    # ---------- modos: estudo de flashcards e pitch ----------

    def _next_card(self, deck: str) -> tuple[str, dict | None]:
        from datetime import date

        cards = self.memory.flashcards.due(date.today(), deck or None, limit=1)
        if not cards:
            self.memory.settings.delete(MODE_KEY)
            return "Nada para revisar agora. 🎉 Peca novas questoes: 'gera 10 questoes de ENEM sobre X'.", NO_KEYBOARD
        card = cards[0]
        self.memory.settings.set(MODE_KEY, f"study:{deck}:{card['id']}:answer")
        return f"📚 {card['deck']}\n\n{card['front']}\n\n(responda, ou mande ? para ver a resposta)", NO_KEYBOARD

    async def _handle_mode(self, text: str, duration: float | None) -> tuple[str, dict | None] | None:
        mode = self.memory.settings.get(MODE_KEY)
        if not mode or text.startswith("/"):
            return None
        kind, _, rest = mode.partition(":")
        if kind == "pitch":
            reply = await self._run_async_tool(
                "pitch.evaluate",
                {"transcript": text, "duration_seconds": duration, "target_seconds": int(rest or 60), "language": "en"},
            )
            return reply + "\n\nMande outro audio para tentar de novo, ou /parar.", None
        if kind == "study":
            deck, _, card_part = rest.partition(":")
            card_id, _, phase = card_part.partition(":")
            card = self.memory.flashcards.get(card_id) if card_id else None
            if card is None:
                return self._next_card(deck)
            if phase == "answer":
                self.memory.settings.set(MODE_KEY, f"study:{deck}:{card_id}:grade")
                return f"✅ Resposta:\n{card['back']}\n\nComo foi?", GRADE_KEYBOARD
            grade = text.strip()[:1]
            if grade not in "1234" or not grade:
                return "Escolha 1, 2, 3 ou 4 (ou /parar).", GRADE_KEYBOARD
            reviewed = self.memory.flashcards.review(card_id, int(grade))
            reply, markup = self._next_card(deck)
            return f"Proxima revisao desse: {reviewed['due_date']}\n\n{reply}", markup
        return None

    def _session_id(self) -> str:
        sid = self.memory.settings.get("telegram.session_id")
        if sid and self.memory.sessions.get(sid):
            return sid
        sid = self.memory.sessions.create(title="telegram")
        self.memory.settings.set("telegram.session_id", sid)
        return sid

    async def _ask_cortex(self, text: str) -> str:
        chat_id = self.chat_id
        typing = asyncio.create_task(self._keep_typing(chat_id))
        try:
            result = await self.cortex_loop.run_turn(self._session_id(), text)
        finally:
            typing.cancel()
        reply = result.final_text
        if result.dry_runs_pending:
            reply += "\n\n⚠️ Algumas acoes precisam de confirmacao no notebook."
        files = [f for call in (result.tool_calls or []) for f in call.get("files") or []]
        return (reply, files) if files else reply

    async def _keep_typing(self, chat_id: int | None) -> None:
        while chat_id is not None:
            try:
                await self._call("sendChatAction", chat_id=chat_id, action="typing")
            except Exception:
                pass
            await asyncio.sleep(4)

    async def _transcribe(self, voice: dict[str, Any], language: str = "pt") -> str | None:
        from cortex.voice.whisper_client import WhisperClient, WhisperUnavailable

        info = await self._call("getFile", file_id=voice["file_id"])
        r = await self._client.get(f"{API}/file/bot{self.token}/{info['file_path']}")
        r.raise_for_status()
        suffix = Path(info["file_path"]).suffix or ".ogg"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"voice{suffix}"
            path.write_bytes(r.content)
            try:
                result = await asyncio.to_thread(WhisperClient().transcribe, path, language)
            except WhisperUnavailable as e:
                log.warning("telegram_whisper_unavailable", error=str(e))
                return None
        return (result.text or "").strip() or None


_bot: TelegramBot | None = None


def get_bot() -> TelegramBot | None:
    return _bot


async def start_telegram(memory: Any, loop: Any) -> TelegramBot | None:
    global _bot
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        log.info("telegram_disabled", reason="TELEGRAM_BOT_TOKEN ausente")
        return None
    _bot = TelegramBot(token, memory, loop)
    await _bot.start()
    return _bot


async def stop_telegram() -> None:
    global _bot
    if _bot is not None:
        await _bot.stop()
        _bot = None
