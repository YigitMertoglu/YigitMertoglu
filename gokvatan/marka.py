"""GÖKVATAN logosu: ekran, simge ve PDF başlığı için görseller.

Kaynak çizimler docs/marka/ altındaki SVG dosyalarıdır; buradaki PNG'ler onlardan üretilmiştir.
Quinta Software (geliştirici) logosu ve açılış animasyonu ayrı dosyalardadır: intro.py.
"""
from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
ISIM_KOYU = ASSETS / "gokvatan_isim_koyu.png"      # yalnızca isim, koyu zemin (pencere başlıkları)
ISIM_ACIK = ASSETS / "gokvatan_isim_acik.png"      # yalnızca isim, açık zemin (PDF)
LOGO_KOYU = ASSETS / "gokvatan_koyu.png"           # isim + "Uçuş Emniyet Sistemleri", koyu zemin
LOGO_ACIK = ASSETS / "gokvatan_acik.png"           # isim + "Uçuş Emniyet Sistemleri", açık zemin
LOGO_KOYU_176 = ASSETS / "gokvatan_koyu_176.png"   # kurulum sihirbazı (Pillow gerekmeden, 176 piksel)
SIMGE = ASSETS / "gokvatan_simge.png"              # uygulama simgesi, 256 piksel
SIMGE_32 = ASSETS / "gokvatan_simge_32.png"


def pdf_isim(canvas, x: float, y: float, height: float) -> float:
    """PDF sayfasına logoyu çizer (sol alt köşe x, y) ve genişliğini döndürür; çizilemezse 0."""
    try:
        from reportlab.lib.utils import ImageReader
        w, h = ImageReader(str(ISIM_ACIK)).getSize()
        width = height * w / h
        canvas.drawImage(str(ISIM_ACIK), x, y, width=width, height=height, mask="auto")
        return width
    except Exception:              # görsel yoksa belge yine üretilir
        return 0.0
