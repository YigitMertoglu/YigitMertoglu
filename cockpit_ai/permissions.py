"""Rol tabanlı erişim denetimi (RBAC).

En az yetki (least privilege) ilkesi: her rol yalnızca işi için gereken
modüllere erişir. main.py şu izinleri kontrol eder:
  radar.view       — radar, uçuş listesi, canlı takip
  flights.manage   — uçuş ekleme/düzenleme/silme, rapor, firma ayarları
  safety.view      — Emniyet Merkezi (yakıt, METAR, divert, FTL, TCAS)
  maintenance.view — motor sağlığı / arıza değerlendirme
  ground.ops       — yer hizmetleri, yolcu hakları
  audit.view       — denetim kaydı, güvenlik olayları
  admin.users      — personel hesap yönetimi
  ai.use           — CockpitAI asistanı
"""
from __future__ import annotations

from dataclasses import dataclass


class AuthorizationError(PermissionError):
    pass


ROLES: dict[str, tuple[str, frozenset]] = {
    "admin": ("Sistem Yöneticisi", frozenset({
        "radar.view", "flights.manage", "safety.view", "maintenance.view", "ground.ops",
        "audit.view", "admin.users", "ai.use"})),
    "ops": ("Uçuş Harekât Uzmanı", frozenset({
        "radar.view", "flights.manage", "safety.view", "ai.use"})),
    "captain": ("Kaptan Pilot", frozenset({
        "radar.view", "safety.view", "ai.use"})),
    "atc": ("Hava Trafik Kontrolörü", frozenset({
        "radar.view", "safety.view", "ai.use"})),
    "technical": ("Teknik Ekip", frozenset({
        "maintenance.view", "ai.use"})),
    "ground": ("Yer Hizmetleri", frozenset({
        "ground.ops", "ai.use"})),
    "cybersecurity": ("Siber Güvenlik", frozenset({
        "audit.view", "ai.use"})),
}


@dataclass(frozen=True)
class Actor:
    staff_id: str
    full_name: str
    role: str

    @property
    def role_label(self) -> str:
        return ROLES.get(self.role, (self.role, frozenset()))[0]

    @property
    def permissions(self) -> frozenset:
        return ROLES.get(self.role, ("", frozenset()))[1]

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def require(actor: "Actor | None", permission: str) -> None:
    if actor is None:
        raise AuthorizationError("Oturum açılmamış.")
    if not actor.can(permission):
        raise AuthorizationError(f"'{actor.role_label}' rolü '{permission}' iznine sahip değil.")
