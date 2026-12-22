"""Deteccao de wake word com openWakeWord.

Carrega o modelo custom "ei_cortex" se existir; senao usa
o pre-treinado hey_jarvis como placeholder funcional.
"""

from __future__ import annotations

import os
import threading
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cortex.utils.logging import get_logger

log = get_logger(__name__)

# Suprime warning do ONNX Runtime sobre CUDA (nao temos GPU)
os.environ["ORT_TENSORRT_ENGINE_CACHE_ENABLE"] = "0"
warnings.filterwarnings("ignore", message=".*CUDAExecutionProvider.*")

CORTEX_ROOT = Path.home() / "cortex"
WAKE_MODELS_DIR = CORTEX_ROOT / "data" / "wake_models"
WAKE_MODELS_DIR.mkdir(parents=True, exist_ok=True)

CUSTOM_MODEL_NAME = "ei_cortex"
CUSTOM_MODEL_PATH = WAKE_MODELS_DIR / f"{CUSTOM_MODEL_NAME}.onnx"


@dataclass(slots=True)
class WakeDetection:
    phrase: str
    confidence: float
    timestamp: float


class WakeWordDetector:
    def __init__(
        self,
        model_name: str = CUSTOM_MODEL_NAME,
        threshold: float = 0.5,
        sample_rate: int = 16000,
        chunk_size: int = 1280,
    ) -> None:
        self.model_name = model_name
        self.threshold = threshold
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self._model = None
        self._running = False
        self._thread: threading.Thread | None = None

    def _load_model(self) -> None:
        if self._model is not None:
            return

        from openwakeword.model import Model
        import inspect

        custom_path = WAKE_MODELS_DIR / f"{self.model_name}.onnx"

        # descobre a assinatura do Model nesta versao do openWakeWord
        try:
            sig = inspect.signature(Model.__init__)
            params = list(sig.parameters.keys())
        except Exception:
            params = []

        if custom_path.exists():
            log.info("loading_custom_wake_model", path=str(custom_path))
            try:
                self._model = Model(wakeword_model_paths=[str(custom_path)])
            except TypeError:
                self._model = Model(wakeword_models=[str(custom_path)])
            self._actual_model = self.model_name
        else:
            # carrega todos os modelos pre-treinados, filtra depois
            log.warning(
                "custom_wake_model_not_found_using_pretrained",
                path=str(custom_path),
                fallback="hey_jarvis",
            )
            self._actual_model = "hey_jarvis"
            try:
                self._model = Model()
            except TypeError:
                self._model = Model(wakeword_model_paths=[])

    def start(
        self,
        on_detect: Callable[[WakeDetection], None],
        stop_event: threading.Event | None = None,
    ) -> None:
        if self._running:
            return
        self._load_model()
        self._running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(on_detect, stop_event or threading.Event()),
            daemon=True,
        )
        self._thread.start()
        log.info(
            "wake_detector_started",
            model=self._actual_model,
            threshold=self.threshold,
        )

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        log.info("wake_detector_stopped")

    def _run_loop(
        self,
        on_detect: Callable[[WakeDetection], None],
        stop_event: threading.Event,
    ) -> None:
        import sounddevice as sd

        last_detect_time = 0.0
        cooldown = 1.5  # segundos de cooldown apos detectar

        # modelos que aceitamos disparar
        # hey_jarvis eh o padrao enquanto ei_cortex nao existe
        # quando ei_cortex.onnx for criado, sera usado automaticamente
        target_models = set()
        if self._actual_model and self._actual_model != "pretrained":
            target_models.add(self._actual_model)
        if not target_models:
            # fallback: aceita apenas hey_jarvis
            target_models.add("hey_jarvis")

        log.info("wake_filter_active", accepting=list(target_models))

        def audio_callback(indata, frames, time_info, status):
            nonlocal last_detect_time
            if status:
                log.debug("audio_status", status=str(status))
            audio_chunk = indata.flatten()
            prediction = self._model.predict(audio_chunk)
            now = time.time()
            if now - last_detect_time < cooldown:
                return
            for name, score in prediction.items():
                # so aceita os modelos alvo (ignora timer, alexa, weather, etc)
                if name not in target_models:
                    continue
                if score >= self.threshold:
                    last_detect_time = now
                    log.info("wake_word_detected", phrase=name, score=float(score))
                    on_detect(WakeDetection(
                        phrase=name,
                        confidence=float(score),
                        timestamp=now,
                    ))
                    break

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                blocksize=self.chunk_size,
                dtype="int16",
                channels=1,
                callback=audio_callback,
            ):
                log.info("wake_listening", sample_rate=self.sample_rate)
                while self._running and not stop_event.is_set():
                    time.sleep(0.1)
        except Exception as e:
            log.error("wake_loop_failed", error=str(e))
            self._running = False


def train_custom_model(
    phrases: list[str] | None = None,
    n_samples_per_phrase: int = 200,
    n_negative_samples: int = 500,
    output_name: str = CUSTOM_MODEL_NAME,
) -> Path:
    """Treina modelo custom de wake word.

    AVISO: a versao atual do pacote pip do openWakeWord NAO expoe
    a funcao de treino. Para treinar de verdade, precisa clonar o repo:
      git clone https://github.com/dscripka/openWakeWord.git
      cd openWakeWord && pip install -e .

    Por enquanto, essa funcao gera um placeholder que copia hey_jarvis
    com o nome ei_cortex, e avisa que nao eh treinado de verdade.
    """
    log.warning(
        "train_custom_model_stub",
        message="treino real precisa do repo openWakeWord. copiando placeholder.",
    )

    import shutil

    src_dirs = [
        Path.home() / ".local" / "share" / "openwakeword" / "models",
        Path.home() / ".cache" / "openwakeword",
    ]

    src = None
    for d in src_dirs:
        if not d.exists():
            continue
        for candidate in d.glob("hey_jarvis*.onnx"):
            src = candidate
            break
        if src:
            break

    if src is None:
        raise RuntimeError(
            "nao encontrei hey_jarvis.onnx. "
            "Rode `python -c 'from openwakeword.utils import download_models; download_models()'` primeiro."
        )

    dst = WAKE_MODELS_DIR / f"{output_name}.onnx"
    shutil.copy(src, dst)
    log.warning(
        "placeholder_model_created",
        path=str(dst),
        message="esse modelo NAO eh 'ei cortex', eh copia de hey_jarvis. "
                "para treinar de verdade, clone o repo do openWakeWord.",
    )
    return dst
