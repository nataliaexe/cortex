"""STT (Speech-to-Text) via Vosk.

Grava do microfone, detecta fala/silencio, transcreve.
Suporta multiplos idiomas (pt-BR e en-US).
"""

from __future__ import annotations

import json
import queue
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cortex.utils.logging import get_logger

log = get_logger(__name__)

# caminhos padrao
CORTEX_ROOT = Path.home() / "cortex"
MODELS_DIR = CORTEX_ROOT / "data" / "models"

LANGUAGES = {
    "pt": MODELS_DIR / "vosk-pt-small",
    "pt-large": MODELS_DIR / "vosk-pt-large",
    "en": MODELS_DIR / "vosk-en-small",
}


def _clean_transcript(text: str) -> str:
    """Remove <UNK>, 'ah', 'uh' e ruidos comuns no final da transcricao."""
    import re
    # remove marcadores
    text = re.sub(r"\[unk\]|<unk>", "", text, flags=re.IGNORECASE)
    # remove palavras de preenchimento isoladas no final
    words = text.split()
    # remove do final: "ah", "uh", "hmm", "ahn", "oh"
    fillers = {"ah", "uh", "hmm", "ahn", "oh", "eh", "hm"}
    while words and words[-1].lower() in fillers:
        words.pop()
    return " ".join(words).strip()


def _filter_words_by_confidence(result: dict, min_conf: float = 0.6) -> str:
    """Remove palavras com baixa confianca (ruido).
    
    Se o resultado tiver 'result' (lista de palavras), filtra palavras:
    - com conf < min_conf
    - com duracao muito curta (< 0.15s)
    Caso nao tenha 'result', usa o texto bruto.
    """
    words = result.get("result") or []
    if not words:
        return result.get("text", "").strip()

    kept: list[str] = []
    for w in words:
        conf = w.get("conf", 1.0)
        start = w.get("start", 0.0)
        end = w.get("end", start)
        duration = end - start
        # rejeita palavras suspeitas
        if conf < min_conf and duration < 0.25:
            continue
        if duration < 0.12:
            continue
        word = w.get("word", "").strip()
        if word:
            kept.append(word)
    return " ".join(kept).strip()


@dataclass(slots=True)
class TranscriptionResult:
    text: str
    language: str
    duration_seconds: float
    confidence: float = 1.0


