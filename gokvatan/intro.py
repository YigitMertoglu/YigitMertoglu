"""Açılış animasyonu (Quinta Software) ve geliştirici logosu: ayar, kare çözme, ses.

Animasyon program açılırken giriş ekranından önce bir kez oynatılır; tıklama veya herhangi bir tuşla geçilir.
Dosya yoksa ya da açılamazsa program animasyonsuz açılır. Ayar istasyona özeldir (config/acilis.json).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import dirs

ASSETS = Path(__file__).resolve().parent / "assets"
VIDEO = ASSETS / "intro.webp"            # 1280x720, 30 kare/sn, kaynak: Quinta-logo-imza.mp4
SOUND = ASSETS / "intro.wav"
LOGO_DARK = ASSETS / "logo_dark.png"     # koyu zemin için (uygulama içi)
LOGO_LIGHT = ASSETS / "logo_light.png"   # açık zemin için (belge, sunum)
BACKGROUND = "#f1f3f4"                   # videonun zemin rengi (kenar çizgisi görünmesin)
MAX_SECONDS = 8.0                        # ne olursa olsun bu süreden sonra giriş ekranına geçilir


@dataclass
class IntroSettings:
    enabled: bool = True
    sound: bool = True

    @staticmethod
    def path() -> Path:
        return dirs().config / "acilis.json"

    @classmethod
    def load(cls) -> "IntroSettings":
        try:
            d = json.loads(cls.path().read_text(encoding="utf-8"))
            return cls(bool(d.get("enabled", True)), bool(d.get("sound", True)))
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


def should_play(argv: Optional[list] = None) -> bool:
    argv = sys.argv[1:] if argv is None else argv
    return "--animasyonsuz" not in argv and IntroSettings.load().enabled and VIDEO.exists()


def fit(src: tuple[int, int], box: tuple[int, int], max_w: int = 1280) -> tuple[int, int]:
    """Kaynağı oranı koruyarak kutuya (ve en fazla max_w genişliğe) sığdırır."""
    w, h = src
    s = min(box[0] / w, box[1] / h, max_w / w)
    return max(1, int(w * s)), max(1, int(h * s))


def load_frames(path: Optional[Path] = None, size: Optional[tuple[int, int]] = None,
                on_frame: Optional[Callable] = None, stop: Optional[threading.Event] = None) -> list:
    """Animasyon karelerini (PIL görüntüsü, süre ms) olarak çözer; isteğe bağlı yeniden boyutlandırır.
    on_frame(görüntü, süre) her kare çözüldüğünde çağrılır (oynatma çözme bitmeden başlayabilsin diye)."""
    from PIL import Image
    out = []
    with Image.open(path or VIDEO) as im:
        i = 0
        while True:
            if stop is not None and stop.is_set():
                break
            try:
                im.seek(i)
            except EOFError:
                break
            im.load()                               # süre bilgisi kare yüklenince okunur
            dur = int(im.info.get("duration") or 33)
            fr = im.convert("RGB")
            if size and fr.size != size:
                fr = fr.resize(size, Image.BILINEAR)
            out.append((fr, dur))
            if on_frame:
                on_frame(fr, dur)
            i += 1
    return out


class Sound:
    """Açılış sesini arka planda çalar; stop() ile hemen susturulur. Ses aygıtı yoksa sessiz kalır."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or SOUND
        self._proc = None
        self._kind = ""

    def play(self) -> None:
        if not self.path.exists():
            return
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            self._snd = pygame.mixer.Sound(str(self.path))
            self._snd.play()
            self._kind = "pygame"
            return
        except Exception:
            pass
        if sys.platform.startswith("win"):
            try:
                import winsound
                winsound.PlaySound(str(self.path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                self._kind = "winsound"
            except Exception:
                pass
            return
        for cmd in (["afplay"], ["paplay"], ["aplay", "-q"]):
            if shutil.which(cmd[0]):
                try:
                    self._proc = subprocess.Popen(cmd + [str(self.path)], stdout=subprocess.DEVNULL,
                                                  stderr=subprocess.DEVNULL)
                    self._kind = cmd[0]
                except OSError:
                    pass
                return

    def stop(self) -> None:
        try:
            if self._kind == "pygame":
                self._snd.stop()
            elif self._kind == "winsound":
                import winsound
                winsound.PlaySound(None, 0)
            elif self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
        except Exception:
            pass
        self._kind = ""
