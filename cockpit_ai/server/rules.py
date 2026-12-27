"""Sunucu tarafı yetki kuralları: hangi belgeyi / kaydı kim okuyabilir, kim yazabilir.

İstemcideki izin denetimleri (require) korunur; bu kurallar onların sunucudaki karşılığıdır. İstemci
kurcalansa bile sunucu, kullanıcının rolünün izin vermediği veriyi göndermez ve kabul etmez.
"""
from __future__ import annotations

from typing import Optional

from ..permissions import Actor

# Kayıt → okuma ve yazma kuralı.
#   all    : bu izinlerden biri varsa tüm kayıtlar; yoksa `own` geçerli
#   own    : True → yalnızca kendi kayıtları (actor veya by); False → hiçbiri (403)
#   append : yazmak için gereken izinlerden biri (None: oturum açmış her personel)
#   actors : actor alanında personelin kendi sicili dışında kabul edilen değerler
LOG_RULES: dict[str, dict] = {
    "audit":    {"all": {"audit.view", "records.logins", "records.ai", "security.view", "security.manage",
                         "session.revoke"},
                 "own": True, "append": None, "actors": {"system", "bridge"}},
    "comms":    {"all": {"records.comms"}, "own": True, "append": {"comms.log"}, "actors": set()},
    "oplog":    {"all": None, "own": True, "append": {"radar.view", "flights.manage", "safety.view"},
                 "actors": set()},
    "handover": {"all": None, "own": True, "append": {"shift.handover"}, "actors": set()},
    "notify":   {"all": None, "own": True, "append": None, "actors": {"system", "anonim"}},
    "sms":      {"all": None, "own": True, "append": {"sms.report", "sms.manage"}, "actors": {"anonim"}},
    "notam":    {"all": {"notam.view", "notam.manage", "radar.view", "safety.view"}, "own": False,
                 "append": {"notam.manage"}, "actors": set()},
}

# Oturum açılmadan (yalnızca istasyon anahtarıyla) yazılabilen kayıtlar ve actor değerleri:
# arka plan servisleri (köprü) ve uygulama açılış olayları.
STATION_ONLY_APPEND = {"audit": {"system", "bridge"}, "notify": {"system"}}
# Bildirim kaydına istasyonlar yalnızca istek ve onay yazar; bildirim, gönderim ve yükseltme kayıtlarını sunucu yazar.
NOTIFY_CLIENT_EVENTS = {"BILDIRIM_ISTEK", "BILDIRIM_ONAY"}

# Belge → okuma / yazma.
DOC_READ_STATION_ONLY = {"policy"}            # giriş ekranı politikayı oturum açmadan okuyabilir
DOC_WRITE = {"policy": {"security.manage"}, "notify": {"notify.manage"}}
DOC_DOMAIN_ONLY = {"accounts", "sessions"}     # yalnızca alan uçlarıyla değiştirilir

SESSIONS_ALL = {"session.revoke", "security.view", "security.manage"}
ACCOUNT_EMAIL_VISIBLE = None                  # şimdilik tüm personel (bildirim alıcıları istemcide çözülüyor)

# Anonim emniyet bildirimi: bu kayıtlarda actor "anonim" ise personel ve istasyon eklenmez.
ANONYMOUS_LOGS = {"sms", "notify"}

SECRET_ACCOUNT_FIELDS = ("salt", "pin_hash", "iterations")


def any_of(actor: Optional[Actor], perms: Optional[set]) -> bool:
    if perms is None:
        return actor is not None
    return actor is not None and any(actor.can(p) for p in perms)


def log_read_scope(actor: Optional[Actor], log: str) -> str:
    """'all' | 'own' | 'none'"""
    rule = LOG_RULES[log]
    if actor is None:
        return "none"
    if any_of(actor, rule["all"]):
        return "all"
    return "own" if rule["own"] else "none"


def sanitize_accounts(data: Optional[dict], viewer: Optional[Actor] = None) -> dict:
    """İstemciye giden hesap listesi: PIN özeti, tuz ve iterasyon gönderilmez. E-posta adresi kişisel veridir:
    personel yönetimi yetkisi olmayan personel başkalarının adresini maskeli görür (a***@kurum.gov.tr)."""
    from ..accounts import mask_email
    full = viewer is not None and viewer.can("admin.users")
    out = []
    for a in (data or {}).get("accounts", []):
        a = {k: v for k, v in a.items() if k not in SECRET_ACCOUNT_FIELDS}
        if a.get("email") and not full and (viewer is None or a.get("staff_id") != viewer.staff_id):
            a["email"] = mask_email(a["email"])
        out.append(a)
    return {"accounts": out}


def filter_sessions(data: Optional[dict], actor: Actor) -> dict:
    data = data if isinstance(data, dict) else {}
    if any_of(actor, SESSIONS_ALL):
        return data
    return {sid: s for sid, s in data.items() if s.get("staff_id") == actor.staff_id}
