"""Rotas de voz: transcricao (Whisper) e sintese (Piper).

O frontend grava audio via MediaRecorder, envia como blob multipart,
e recebe o texto transcrito de volta. Depois envia o texto pro /chat
normal.

Para sintese: recebe texto, retorna audio wav (Piper).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from cortex.utils.logging import get_logger
from server.deps import get_state

log = get_logger(__name__)

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/transcribe")
async def transcribe(
    audio: UploadFile = File(..., description="arquivo de audio (webm, wav, mp3)"),
    language: str = Form("pt"),
):
    """Transcreve um blob de audio usando Whisper (Groq) com fallback Vosk."""
    from cortex.voice.whisper_client import WhisperClient, WhisperUnavailable
    from cortex.voice.stt import STTEngine

    # salva o upload num arquivo temporario
    suffix = Path(audio.filename or "audio.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        content = await audio.read()
        f.write(content)
        tmp_path = Path(f.name)

    log.info("transcribe_request", size=len(content), suffix=suffix, language=language)

    try:
        # tenta whisper primeiro
        try:
            client = WhisperClient()
            result = client.transcribe(tmp_path, language=language)
            return {
                "text": result.text,
                "language": result.language,
                "backend": "whisper",
                "duration": result.duration,
            }
        except WhisperUnavailable as e:
            log.warning("whisper_unavailable_fallback_vosk", error=str(e))

        # fallback: vosk local
        engine = STTEngine(language=language)
        import soundfile as sf
        data, sr = sf.read(str(tmp_path))
        # reamostragem simples: so se for diferente
        if sr != engine.sample_rate:
            import numpy as np
            from math import gcd
            from scipy.signal import resample_poly
            g = gcd(int(sr), engine.sample_rate)
            data = resample_poly(data, engine.sample_rate // g, int(sr) // g)
        # escreve como wav 16kHz mono
        import numpy as np
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            wav_path = Path(f.name)
        sf.write(str(wav_path), data, engine.sample_rate, subtype="PCM_16")

        # transcreve com vosk
        import vosk
        import json as _json
        model = engine._models[language]
        rec = vosk.KaldiRecognizer(model, engine.sample_rate)
        with open(wav_path, "rb") as fh:
            while True:
                chunk = fh.read(4000)
                if not chunk:
                    break
                rec.AcceptWaveform(chunk)
        final = _json.loads(rec.FinalResult())
        wav_path.unlink(missing_ok=True)

        return {
            "text": (final.get("text") or "").strip(),
            "language": language,
            "backend": "vosk",
            "duration": 0.0,
        }

    except Exception as e:
        log.error("transcribe_failed", error=str(e))
        raise HTTPException(status_code=500, detail=f"erro: {type(e).__name__}: {e}")
    finally:
        tmp_path.unlink(missing_ok=True)


class SynthesizeRequest(BaseModel):
    text: str
    voice: str = "pt-BR-faber"


@router.post("/synthesize")
async def synthesize(payload: SynthesizeRequest):
    """Sintetiza texto em audio via Piper. Retorna wav."""
    from cortex.voice.tts import TTSEngine, VOICES

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="texto vazio")

    if payload.voice not in VOICES:
        raise HTTPException(status_code=400, detail=f"voz invalida: {payload.voice}")

    try:
        tts = TTSEngine(voice=payload.voice)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            wav_path = Path(f.name)
        tts.synthesize(text, wav_path)
        return FileResponse(str(wav_path), media_type="audio/wav", filename="response.wav")
    except Exception as e:
        log.error("synthesize_failed", error=str(e))
        raise HTTPException(status_code=500, detail=f"erro: {type(e).__name__}: {e}")
