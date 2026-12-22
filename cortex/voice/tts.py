"""TTS (Text-to-Speech) via Piper.

Sintetiza texto em audio e toca via aplay.
Suporta pt-BR e en-US.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import warnings
from pathlib import Path

from cortex.utils.logging import get_logger

log = get_logger(__name__)

# Suprime warning do ONNX Runtime sobre CUDA (nao temos GPU)
os.environ["ORT_TENSORRT_ENGINE_CACHE_ENABLE"] = "0"
warnings.filterwarnings("ignore", message=".*CUDAExecutionProvider.*")

CORTEX_ROOT = Path.home() / "cortex"
PIPER_BIN = CORTEX_ROOT / "data" / "piper" / "piper" / "piper"
PIPER_VOICES = CORTEX_ROOT / "data" / "piper" / "voices"

VOICES = {
    "pt-BR-faber": PIPER_VOICES / "pt_BR-faber-medium.onnx",
    "pt-BR-edresson": PIPER_VOICES / "pt_BR-edresson-low.onnx",
    "en-US-amy": PIPER_VOICES / "en_US-amy-medium.onnx",
}


class TTSEngine:
    """Motor de sintese de voz."""

    def __init__(
        self,
        voice: str = "pt-BR-faber",
        speaker_id: int | None = None,
    ) -> None:
        if voice not in VOICES:
            raise ValueError(f"voz desconhecida: {voice}. Opcoes: {list(VOICES.keys())}")
        if not VOICES[voice].exists():
            raise FileNotFoundError(f"modelo de voz nao encontrado: {VOICES[voice]}")

        self.voice = voice
        self.voice_path = VOICES[voice]
        self.speaker_id = speaker_id
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def set_voice(self, voice: str) -> None:
        if voice not in VOICES:
            raise ValueError(f"voz desconhecida: {voice}")
        self.voice = voice
        self.voice_path = VOICES[voice]

    def synthesize(self, text: str, output_path: Path | None = None) -> Path:
        """Gera audio de um texto. Retorna o path do wav."""
        text = text.strip()
        if not text:
            raise ValueError("texto vazio")

        if output_path is None:
            tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            output_path = Path(tmp.name)
            tmp.close()

        argv = [
            str(PIPER_BIN),
            "--model", str(self.voice_path),
            "--output_file", str(output_path),
        ]
        if self.speaker_id is not None:
            argv.extend(["--speaker", str(self.speaker_id)])

        try:
            proc = subprocess.run(
                argv,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("timeout na sintese")

        if proc.returncode != 0:
            raise RuntimeError(f"piper falhou: {proc.stderr.decode()[:200]}")

        return output_path

    def speak(self, text: str) -> None:
        """Sintetiza e toca. Bloqueia ate terminar."""
        with self._lock:
            wav = self.synthesize(text)
            try:
                subprocess.run(
                    ["aplay", "-q", str(wav)],
                    timeout=300,
                    check=False,
                )
            finally:
                wav.unlink(missing_ok=True)

    def speak_async(self, text: str) -> threading.Thread:
        """Sintetiza e toca em thread separada."""
        t = threading.Thread(target=self.speak, args=(text,), daemon=True)
        t.start()
        return t
