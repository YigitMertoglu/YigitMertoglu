"""Görüşme kayıtları (telsiz, telefon, dahili hat, yüz yüze koordinasyon).

Kayıtlar ayrı bir hash zincirli dosyada tutulur (AuditLog ile aynı yapı):
geriye dönük değiştirme veya silme verify() ile tespit edilir. Personel
yalnızca kendi kayıtlarını görür; 'records.comms' izni olan (Sistem
Yöneticisi) tüm kayıtları görür.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .audit import AuditLog
from .permissions import Actor, require

CHANNELS = ("Telsiz (VHF)", "Telefon", "Dahili hat", "Yüz yüze", "E-posta", "Datalink / ACARS")
DIRECTIONS = ("Gelen", "Giden", "İç koordinasyon")
PRIORITIES = ("Rutin", "Öncelikli", "Acil")
EVENT = "GORUSME"


class CommsError(ValueError):
    pass


class CommsLog:
    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None):
        self.log = AuditLog(path, log="comms") if path else AuditLog(log="comms")
        self.audit = audit or AuditLog()

    def record(self, actor: Actor, channel: str, direction: str, party: str, subject: str, summary: str,
               flight: str = "", priority: str = "Rutin") -> dict:
        require(actor, "comms.log")
        party, subject, summary, flight = party.strip(), subject.strip(), summary.strip(), flight.strip().upper()
        if channel not in CHANNELS:
            raise CommsError("Geçersiz kanal.")
        if direction not in DIRECTIONS:
            raise CommsError("Geçersiz yön.")
        if priority not in PRIORITIES:
            raise CommsError("Geçersiz öncelik.")
        if not party or len(party) > 80:
            raise CommsError("Karşı taraf 1–80 karakter olmalı.")
        if not subject or len(subject) > 120:
            raise CommsError("Konu 1–120 karakter olmalı.")
        if not summary or len(summary) > 4000:
            raise CommsError("Görüşme özeti 1–4000 karakter olmalı.")
        if len(flight) > 12:
            raise CommsError("Uçuş kodu en fazla 12 karakter.")
        rec = self.log.write(actor.staff_id, EVENT, {
            "name": actor.full_name, "role": actor.role, "channel": channel, "direction": direction, "party": party,
            "flight": flight, "subject": subject, "summary": summary, "priority": priority})
        # Ana denetim kaydına yalnızca başvuru (içerik değil) yazılır
        self.audit.write(actor.staff_id, "COMMS_RECORD", {"ref": rec["hash"][:12], "priority": priority})
        return rec

    def entries(self, viewer: Actor, only_own: bool = False) -> list[dict]:
        require(viewer, "comms.log")
        rows = [r for r in self.log.read() if r.get("event") == EVENT]
        if only_own or not viewer.can("records.comms"):
            rows = [r for r in rows if r.get("actor") == viewer.staff_id]
        return rows

    def verify(self) -> tuple[bool, Optional[int], int]:
        return self.log.verify()
