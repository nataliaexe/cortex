"""Sessao de voz: junta STT + loop cognitivo + TTS.

Fluxo:
  1. STT transcreve o que o usuario falou
  2. Envia para o CortexLoop como se fosse uma mensagem de chat
  3. Recebe a resposta em texto
  4. TTS fala a resposta
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cortex.nucleus.loop import CortexLoop
from cortex.utils.logging import get_logger
from cortex.voice.stt import STTEngine, TranscriptionResult
from cortex.voice.tts import TTSEngine

log = get_logger(__name__)


@dataclass(slots=True)
class VoiceTurnResult:
    user_text: str
    assistant_text: str
    provider: str
    model: str
    duration_stt_seconds: float
    language: str


class VoiceSession:
    """Uma sessao de voz completa."""

    def __init__(
        self,
        loop: CortexLoop,
        stt: STTEngine,
        tts: TTSEngine,
        session_id: str,
        mode: str = "default",
        allow_vosk_fallback: bool = True,
    ) -> None:
        self.loop = loop
        self.stt = stt
        self.tts = tts
        self.session_id = session_id
        self.mode = mode
        self.language = stt.language if stt is not None else "pt"
        self.allow_vosk_fallback = allow_vosk_fallback

    def set_language(self, language: str) -> None:
        """Muda idioma do STT e ajusta voz do TTS correspondente."""
        if self.stt is not None:
            self.stt.set_language(language)
        self.language = language
        if language == "en":
            self.tts.set_voice("en-US-amy")
        else:
            self.tts.set_voice("pt-BR-faber")

    async def listen_and_respond(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        speak_response: bool = True,
        on_stt_partial: callable | None = None,
        use_whisper: bool = True,
    ) -> VoiceTurnResult:
        """Ouve uma vez, transcreve, processa, responde.

        Args:
            use_whisper: True (default) tenta Whisper da Groq primeiro;
                        False usa Vosk local direto.
        """
        # 1. ouvir (whisper com fallback vosk, ou so vosk)
        log.info("voice_listening", use_whisper=use_whisper, has_stt=self.stt is not None)

        if use_whisper:
            result = self._transcribe_whisper_only(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_stt_partial,
            )
        elif self.stt is None:
            result = self._new_vosk_engine().transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_stt_partial,
            )
        else:
            result = self.stt.transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_stt_partial,
            )

        user_text = result.text.strip()
        log.info("voice_transcribed", text=user_text, duration=result.duration_seconds)

        if not user_text:
            return VoiceTurnResult(
                user_text="",
                assistant_text="",
                provider="",
                model="",
                duration_stt_seconds=result.duration_seconds,
                language=result.language,
            )

        # 2. processar
        # modo rapido: sem planner (menos latencia)
        # para tarefas simples, o loop classifica e chama a tool direto
        turn = await self.loop.run_turn(
            session_id=self.session_id,
            user_input=user_text,
            mode=self.mode,
        )

        # 3. falar resposta
        if speak_response and turn.final_text.strip():
            log.info("voice_speaking", chars=len(turn.final_text))
            self.tts.speak(turn.final_text)

        return VoiceTurnResult(
            user_text=user_text,
            assistant_text=turn.final_text,
            provider=turn.provider,
            model=turn.model,
            duration_stt_seconds=result.duration_seconds,
            language=result.language,
        )

    def _transcribe_whisper_only(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        on_partial: callable | None = None,
    ) -> TranscriptionResult:
        """Transcreve usando Whisper direto, sem Vosk (VAD via RMS simples)."""
        from cortex.voice.whisper_client import WhisperClient, WhisperUnavailable
        import tempfile
        import queue
        import struct

        try:
            whisper = WhisperClient()
        except WhisperUnavailable as e:
            log.warning("whisper_unavailable_fallback_vosk", error=str(e))
            return self._fallback_vosk(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_partial,
            )

        # deps de audio (extra "voice") so sao necessarias quando o Whisper vai gravar
        import numpy as np
        import sounddevice as sd
        import soundfile as sf

        sample_rate = 16000
        block_size = 4000
        q: queue.Queue = queue.Queue()
        audio_frames: list[np.ndarray] = []

        def callback(indata, frames, time_info, status):
            q.put(bytes(indata))
            audio_frames.append(np.frombuffer(bytes(indata), dtype=np.int16).copy())

        stream = sd.RawInputStream(
            samplerate=sample_rate,
            blocksize=block_size,
            dtype="int16",
            channels=1,
            callback=callback,
        )

        total_samples = 0
        max_samples = int(sample_rate * max_seconds)
        silence_limit = int(silence_seconds * sample_rate / block_size) + 2
        silent_blocks = 0
        has_spoken = False

        with stream:
            while total_samples < max_samples:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    continue

                total_samples += len(data) // 2

                # VAD simples via RMS
                samples = struct.unpack(f"<{len(data)//2}h", data)
                if not samples:
                    silent_blocks += 1
                    continue

                rms = (sum(s * s for s in samples) / len(samples)) ** 0.5
                SPEECH_RMS = 800
                is_loud = rms > SPEECH_RMS

                if is_loud:
                    has_spoken = True
                    silent_blocks = 0
                else:
                    silent_blocks += 1

                if has_spoken and silent_blocks >= silence_limit:
                    break

        if not audio_frames or not has_spoken:
            return TranscriptionResult(text="", language=self.language, duration_seconds=0.0)

        audio_np = np.concatenate(audio_frames)
        duration = total_samples / sample_rate

        # descarta audio muito curto
        if duration < 0.4:
            return TranscriptionResult(text="", language=self.language, duration_seconds=duration)

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = Path(f.name)

        try:
            sf.write(str(tmp_path), audio_np, sample_rate, subtype="PCM_16")
            result = whisper.transcribe(tmp_path, language=self.language)

            return TranscriptionResult(
                text=result.text,
                language=result.language,
                duration_seconds=duration,
            )
        except WhisperUnavailable as e:
            log.warning("whisper_failed_fallback_vosk", error=str(e))
            try:
                return self._new_vosk_engine().transcribe_file(tmp_path)
            except Exception as fallback_error:
                log.error("vosk_fallback_failed", error=str(fallback_error))
                return TranscriptionResult(text="", language=self.language, duration_seconds=duration)
        finally:
            tmp_path.unlink(missing_ok=True)

    def _new_vosk_engine(self) -> STTEngine:
        if not self.allow_vosk_fallback:
            raise RuntimeError("Vosk fallback disabled")
        if self.stt is None:
            self.stt = STTEngine(language=self.language)
        return self.stt

    def _fallback_vosk(
        self,
        max_seconds: float,
        silence_seconds: float,
        on_partial: callable | None,
    ) -> TranscriptionResult:
        try:
            return self._new_vosk_engine().transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_partial,
            )
        except Exception as fallback_error:
            log.error("vosk_fallback_failed", error=str(fallback_error))
            return TranscriptionResult(text="", language=self.language, duration_seconds=0.0)
