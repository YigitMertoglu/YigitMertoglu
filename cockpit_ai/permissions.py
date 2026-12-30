"""Rol tabanlı erişim denetimi (RBAC).

En az yetki (least privilege) ilkesi: her personel, sicil numarasına tanımlı
rolün izin verdiği modüllere erişir. İzinler arayüzde modül görünürlüğünü,
çekirdekte ise işlemin kendisini (require) denetler.
"""
from __future__ import annotations

from dataclasses import dataclass


class AuthorizationError(PermissionError):
    pass


# İzin → (grup, açıklama). Sıra, yetki matrisinde gösterim sırasıdır.
PERMISSIONS: dict[str, tuple[str, str]] = {
    "radar.view":        ("Operasyon", "Operasyon konsolu: radar, trafik listesi, uyarılar"),
    "schedule.view":     ("Operasyon", "Uçuş tarifesi: geliş / gidiş, kapı, park yeri, rötar ve iptaller"),
    "flights.manage":    ("Operasyon", "Uçuş planı ekleme, düzenleme, kaldırma; rapor"),
    "safety.view":       ("Operasyon", "Emniyet merkezi: yakıt, METAR, divert, TCAS, FTL"),
    "maintenance.view":  ("Operasyon", "Teknik ve bakım: motor durum izleme, MEL"),
    "ground.ops":        ("Operasyon", "Yer hizmetleri: yolcu hakları, rötar işlemleri"),
    "comms.log":         ("Kayıt", "Görüşme kaydı girme ve kendi kayıtlarını görme"),
    "records.comms":     ("Kayıt", "Tüm personelin görüşme kayıtlarını görme"),
    "records.emergency": ("Kayıt", "Acil durum kayıtları"),
    "records.ops":       ("Kayıt", "Operasyon kaydı (uçuş bazlı olaylar)"),
    "records.logins":    ("Kayıt", "Personel giriş / çıkış kayıtları"),
    "records.ai":        ("Kayıt", "Operasyon asistanı sorgu kayıtları"),
    "shift.handover":    ("Kayıt", "Vardiya devir teslimi yapma, kendi rolünün devir kayıtlarını görme"),
    "records.handover":  ("Kayıt", "Tüm rollerin vardiya devir kayıtları"),
    "notam.view":        ("Operasyon", "NOTAM listesi, uçuş brifingi (NOTAM'ların haritaya ve uyarılara yansıması)"),
    "notam.manage":      ("Operasyon", "NOTAM içe aktarma (AIS metni, dosya, gelen klasörü), elle iptal"),
    "sms.report":        ("Emniyet", "Emniyet olay bildirimi; kendi bildirimlerini ve atanan faaliyetleri izleme"),
    "sms.manage":        ("Emniyet", "Emniyet yönetim sistemi: olay inceleme, risk değerlendirme, faaliyet, raporlar"),
    "audit.view":        ("Güvenlik", "Hash zincirli denetim kaydı"),
    "security.view":     ("Güvenlik", "Güvenlik operasyon merkezi (izleme)"),
    "security.manage":   ("Güvenlik", "Erişim politikası, köprü güvenlik duvarı, bütünlük taban çizgisi"),
    "session.revoke":    ("Güvenlik", "Açık oturumu uzaktan sonlandırma"),
    "accounts.unlock":   ("Güvenlik", "Kilitlenen hesabın kilidini kaldırma"),
    "accounts.suspend":  ("Güvenlik", "Hesabı askıya alma / askıyı kaldırma (olay müdahalesi)"),
    "admin.users":       ("Yönetim", "Personel hesabı oluşturma, rol ve PIN atama, silme"),
    "notify.manage":     ("Yönetim", "Olay bildirimi kuralları, e-posta sunucusu, tüm bildirimleri görme"),
    "ai.use":            ("Destek", "Operasyon asistanı"),
}

ROLES: dict[str, tuple[str, frozenset]] = {
    "admin": ("Sistem Yöneticisi", frozenset(PERMISSIONS)),
    "ops": ("Uçuş Harekât Uzmanı", frozenset({
        "radar.view", "flights.manage", "safety.view", "comms.log", "records.emergency", "records.ops", "ai.use",
        "shift.handover", "sms.report", "notam.view", "notam.manage", "schedule.view"})),
    "captain": ("Kaptan Pilot", frozenset({
        "radar.view", "safety.view", "comms.log", "ai.use", "shift.handover", "sms.report", "notam.view",
        "schedule.view"})),
    "atc": ("Hava Trafik Kontrolörü", frozenset({
        "radar.view", "safety.view", "comms.log", "records.emergency", "ai.use", "shift.handover", "sms.report",
        "notam.view", "schedule.view"})),
    "technical": ("Teknik Ekip", frozenset({
        "maintenance.view", "comms.log", "ai.use", "shift.handover", "sms.report", "notam.view", "schedule.view"})),
    "ground": ("Yer Hizmetleri", frozenset({
        "ground.ops", "comms.log", "ai.use", "shift.handover", "sms.report", "schedule.view"})),
    "cybersecurity": ("Siber Güvenlik", frozenset({
        "audit.view", "records.logins", "records.ai", "security.view", "security.manage", "session.revoke",
        "accounts.unlock", "accounts.suspend", "comms.log", "ai.use", "shift.handover", "sms.report"})),
    "safety": ("Emniyet Yöneticisi", frozenset({
        "radar.view", "safety.view", "records.emergency", "records.ops", "comms.log", "ai.use", "shift.handover",
        "sms.report", "sms.manage", "notam.view", "schedule.view"})),
}


def role_label(role: str) -> str:
    return ROLES.get(role, (role, frozenset()))[0]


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
