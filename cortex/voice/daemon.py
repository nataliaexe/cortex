"""Daemon de voz do Cortex.

Roda em background:
  1. Escuta wake word continuamente
  2. Quando detecta, toca beep e ativa sessao de voz
  3. Processa comando ou entra em modo conversa
  4. Volta ao modo passivo
"""

from __future__ import annotations

import argparse

import asyncio
import signal
import sys
import threading
import time

from cortex.config import load_config
from cortex.memory.facade import Memory
from cortex.models.registry import ModelRegistry
from cortex.nucleus.loop import CortexLoop
from cortex.nucleus.router import Router
from cortex.tools.registry import register_defaults
from cortex.utils.logging import configure_logging, get_logger
from cortex.voice.audio_utils import play_beep, play_done_sound
from cortex.voice.session import VoiceSession
from cortex.voice.stt import STTEngine
from cortex.voice.tts import TTSEngine
from cortex.voice.wake import WakeDetection, WakeWordDetector

log = get_logger("voice_daemon")

CONVERSATION_TRIGGERS = [
    "vamos conversar", "vamos treinar", "quero conversar",
    "conversa", "bate papo", "bate-papo",
    "treinar ingles", "treinar inglês", "praticar ingles", "praticar inglês",
    "falar em ingles", "falar em inglês",
]

CONVERSATION_ENDERS = [
    "tchau", "chega", "para", "parar", "acabou", "fim",
    "obrigado", "obrigada", "valeu",
    "pode parar", "terminei", "encerrar",
]


class VoiceDaemon:
    def __init__(
        self,
        wake_threshold: float = 0.5,
        language: str = "pt",
        mode: str = "default",
        use_vosk: bool = True,
    ) -> None:
        self.wake_threshold = wake_threshold
        self.default_language = language
        self.default_mode = mode
        self.use_vosk = use_vosk

        self._running = False
        self._session_active = False
        self._busy = False  # True enquanto esta transcrevendo/falando/pensando
        self._session_lock = threading.Lock()
        self._stop_event = threading.Event()

        self._wake: WakeWordDetector | None = None
        self._stt: STTEngine | None = None
        self._tts: TTSEngine | None = None
        self._loop: CortexLoop | None = None
        self._memory: Memory | None = None

    def _setup(self) -> None:
        log.info("daemon_setup_starting", use_vosk=self.use_vosk)
        cfg = load_config()
        configure_logging(cfg.app.log_file, "info")

        self._memory = Memory(cfg.database.path)
        registry = ModelRegistry(cfg)
        router = Router(cfg, registry)
        register_defaults()
        self._loop = CortexLoop(cfg, self._memory, registry, router)

        if self.use_vosk:
            self._stt = STTEngine(language=self.default_language)
        else:
            self._stt = None
        self._tts = TTSEngine(voice="pt-BR-faber")
        self._wake = WakeWordDetector(
            model_name="ei_cortex",
            threshold=self.wake_threshold,
        )

        log.info("daemon_setup_complete")

    def _start_voice_session(self, detection: WakeDetection) -> None:
        with self._session_lock:
            if self._session_active:
                return
            self._session_active = True
            self._busy = True

        play_beep(short=True)

        # NAO fala "sou Cortex" mais (era confuso e atrapalhava a sessao)
        # so toca beep e espera o usuario falar

        try:
            asyncio.run(self._run_voice_session())
        except Exception as e:
            log.error("voice_session_failed", error=str(e))
        finally:
            with self._session_lock:
                self._session_active = False
                self._busy = False
            log.info("voice_session_ended")

    async def _run_voice_session(self) -> None:
        assert self._loop is not None
        assert self._tts is not None
        assert self._memory is not None

        sid = self._memory.sessions.create(title="voice-daemon")
        session = VoiceSession(
            loop=self._loop,
            stt=self._stt,
            tts=self._tts,
            session_id=sid,
            mode=self.default_mode,
            allow_vosk_fallback=self.use_vosk,
        )

        log.info("voice_session_started", session_id=sid)

        result = await session.listen_and_respond(
            max_seconds=15.0,
            silence_seconds=1.5,
            speak_response=True,
            use_whisper=True,
        )

        if not result.user_text:
            log.info("no_speech_detected")
            play_done_sound()
            return

        log.info("first_utterance", text=result.user_text)

        text_lower = result.user_text.lower()
        if any(t in text_lower for t in CONVERSATION_TRIGGERS):
            log.info("conversation_mode_activated")
            if "ingles" in text_lower or "inglês" in text_lower:
                session.set_language("en")
                log.info("language_set_to_english")
            await self._run_conversation_loop(session)

    async def _run_conversation_loop(self, session: VoiceSession) -> None:
        max_turns = 30
        log.info("conversation_loop_started")

        for turn in range(max_turns):
            log.info("conversation_turn", turn=turn + 1)
            result = await session.listen_and_respond(
                max_seconds=15.0,
                silence_seconds=2.0,
                speak_response=True,
                use_whisper=True,
            )
            if not result.user_text:
                log.info("conversation_silence_timeout")
                break
            text_lower = result.user_text.lower()
            if any(e in text_lower for e in CONVERSATION_ENDERS):
                log.info("conversation_ended_by_user")
                break

        play_done_sound()
        log.info("conversation_loop_ended")

    def start(self) -> None:
        self._setup()
        self._running = True
        assert self._wake is not None
        self._wake.start(
            on_detect=self._on_wake_detected,
            stop_event=self._stop_event,
        )
        log.info("voice_daemon_running", pid=str(__import__("os").getpid()))

        while self._running and not self._stop_event.is_set():
            time.sleep(0.5)

        self.stop()

    def _on_wake_detected(self, detection: WakeDetection) -> None:
        # ignora se ja esta ocupado (sessao ativa ou processando)
        if self._session_active or self._busy:
            log.debug("wake_detected_but_busy", phrase=detection.phrase)
            return

        log.info(
            "wake_detected",
            phrase=detection.phrase,
            confidence=detection.confidence,
        )
        threading.Thread(
            target=self._start_voice_session,
            args=(detection,),
            daemon=True,
        ).start()

    def stop(self) -> None:
        log.info("daemon_stopping")
        self._running = False
        self._stop_event.set()
        if self._wake:
            self._wake.stop()
        if self._memory:
            self._memory.close()
        log.info("daemon_stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cortex Voice Daemon")
    parser.add_argument("--no-vosk", action="store_true", help="Desativa o fallback local Vosk")
    parser.add_argument("--vosk", action="store_true", help="Habilita o fallback local Vosk")
    parser.add_argument("--threshold", type=float, default=0.5, help="Wake word threshold (default: 0.5)")
    parser.add_argument("--language", type=str, default="pt", help="Idioma (default: pt)")
    args = parser.parse_args()

    use_vosk = args.vosk or not args.no_vosk
    daemon = VoiceDaemon(
        wake_threshold=args.threshold,
        language=args.language,
        mode="default",
        use_vosk=use_vosk,
    )

    def _signal_handler(signum, frame):
        log.info("signal_received", signal=signum)
        daemon.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    try:
        daemon.start()
    except KeyboardInterrupt:
        daemon.stop()


if __name__ == "__main__":
    main()
