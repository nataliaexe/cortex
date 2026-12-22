"""Cliente Whisper via Groq.

Whisper large-v3-turbo da Groq: transcricao de alta qualidade.
Usa a mesma GROQ_API_KEY do chat.
"""

from __future__ import annotations

import mimetypes
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

from cortex.utils.logging import get_logger

log = get_logger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
DEFAULT_MODEL = "whisper-large-v3-turbo"


class WhisperUnavailable(Exception):
    """Whisper nao disponivel (sem chave ou erro de rede)."""


@dataclass(slots=True)
class WhisperResult:
    text: str
    language: str
    duration: float
    model: str


class WhisperClient:
    """Cliente para o Whisper da Groq via HTTP."""

    def __init__(self, api_key: str | None = None, model: str = DEFAULT_MODEL) -> None:
        self.api_key = api_key or os.environ.get("GROQ_API_KEY")
        if not self.api_key:
            raise WhisperUnavailable("GROQ_API_KEY nao definida")
        self.model = model

    def is_available(self) -> bool:
        return bool(self.api_key)

    def transcribe(
        self,
        audio_path: str | Path,
        language: str | None = "pt",
        prompt: str | None = None,
        timeout: float = 30.0,
    ) -> WhisperResult:
        """Transcreve um arquivo de audio.

        Args:
            audio_path: caminho do wav (ou mp3, m4a, etc)
            language: codigo ISO (pt, en, etc) ou None para autodetectar
            prompt: dica de contexto (ex: "comandos de computador")
            timeout: em segundos
        """
        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise FileNotFoundError(f"audio nao encontrado: {audio_path}")

        files = {
            "file": (
                audio_path.name,
                audio_path.read_bytes(),
                mimetypes.guess_type(audio_path.name)[0] or "audio/wav",
            ),
        }
        data = {
            "model": self.model,
            "response_format": "verbose_json",
            "temperature": "0.0",  # determinismo, reduz alucinacao
        }
        if language:
            data["language"] = language
        if prompt:
            data["prompt"] = prompt

        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    GROQ_API_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    files=files,
                    data=data,
                )
        except httpx.HTTPError as e:
            raise WhisperUnavailable(f"erro de rede: {e}") from e

        if r.status_code == 401:
            raise WhisperUnavailable("chave Groq invalida")
        if r.status_code == 429:
            raise WhisperUnavailable("rate limit da Groq")
        if r.status_code != 200:
            raise WhisperUnavailable(f"HTTP {r.status_code}: {r.text[:200]}")

        payload = r.json()
        text = (payload.get("text") or "").strip()
        detected_lang = payload.get("language") or language or "pt"
        duration = float(payload.get("duration") or 0.0)

        return WhisperResult(
            text=text,
            language=detected_lang,
            duration=duration,
            model=self.model,
        )
