"""CockpitAI — GÖKVATAN için güvenli erişim, rol tabanlı yetki ve karar destek paketi.

Alt modüller:
  permissions : Roller, izinler, Actor, require()
  accounts    : PBKDF2 ile korunan sicil no + PIN hesapları, kilitleme
  audit       : Hash zincirli, kurcalanmaya dayanıklı denetim kaydı
  engine      : Rol farkındalıklı karar destek motoru (avionics + Ollama)
  ui          : Tkinter giriş ve asistan pencereleri
  bridge      : EFB/tablet entegrasyonu için localhost JSON API
  admin       : Personel hesap yönetim paneli
"""
from __future__ import annotations

from typing import Optional

from .permissions import Actor, AuthorizationError, require

__all__ = ["Actor", "AuthorizationError", "require", "open_cockpit_ai"]
__version__ = "4.0.0"


def open_cockpit_ai(parent, actor: Optional[Actor], context=None):
    """CockpitAI penceresini açar. parent'ta `cockpit_context()` varsa canlı bağlam olarak kullanılır."""
    from .ui import CockpitAIWindow  # tkinter'ı yalnızca gerektiğinde yükle

    if actor is None:
        return None
    require(actor, "ai.use")
    if context is None and hasattr(parent, "cockpit_context"):
        context = parent.cockpit_context
    return CockpitAIWindow(parent, actor, context)
