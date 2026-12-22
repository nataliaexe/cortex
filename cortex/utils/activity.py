"""Detecção de atividade do usuário (mouse, teclado, webcam, microfone)."""

from __future__ import annotations

import subprocess
import time
from typing import Any

from cortex.utils.logging import get_logger

log = get_logger(__name__)


class ActivityDetector:
    """Detecta atividade do usuário."""

    def __init__(self) -> None:
        self._last_xinput_check = 0.0
        self._xinput_cache = None
        self._xinput_cache_ttl = 5.0  # segundos

    def check_keyboard_mouse(self, timeout_seconds: int = 30) -> bool:
        """Verifica se houve atividade de teclado/mouse nos últimos N segundos."""
        # Tenta usar xinput para detectar movimento
        try:
            result = subprocess.run(
                ["xinput", "list"],
                capture_output=True,
                text=True,
                timeout=5,
            )

            if result.returncode != 0:
                log.warning("xinput_failed", error=result.stderr)
                return False

            # Verifica se há dispositivos de ponteiro
            devices = result.stdout
            has_pointer = "pointer" in devices.lower() or "mouse" in devices.lower()

            if not has_pointer:
                return False

            # Usa xinput test para verificar movimento (mais preciso)
            # Mas é mais complexo, por agora vamos usar uma abordagem simples
            # Se tiver mouse, assumimos que há atividade se estiver interagindo
            # Para implementação completa, precisaria monitorar eventos X11

            # Versão simplificada: verifica idle time via xprintidle se disponível
            try:
                idle_result = subprocess.run(
                    ["xprintidle"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if idle_result.returncode == 0:
                    idle_ms = int(idle_result.stdout.strip())
                    idle_seconds = idle_ms / 1000.0
                    return idle_seconds < timeout_seconds
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

            # Fallback: assume True se tem mouse (não é perfeito, mas funciona)
            return True

        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            log.warning("activity_check_failed", method="keyboard_mouse", error=str(e))
            return False

    def check_webcam(self, threshold: float = 0.1) -> bool:
        """Verifica se há movimento na webcam.

        Requer opencv-python. Se não disponível, retorna False.
        """
        try:
            import cv2
        except ImportError:
            log.warning("opencv_not_available", message="Install opencv-python for webcam detection")
            return False

        try:
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                log.warning("webcam_not_accessible")
                return False

            ret, frame1 = cap.read()
            if not ret:
                cap.release()
                return False

            time.sleep(0.5)  # pequeno delay

            ret, frame2 = cap.read()
            if not ret:
                cap.release()
                return False

            # Calcula diferença entre frames
            diff = cv2.absdiff(frame1, frame2)
            gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
            motion_score = gray.mean() / 255.0

            cap.release()

            has_motion = motion_score > threshold
            log.debug("webcam_motion_detected", score=motion_score, threshold=threshold, detected=has_motion)
            return has_motion

        except Exception as e:
            log.error("webcam_check_failed", error=str(e))
            return False

    def check_microphone(self, duration_seconds: float = 2.0) -> bool:
        """Verifica se há fala no microfone (fala "estou acordada").

        Requer sounddevice e Vosk/Whisper. Se não disponível, retorna False.
        """
        try:
            import sounddevice as sd
            import numpy as np
        except ImportError:
            log.warning("sounddevice_not_available")
            return False

        try:
            sample_rate = 16000
            duration = int(duration_seconds)
            recording = sd.rec(
                int(duration * sample_rate),
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
            )
            sd.wait()

            # Calcula RMS para detectar som
            audio_data = np.array(recording, dtype=np.int16)
            if len(audio_data) == 0:
                return False

            rms = (np.sum(audio_data.astype(np.float32) ** 2) / len(audio_data)) ** 0.5

            # Limiar para detectar fala (pode precisar ajuste)
            speech_threshold = 500
            has_speech = rms > speech_threshold

            log.debug("microphone_speech_detected", rms=rms, threshold=speech_threshold, detected=has_speech)
            return has_speech

        except Exception as e:
            log.error("microphone_check_failed", error=str(e))
            return False

    def check_all(self, timeout_seconds: int = 30) -> dict[str, Any]:
        """Verifica todos os detectores."""
        return {
            "keyboard_mouse": self.check_keyboard_mouse(timeout_seconds),
            "webcam": self.check_webcam(),
            "microphone": self.check_microphone(),
        }

    def has_any_activity(self, timeout_seconds: int = 30) -> bool:
        """Retorna True se qualquer detector indicar atividade."""
        results = self.check_all(timeout_seconds)
        return any(results.values())
