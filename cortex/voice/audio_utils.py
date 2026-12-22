"""Utilitarios de audio (beeps, sons do sistema)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from cortex.utils.logging import get_logger

log = get_logger(__name__)


def play_sound(path: str | Path) -> None:
    """Toca um arquivo de audio."""
    try:
        subprocess.run(
            ["aplay", "-q", str(path)],
            timeout=10, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        log.warning("play_sound_failed", path=str(path), error=str(e))


def play_beep(short: bool = True) -> None:
    """Beep curto para confirmar deteccao de wake word."""
    candidates = [
        "/usr/share/sounds/freedesktop/stereo/message.oga",
        "/usr/share/sounds/freedesktop/stereo/complete.oga",
        "/usr/share/sounds/freedesktop/stereo/bell.oga",
    ]
    if short:
        for p in candidates[:1]:
            if Path(p).exists():
                play_sound(p)
                return
    for p in candidates:
        if Path(p).exists():
            play_sound(p)
            return


def play_listening_sound() -> None:
    play_sound("/usr/share/sounds/freedesktop/stereo/message-new-instant.oga")


def play_done_sound() -> None:
    play_sound("/usr/share/sounds/freedesktop/stereo/complete.oga")
