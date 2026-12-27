"""Uyarı tonları. pygame varsa sentezlenmiş ton, Windows'ta winsound, yoksa sessiz."""
from __future__ import annotations

import math
import sys
import threading
import time

_ENGINE = "none"
try:  # pragma: no cover - donanıma bağlı
    import pygame
    pygame.mixer.quit()
    pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
    _ENGINE = "pygame"
except Exception:
    if sys.platform.startswith("win"):
        try:
            import importlib.util
            if importlib.util.find_spec("winsound") is not None:
                _ENGINE = "winsound"
        except (ImportError, ValueError):
            pass


class AlertTone:
    """Kısa, tekrarlamayan uyarı tonları. Tek arka plan iş parçacığında çalınır."""

    SR = 44100
    PATTERNS = {
        "caution": [(880, 140), (0, 60), (880, 140)],                      # TA, yakıt, saha
        "warning": [(1050, 120), (0, 40), (1050, 120), (0, 40), (1050, 120)],  # RA / ayrım kaybı
        "info": [(660, 90)],
    }

    def __init__(self):
        self.engine = _ENGINE
        self.enabled = self.engine != "none"
        self._busy = threading.Lock()

    @property
    def available(self) -> bool:
        return self.engine != "none"

    def _buf(self, freq: float, ms: int, vol: float = 0.3) -> bytes:
        n = int(self.SR * ms / 1000)
        fade = max(1, int(self.SR * 0.008))
        out = bytearray(n * 2)
        for i in range(n):
            env = min(1.0, i / fade, (n - i) / fade)
            v = int(32767 * vol * env * math.sin(2 * math.pi * freq * i / self.SR)) if freq else 0
            out[2 * i] = v & 0xFF
            out[2 * i + 1] = (v >> 8) & 0xFF
        return bytes(out)

    def _play(self, pattern) -> None:
        try:
            for freq, ms in pattern:
                if self.engine == "pygame" and freq:
                    pygame.mixer.Sound(buffer=self._buf(freq, ms)).play()
                elif self.engine == "winsound" and freq:
                    import winsound
                    winsound.Beep(int(freq), int(ms))
                    continue
                time.sleep(ms / 1000)
        except Exception:
            pass
        finally:
            self._busy.release()

    def play(self, kind: str = "caution") -> None:
        if not (self.enabled and self.available):
            return
        if not self._busy.acquire(blocking=False):
            return
        threading.Thread(target=self._play, args=(self.PATTERNS.get(kind, self.PATTERNS["info"]),),
                         daemon=True).start()