class STTEngine:
    """Motor de transcricao."""

    def __init__(
        self,
        language: str = "pt",
        sample_rate: int = 16000,
        block_size: int = 4000,
    ) -> None:
        self.language = language
        if language not in LANGUAGES:
            raise ValueError(f"idioma nao suportado: {language}. Use 'pt' ou 'en'.")
        self.sample_rate = sample_rate
        self.block_size = block_size
        self._models: dict[str, object] = {}
        self._vosk_module = None

    def _load_vosk(self):
        if self._vosk_module is None:
            import vosk

            self._vosk_module = vosk
        return self._vosk_module

    def _load_model(self, language: str):
        if language in self._models:
            return self._models[language]

        if language not in LANGUAGES:
            raise ValueError(f"idioma nao suportado: {language}. Use 'pt' ou 'en'.")

        path = LANGUAGES[language]
        if not path.exists():
            raise FileNotFoundError(f"modelo Vosk nao encontrado em {path}")

        vosk = self._load_vosk()
        vosk.SetLogLevel(-1)
        log.info("loading_vosk_model", language=language, path=str(path))
        model = vosk.Model(str(path))
        self._models[language] = model
        return model

    def set_language(self, language: str) -> None:
        if language not in LANGUAGES:
            raise ValueError(f"idioma nao suportado: {language}. Use 'pt' ou 'en'.")
        self.language = language

    def transcribe_once(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        on_partial: Callable[[str], None] | None = None,
    ) -> TranscriptionResult:
        """Grava ate detectar silencio ou max_seconds e transcreve."""
        model = self._load_model(self.language)
        vosk = self._load_vosk()
        import sounddevice as sd

        rec = vosk.KaldiRecognizer(model, self.sample_rate)
        rec.SetWords(True)

        q: queue.Queue = queue.Queue()

        def callback(indata, frames, time_info, status):
            if status:
                log.debug("audio_status", status=str(status))
            q.put(bytes(indata))

        try:
            stream = sd.RawInputStream(
                samplerate=self.sample_rate,
                blocksize=self.block_size,
                dtype="int16",
                channels=1,
                callback=callback,
            )
        except Exception as e:
            raise RuntimeError(f"nao consegui abrir microfone: {e}") from e

        collected: list[str] = []
        total_samples = 0
        max_samples = int(self.sample_rate * max_seconds)
        silence_limit = int(silence_seconds * self.sample_rate / self.block_size) + 2
        silent_blocks = 0
        has_spoken = False

        with stream:
            while total_samples < max_samples:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    continue

                total_samples += len(data) // 2

                if rec.AcceptWaveform(data):
                    result = json.loads(rec.Result())
                    # filtra por confianca para remover ruido intercalado
                    text = _filter_words_by_confidence(result, min_conf=0.7)
                    if text:
                        collected.append(text)
                        has_spoken = True
                        silent_blocks = 0
                    else:
                        silent_blocks += 1
                else:
                    partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                    if partial and on_partial:
                        on_partial(partial)
                    if partial:
                        has_spoken = True
                        silent_blocks = 0

                if has_spoken and silent_blocks >= silence_limit:
                    break

        # finaliza
        final = json.loads(rec.FinalResult())

        # filtro por confianca (remove ruido intercalado)
        final_text = _filter_words_by_confidence(final, min_conf=0.6)

        # fallback: se o filtro removeu tudo mas tinha texto, mantem o bruto
        if not final_text and final.get("text", "").strip():
            final_text = final.get("text", "").strip()

        # deduplica: se o final_text ja esta no final do que foi coletado,
        # nao adiciona de novo (evita repeticao)
        if final_text:
            collected_joined = " ".join(collected).strip()
            if final_text != collected_joined and not collected_joined.endswith(final_text):
                collected.append(final_text)

        full = _clean_transcript(" ".join(collected))
        duration = total_samples / self.sample_rate

        return TranscriptionResult(
            text=full,
            language=self.language,
            duration_seconds=duration,
        )

    def transcribe_file(self, path: Path) -> TranscriptionResult:
        """Transcreve um WAV mono PCM ja gravado sem abrir o microfone."""
        import wave
        import json

        model = self._load_model(self.language)
        vosk = self._load_vosk()
        with wave.open(str(path), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise ValueError("Vosk fallback requires mono 16-bit PCM audio")
            sample_rate = audio.getframerate()
            recognizer = vosk.KaldiRecognizer(model, sample_rate)
            recognizer.SetWords(True)
            while True:
                data = audio.readframes(self.block_size)
                if not data:
                    break
                recognizer.AcceptWaveform(data)
            result = json.loads(recognizer.FinalResult())
            duration = audio.getnframes() / sample_rate
        text = _filter_words_by_confidence(result, min_conf=0.6)
        if not text:
            text = result.get("text", "").strip()
        return TranscriptionResult(
            text=_clean_transcript(text),
            language=self.language,
            duration_seconds=duration,
        )

    def transcribe_whisper(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        on_partial: Callable[[str], None] | None = None,
    ) -> TranscriptionResult:
        """Grava com Vosk detectando fala (VAD bom), envia audio pro Whisper.

        Estrategia:
          1. Vosk detecta inicio e fim da fala (VAD robusto, evita ruido)
          2. Audio inteiro eh enviado ao Whisper para transcricao precisa
          3. Se Vosk nao detectou fala real, retorna vazio (sem alucinacao)
        """
        from cortex.voice.whisper_client import WhisperClient, WhisperUnavailable
        import tempfile
        import json as _json
        import soundfile as sf
        import numpy as np

        try:
            whisper = WhisperClient()
        except WhisperUnavailable as e:
            log.warning("whisper_unavailable", error=str(e), fallback="vosk")
            return self.transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_partial,
            )

        model = self._load_model(self.language)
        vosk = self._load_vosk()
        import sounddevice as sd

        rec = vosk.KaldiRecognizer(model, self.sample_rate)

        q: queue.Queue = queue.Queue()
        audio_frames: list[np.ndarray] = []

        def callback(indata, frames, time_info, status):
            q.put(bytes(indata))
            # guarda como numpy array int16
            audio_frames.append(np.frombuffer(bytes(indata), dtype=np.int16).copy())

        stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            dtype="int16",
            channels=1,
            callback=callback,
        )

        total_samples = 0
        max_samples = int(self.sample_rate * max_seconds)
        silence_limit = int(silence_seconds * self.sample_rate / self.block_size) + 2
        silent_blocks = 0
        has_spoken = False
        vosk_detected_text = ""

        with stream:
            while total_samples < max_samples:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                total_samples += len(data) // 2

                if rec.AcceptWaveform(data):
                    result = _json.loads(rec.Result())
                    text = result.get("text", "").strip()
                    if text:
                        vosk_detected_text += " " + text
                        has_spoken = True
                        silent_blocks = 0
                    else:
                        silent_blocks += 1
                else:
                    partial = _json.loads(rec.PartialResult()).get("partial", "").strip()
                    if partial:
                        has_spoken = True
                        silent_blocks = 0
                        if on_partial:
                            on_partial(partial)

                if has_spoken and silent_blocks >= silence_limit:
                    break

        if not audio_frames:
            return TranscriptionResult(text="", language=self.language, duration_seconds=0.0)

        audio_np = np.concatenate(audio_frames)
        duration = total_samples / self.sample_rate

        # se Vosk nao detectou fala real, nao envia pro Whisper (evita alucinacao)
        if not has_spoken or not vosk_detected_text.strip():
            log.info("whisper_skipped_no_speech", duration=duration)
            return TranscriptionResult(text="", language=self.language, duration_seconds=duration)

        # se o audio eh muito curto (< 0.4s), tambem evita
        if duration < 0.4:
            return TranscriptionResult(text="", language=self.language, duration_seconds=duration)

        # envia pro Whisper
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = Path(f.name)

        try:
            sf.write(str(tmp_path), audio_np, self.sample_rate, subtype="PCM_16")

            lang_code = "pt" if self.language == "pt" else "en"
            prompt = "comandos de computador, assistente pessoal, calendario, arquivos" if lang_code == "pt" else None
            result = whisper.transcribe(tmp_path, language=lang_code, prompt=prompt)

            text = self._deduplicate_text(result.text)

            # filtra transcricoes invalidas (so pontuacao ou muito curtas)
            text = text.strip()
            if text and len(text) <= 2 and not any(c.isalnum() for c in text):
                text = ""

            return TranscriptionResult(
                text=text,
                language=result.language,
                duration_seconds=duration,
            )
        except WhisperUnavailable as e:
            log.warning("whisper_failed_fallback_vosk", error=str(e))
            return TranscriptionResult(
                text=vosk_detected_text.strip(),
                language=self.language,
                duration_seconds=duration,
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _deduplicate_text(text: str) -> str:
        """Remove duplicacao do Whisper em audio curto.

        Ex: 'que dia amanha que dia amanha' -> 'que dia amanha'
        """
        text = text.strip()
        if len(text) < 8:
            return text

        # tenta cortar ao meio
        words = text.split()
        n = len(words)
        if n >= 4 and n % 2 == 0:
            half = n // 2
            first = " ".join(words[:half])
            second = " ".join(words[half:])
            if first.lower() == second.lower():
                return first

        # tenta se as ultimas N palavras sao iguais as N primeiras
        for size in range(3, n // 2 + 1):
            if [w.lower() for w in words[:size]] == [w.lower() for w in words[-size:]]:
                return " ".join(words[: n - size])

        return text

    def set_language(self, language: str) -> None:
        self._load_model(language)
        self.language = language

    def transcribe_once(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        on_partial: Callable[[str], None] | None = None,
    ) -> TranscriptionResult:
        """Grava ate detectar silencio ou max_seconds e transcreve."""
        model = self._models[self.language]
        rec = vosk.KaldiRecognizer(model, self.sample_rate)
        rec.SetWords(True)

        q: queue.Queue = queue.Queue()

        def callback(indata, frames, time_info, status):
            if status:
                log.debug("audio_status", status=str(status))
            q.put(bytes(indata))

        try:
            stream = sd.RawInputStream(
                samplerate=self.sample_rate,
                blocksize=self.block_size,
                dtype="int16",
                channels=1,
                callback=callback,
            )
        except Exception as e:
            raise RuntimeError(f"nao consegui abrir microfone: {e}") from e

        collected: list[str] = []
        total_samples = 0
        max_samples = int(self.sample_rate * max_seconds)
        silence_limit = int(silence_seconds * self.sample_rate / self.block_size) + 2
        silent_blocks = 0
        has_spoken = False

        with stream:
            while total_samples < max_samples:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    continue

                total_samples += len(data) // 2

                if rec.AcceptWaveform(data):
                    result = json.loads(rec.Result())
                    # filtra por confianca para remover ruido intercalado
                    text = _filter_words_by_confidence(result, min_conf=0.7)
                    if text:
                        collected.append(text)
                        has_spoken = True
                        silent_blocks = 0
                    else:
                        silent_blocks += 1
                else:
                    partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                    if partial and on_partial:
                        on_partial(partial)
                    if partial:
                        has_spoken = True
                        silent_blocks = 0

                if has_spoken and silent_blocks >= silence_limit:
                    break

        # finaliza
        final = json.loads(rec.FinalResult())

        # filtro por confianca (remove ruido intercalado)
        final_text = _filter_words_by_confidence(final, min_conf=0.6)

        # fallback: se o filtro removeu tudo mas tinha texto, mantem o bruto
        if not final_text and final.get("text", "").strip():
            final_text = final.get("text", "").strip()

        # deduplica: se o final_text ja esta no final do que foi coletado,
        # nao adiciona de novo (evita repeticao)
        if final_text:
            collected_joined = " ".join(collected).strip()
            if final_text != collected_joined and not collected_joined.endswith(final_text):
                collected.append(final_text)

        full = _clean_transcript(" ".join(collected))
        duration = total_samples / self.sample_rate

        return TranscriptionResult(
            text=full,
            language=self.language,
            duration_seconds=duration,
        )

    def transcribe_whisper(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.5,
        on_partial: Callable[[str], None] | None = None,
    ) -> TranscriptionResult:
        """Grava e transcreve via Whisper da Groq. Mais preciso que Vosk.

        Cai de volta para Vosk se Whisper falhar.
        """
        from cortex.voice.whisper_client import WhisperClient, WhisperUnavailable
        import tempfile
        import soundfile as sf
        import numpy as np

        try:
            whisper = WhisperClient()
        except WhisperUnavailable as e:
            log.warning("whisper_unavailable", error=str(e), fallback="vosk")
            return self.transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_partial,
            )

        # grava igual o transcribe_once, mas salva em wav temporario
        q: queue.Queue = queue.Queue()
        frames: list = []

        def callback(indata, frame_count, time_info, status):
            q.put(bytes(indata))
            # guarda numpy array para salvar como wav depois
            frames.append(np.frombuffer(bytes(indata), dtype=np.int16))

        stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            dtype="int16",
            channels=1,
            callback=callback,
        )

        total_samples = 0
        max_samples = int(self.sample_rate * max_seconds)
        silence_limit = int(silence_seconds * self.sample_rate / self.block_size) + 2
        silent_blocks = 0
        has_spoken = False

        with stream:
            while total_samples < max_samples:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                total_samples += len(data) // 2

                # VAD mais robusto: RMS + histerese
                import struct
                samples = struct.unpack(f"<{len(data)//2}h", data)
                if not samples:
                    silent_blocks += 1
                    continue

                rms = (sum(s * s for s in samples) / len(samples)) ** 0.5
                # limiar mais alto: 800 eh melhor para mic de laptop
                # mas se voce tiver mic externo, pode baixar
                SPEECH_RMS = 800
                is_loud = rms > SPEECH_RMS

                if is_loud:
                    has_spoken = True
                    silent_blocks = 0
                else:
                    silent_blocks += 1

                if has_spoken and silent_blocks >= silence_limit:
                    break

        if not frames:
            return TranscriptionResult(
                text="",
                language=self.language,
                duration_seconds=0.0,
            )

        audio_np = np.concatenate(frames)
        duration = total_samples / self.sample_rate

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = Path(f.name)

        try:
            sf.write(str(tmp_path), audio_np, self.sample_rate, subtype="PCM_16")

            lang_code = "pt" if self.language == "pt" else "en"
            result = whisper.transcribe(tmp_path, language=lang_code)

            return TranscriptionResult(
                text=result.text,
                language=result.language,
                duration_seconds=duration,
            )
        except WhisperUnavailable as e:
            log.warning("whisper_failed_fallback_vosk", error=str(e))
            # fallback para vosk
            return self.transcribe_once(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                on_partial=on_partial,
            )
        finally:
            tmp_path.unlink(missing_ok=True)
