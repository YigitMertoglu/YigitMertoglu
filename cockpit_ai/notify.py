"""Olay bildirimi (e-posta).

Kritik bir olay olduğunda (acil durum, MAYDAY FUEL, TCAS RA, hesap kilitlenmesi,
bütünlük bozulması ...) kurala göre ilgili rollerdeki personele ve tanımlı ek
adreslere kurumun kendi e-posta sunucusu (SMTP) üzerinden ileti gönderilir.

  * Her bildirim hash zincirli "notify" kaydına yazılır; gönderim sonucu, personel
    onayı ve üst kademeye yükseltme de aynı kayda eklenir. Böylece bir olay
    incelemesinde "kime, ne zaman haber verildi, kim gördü" sorusunun cevabı hazırdır.
  * Aynı olay belirli süre içinde tekrar gönderilmez (tüm istasyonlar ortak kayda bakar).
  * Onaylanmayan ACİL bildirim, belirlenen süre sonunda üst kademe rollerine iletilir.
  * Bildirim kuralları ortak belgedir (merkezi sunucu modunda tüm istasyonlar paylaşır).
  * Yerel modda e-posta sunucusu ayarı (parola içerir) bu istasyonda tutulur ve iletiyi istasyon gönderir.
    Merkezi sunucu modunda istasyon yalnızca bildirim isteği (BILDIRIM_ISTEK) gönderir; alıcıları
    belirleyen, kaydı yazan, e-postayı gönderen ve üst kademeye ileten sunucudur. E-posta sunucusu
    ayarı ve parolası yalnızca sunucuda tutulur, personel e-posta adresleri istasyonlara gitmez.
  * E-posta adresleri kişisel veridir: kayıtlara maskeli yazılır.

Çağıranlar `post(...)` kullanır; iş arka plandaki tek iş parçacığında yapılır,
arayüz ve operasyon döngüsü hiçbir zaman e-posta sunucusunu beklemez.
"""
from __future__ import annotations

import contextvars
import copy
import queue
import secrets
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Optional

from . import paths
from .audit import AuditLog
from .permissions import ROLES, Actor, require, role_label
from .policy import this_station
from .store import StoreError, get_store

EVENT = "BILDIRIM"
EV_SENT = "BILDIRIM_GONDERIM"
EV_ACK = "BILDIRIM_ONAY"
EV_ESC = "BILDIRIM_YUKSELTME"
EV_REQUEST = "BILDIRIM_ISTEK"            # merkezi sunucu modunda istasyonun bildirim isteği
CLIENT_EVENTS = {EV_REQUEST, EV_ACK}     # sunucu modunda istasyonların yazabildiği bildirim olayları

LEVELS = ("ACİL", "UYARI", "BİLGİ")

# kategori → (başlık, düzey, varsayılan roller, varsayılan açık mı)
CATEGORIES: dict[str, tuple[str, str, tuple, bool]] = {
    "emergency": ("Acil durum bildirimi", "ACİL", ("admin", "ops", "atc"), True),
    "fuel":      ("Yakıt acil durumu (MINIMUM / MAYDAY FUEL)", "ACİL", ("ops", "atc"), True),
    "traffic":   ("Trafik çatışması (TCAS RA / ayrım kaybı)", "ACİL", ("atc",), True),
    "divert":    ("Divert kararı", "UYARI", ("ops", "ground"), True),
    "schedule":  ("Uçuş tarifesi: iptal, divert, kaynak kesintisi", "UYARI", ("ops", "ground"), True),
    "airspace":  ("Kısıtlı hava sahası ihlali", "UYARI", ("atc",), True),
    "account":   ("Hesap kilitlenmesi", "UYARI", ("cybersecurity",), True),
    "integrity": ("Program veya kayıt bütünlüğü bozulması", "ACİL", ("cybersecurity", "admin"), True),
    "station":   ("İstasyon veri deposu değişikliği", "UYARI", ("cybersecurity",), True),
    "handover":  ("Vardiya devri", "BİLGİ", ("admin",), False),
    "sms":       ("Emniyet olay bildirimi (EYS)", "UYARI", ("admin", "safety"), True),
    "sms_risk":  ("Kabul edilemez risk değerlendirmesi", "ACİL", ("admin", "safety"), True),
    "sms_overdue": ("Süresi geçen düzeltici faaliyet", "UYARI", ("admin", "safety"), True),
}

DEFAULT_RULES = {
    "enabled": True,
    "dedupe_minutes": 15,
    "escalation_minutes": 5,
    "escalation_roles": ["admin"],
    "categories": {k: {"enabled": on, "roles": list(roles), "emails": [], "escalate": lvl == "ACİL"}
                   for k, (_t, lvl, roles, on) in CATEGORIES.items()},
}

DEFAULT_SMTP = {"enabled": False, "host": "", "port": 587, "security": "starttls", "user": "", "password": "",
                "sender": "", "sender_name": "GÖKVATAN Bildirim"}
SECURITY_MODES = {"starttls": "STARTTLS (587)", "ssl": "SSL/TLS (465)", "none": "Şifresiz (yalnızca iç ağ testi)"}


class NotifyError(ValueError):
    pass


class MailError(RuntimeError):
    pass


def _log() -> AuditLog:
    return AuditLog(log="notify")


def _now() -> datetime:
    return datetime.now()


def _ts(r: dict) -> datetime:
    try:
        return datetime.fromisoformat(str(r.get("ts", ""))[:19])
    except ValueError:
        return datetime.min


# ================================================================= kurallar
def _remote():
    """Merkezi sunucu (API v2) deposu ise o depo, değilse None."""
    s = get_store()
    return s if getattr(s, "api", 0) >= 2 else None


def _remote_call(method: str, path: str, body: Optional[dict] = None) -> dict:
    from .store import CredentialsError, Forbidden, LoginRequired, Offline, Rejected
    try:
        return _remote().call(method, path, body)
    except Forbidden as ex:
        raise PermissionError(str(ex)) from None
    except Rejected as ex:
        raise NotifyError(str(ex)) from None
    except (Offline, LoginRequired, CredentialsError) as ex:
        raise NotifyError(f"Merkezi sunucuya ulaşılamıyor: {ex}") from None
    except StoreError as ex:
        raise NotifyError(str(ex)) from None


def load_rules() -> dict:
    rules = copy.deepcopy(DEFAULT_RULES)
    try:
        raw = get_store().get("notify")[0]
    except Exception:
        raw = None
    if isinstance(raw, dict):
        for k in ("enabled", "dedupe_minutes", "escalation_minutes", "escalation_roles"):
            if k in raw:
                rules[k] = raw[k]
        for cat, val in (raw.get("categories") or {}).items():
            if cat in rules["categories"] and isinstance(val, dict):
                rules["categories"][cat].update({k: v for k, v in val.items() if k in ("enabled", "roles", "emails", "escalate")})
    return rules


def validate_rules(rules: dict) -> dict:
    from .accounts import valid_email
    out = copy.deepcopy(DEFAULT_RULES)
    out["enabled"] = bool(rules.get("enabled", True))
    try:
        out["dedupe_minutes"] = int(rules.get("dedupe_minutes", 15))
        out["escalation_minutes"] = int(rules.get("escalation_minutes", 5))
    except (TypeError, ValueError):
        raise NotifyError("Süreler tam sayı olmalıdır.") from None
    if not 1 <= out["dedupe_minutes"] <= 240:
        raise NotifyError("Tekrar engelleme süresi 1–240 dakika olmalıdır.")
    if not 1 <= out["escalation_minutes"] <= 120:
        raise NotifyError("Üst kademeye iletme süresi 1–120 dakika olmalıdır.")
    out["escalation_roles"] = [r for r in rules.get("escalation_roles", []) if r in ROLES]
    for cat, val in (rules.get("categories") or {}).items():
        if cat not in out["categories"]:
            continue
        emails = [e.strip() for e in val.get("emails", []) if e and e.strip()]
        bad = [e for e in emails if not valid_email(e)]
        if bad:
            raise NotifyError(f"{CATEGORIES[cat][0]}: geçersiz adres {bad[0]}")
        if len(emails) > 20:
            raise NotifyError("Bir olay türü için en fazla 20 ek adres tanımlanabilir.")
        out["categories"][cat] = {"enabled": bool(val.get("enabled")), "roles": [r for r in val.get("roles", []) if r in ROLES],
                                  "emails": sorted(set(emails)), "escalate": bool(val.get("escalate"))}
    return out


def save_rules(rules: dict, actor: Actor) -> dict:
    require(actor, "notify.manage")
    new = validate_rules(rules)
    try:
        get_store().update("notify", lambda _old: new)
    except StoreError as ex:
        raise NotifyError(f"Kurallar kaydedilemedi: {ex}") from None
    if getattr(get_store(), "api", 0) >= 2:
        return new                   # merkezi sunucu modunda değişikliği sunucu denetim kaydına yazar
    AuditLog().write(actor.staff_id, "NOTIFY_RULES_CHANGE", {
        "enabled": new["enabled"], "active": [c for c, v in new["categories"].items() if v["enabled"]],
        "escalation_minutes": new["escalation_minutes"], "escalation_roles": new["escalation_roles"]})
    return new


# ================================================================= e-posta sunucusu
def load_smtp() -> dict:
    """Merkezi sunucu modunda ayar sunucudan okunur; parola gelmez ("password_set" bildirir)."""
    import json
    cfg = dict(DEFAULT_SMTP)
    if _remote() is not None:
        try:
            raw = _remote_call("GET", "/v2/notify/smtp")
        except (NotifyError, PermissionError):
            return dict(cfg, server=True, password_set=False)
        cfg.update({k: raw[k] for k in DEFAULT_SMTP if k in raw and k != "password"})
        return dict(cfg, server=True, password_set=bool(raw.get("password_set")))
    try:
        raw = json.loads(paths.smtp_file().read_text("utf-8"))
        if isinstance(raw, dict):
            cfg.update({k: raw[k] for k in DEFAULT_SMTP if k in raw})
    except (OSError, ValueError):
        pass
    return cfg


def save_smtp(cfg: dict, actor: Actor) -> dict:
    """Parola boş bırakılırsa kayıtlı parola korunur."""
    from .accounts import valid_email
    require(actor, "notify.manage")
    if _remote() is not None:
        out = _remote_call("PUT", "/v2/notify/smtp", {k: cfg[k] for k in DEFAULT_SMTP if k in cfg})
        return dict(out, server=True)
    old = load_smtp()
    new = dict(DEFAULT_SMTP)
    new.update({k: cfg[k] for k in DEFAULT_SMTP if k in cfg})
    new["host"] = str(new["host"]).strip()
    new["sender"] = str(new["sender"]).strip()
    new["user"] = str(new["user"]).strip()
    if not new["password"]:
        new["password"] = old.get("password", "")
    try:
        new["port"] = int(new["port"])
    except (TypeError, ValueError):
        raise NotifyError("Port bir sayı olmalıdır.") from None
    if new["security"] not in SECURITY_MODES:
        raise NotifyError("Geçersiz bağlantı güvenliği.")
    if new["enabled"]:
        if not new["host"] or " " in new["host"]:
            raise NotifyError("E-posta sunucusu adresi girilmelidir.")
        if not 1 <= new["port"] <= 65535:
            raise NotifyError("Port 1–65535 arasında olmalıdır.")
        if not valid_email(new["sender"]):
            raise NotifyError("Gönderen adresi geçerli bir e-posta olmalıdır.")
    paths.write_json_atomic(paths.smtp_file(), new)
    AuditLog().write(actor.staff_id, "SMTP_CONFIG", {
        "host": this_station(), "server": f"{new['host']}:{new['port']}", "security": new["security"],
        "enabled": new["enabled"], "password_changed": bool(cfg.get("password"))})
    return new


def send_mail(cfg: dict, to: list[str], subject: str, body: str, timeout: float = 15) -> None:
    """Alıcılar birbirini görmez (gizli alıcı); hata halinde MailError."""
    if not cfg.get("enabled") or not cfg.get("host"):
        raise MailError("E-posta sunucusu tanımlı değil veya kapalı.")
    if not to:
        raise MailError("Alıcı yok.")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg.get("sender_name") or "GÖKVATAN", cfg["sender"]))
    msg["To"] = formataddr(("GÖKVATAN bildirim listesi", cfg["sender"]))
    msg["Message-ID"] = make_msgid(domain=cfg["sender"].split("@")[-1])
    msg["X-Priority"] = "1" if subject.startswith("[GÖKVATAN ACİL]") else "3"
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body)
    ctx = ssl.create_default_context()
    try:
        if cfg["security"] == "ssl":
            smtp = smtplib.SMTP_SSL(cfg["host"], int(cfg["port"]), timeout=timeout, context=ctx)
        else:
            smtp = smtplib.SMTP(cfg["host"], int(cfg["port"]), timeout=timeout)
        with smtp:
            smtp.ehlo()
            if cfg["security"] == "starttls":
                smtp.starttls(context=ctx)
                smtp.ehlo()
            if cfg.get("user"):
                smtp.login(cfg["user"], cfg.get("password", ""))
            refused = smtp.send_message(msg, from_addr=cfg["sender"], to_addrs=list(to))
            if refused and len(refused) == len(to):
                raise MailError("Sunucu tüm alıcıları reddetti.")
    except smtplib.SMTPAuthenticationError:
        raise MailError("E-posta sunucusu kullanıcı adı veya parolayı kabul etmedi.") from None
    except (smtplib.SMTPException, OSError, ssl.SSLError) as ex:
        raise MailError(f"Gönderilemedi: {ex}") from None


# ================================================================= alıcılar
def _recipients(roles: list, extra: list) -> tuple[list[str], list[str]]:
    """(personel sicilleri, e-posta adresleri)"""
    from .accounts import AccountStore
    staff, emails = [], []
    try:
        accs = AccountStore().list()
    except Exception:
        accs = []
    for a in accs:
        if a.active and a.role in roles:
            staff.append(a.staff_id)
            if a.email:
                emails.append(a.email)
    return staff, sorted(set(emails) | set(extra))


def _format(n: dict, escalated: bool = False, minutes: int = 0) -> tuple[str, str]:
    lvl = n["level"]
    subject = f"[GÖKVATAN {lvl}] {n['subject']}"
    if escalated:
        subject = f"[GÖKVATAN {lvl} — ONAYLANMADI] {n['subject']}"
    t = _ts(n)
    utc = datetime.now(timezone.utc) - (datetime.now() - t) if t != datetime.min else datetime.now(timezone.utc)
    lines = [f"GÖKVATAN — {lvl} BİLDİRİMİ", ""]
    if escalated:
        lines += [f"Bu bildirim {minutes} dakika içinde hiçbir sorumlu tarafından onaylanmadığı için size iletilmiştir.", ""]
    lines += [f"Olay      : {CATEGORIES.get(n['category'], (n['category'],))[0]}",
              f"Konu      : {n['subject']}",
              f"Zaman     : {t:%d.%m.%Y %H:%M} yerel  /  {utc:%H:%MZ}",
              f"İstasyon  : {n.get('host', '')}",
              f"Referans  : {n['id']}",
              "", n.get("body", ""), "",
              "Bu bildirimi gördüğünüzü GÖKVATAN > Bildirimler ekranından onaylayın."]
    if n.get("escalate") and not escalated:
        lines.append("Onaylanmazsa belirlenen süre sonunda üst kademeye iletilir.")
    lines += ["", "Bu ileti GÖKVATAN tarafından otomatik gönderilmiştir; yanıtlamayınız."]
    return subject, "\n".join(lines)


# ================================================================= olay → bildirim
_dedupe_lock = threading.Lock()
_recent_keys: dict[str, float] = {}


def _is_duplicate(key: str, minutes: int, rows: list) -> bool:
    now = time.time()
    if now - _recent_keys.get(key, 0) < minutes * 60:
        return True
    limit = _now() - timedelta(minutes=minutes)
    for r in reversed(rows[-500:]):
        if r.get("event") == EVENT and (r.get("details") or {}).get("key") == key and _ts(r) >= limit:
            return True
    return False


def emit(category: str, key: str, subject: str, body: str = "", ref: str = "", actor: str = "system",
         send: bool = True, extra: Optional[dict] = None) -> Optional[dict]:
    """Bildirimi kaydeder ve (send=True ise) e-postayı gönderir. Tekrar ise None döner.
    Merkezi sunucu modunda yalnızca istek gönderilir (bağlantı yoksa kuyruğa alınır); None döner."""
    if category not in CATEGORIES:
        raise NotifyError(f"Bilinmeyen olay türü: {category}")
    if _remote() is not None:
        req = {"category": category, "key": str(key)[:200], "subject": subject[:160], "body": body[:3000],
               "ref": str(ref)[:80]}
        try:
            _remote().append("notify", {"ts": _now().isoformat(timespec="seconds"), "actor": actor,
                                        "event": EV_REQUEST, "details": req})
        except StoreError:
            pass                 # yetkisiz / oturumsuz istek: bildirim operasyonu durdurmaz
        return None
    rules = load_rules()
    rule = rules["categories"][category]
    if not rules["enabled"] or not rule["enabled"]:
        return None
    key = f"{category}:{key}"
    with _dedupe_lock:
        log = _log()
        if _is_duplicate(key, rules["dedupe_minutes"], log.read()):
            return None
        _recent_keys[key] = time.time()
        staff, emails = _recipients(rule["roles"], rule["emails"])
        details = {"id": secrets.token_hex(3).upper(), "category": category, "level": CATEGORIES[category][1],
                   "key": key, "subject": subject[:160], "body": body[:3000], "ref": ref, "roles": rule["roles"],
                   "staff": staff, "external": len(rule["emails"]), "mail_to": len(emails),
                   "escalate": bool(rule["escalate"] and rules["escalation_roles"]),
                   "host": "" if actor == "anonim" else this_station()}       # anonim emniyet bildirimi
        details.update(extra or {})
        rec = log.write(actor, EVENT, details)
    n = dict(details, ts=rec.get("ts", ""))
    if send:
        _deliver(n, emails)
    return n


def _deliver(n: dict, emails: list, escalated: bool = False, minutes: int = 0) -> bool:
    if not emails:
        _log().write("system", EV_SENT, {"id": n["id"], "ok": False, "to": 0, "escalated": escalated,
                                         "error": "Alıcı e-posta adresi tanımlı değil"})
        return False
    subject, body = _format(n, escalated, minutes)
    try:
        send_mail(load_smtp(), emails, subject, body)
        ok, err = True, ""
    except MailError as ex:
        ok, err = False, str(ex)
    _log().write("system", EV_SENT, {"id": n["id"], "ok": ok, "to": len(emails), "escalated": escalated,
                                     "error": err, "host": this_station()})
    return ok


# ================================================================= gelen kutusu
def _state(rows: list) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        ev, d = r.get("event"), r.get("details") or {}
        if ev == EVENT:
            out[d["id"]] = dict(d, ts=r.get("ts", ""), acks=[], sends=[], escalated=None,
                                ref_hash=(r.get("hash") or "")[:12], pending=bool(r.get("pending")))
        elif d.get("id") in out:
            n = out[d["id"]]
            if ev == EV_ACK:
                n["acks"].append({"staff_id": r.get("actor"), "name": d.get("name", ""), "role": d.get("role", ""),
                                  "ts": r.get("ts", "")})
            elif ev == EV_SENT:
                n["sends"].append(dict(d, ts=r.get("ts", "")))
            elif ev == EV_ESC and n["escalated"] is None:
                n["escalated"] = dict(d, ts=r.get("ts", ""))
    return out


def _addressed(n: dict, viewer: Actor) -> bool:
    if viewer.role in n.get("roles", []) or viewer.staff_id in n.get("staff", []):
        return True
    esc = n.get("escalated")
    return bool(esc and viewer.role in esc.get("roles", []))


def notifications(viewer: Actor, hours: Optional[int] = 72) -> list[dict]:
    """Personele gelen bildirimler (yönetici: hepsi), en yenisi başta."""
    items = list(_state(_log().read()).values())
    if not viewer.can("notify.manage"):
        items = [n for n in items if _addressed(n, viewer)]
    if hours:
        limit = _now() - timedelta(hours=hours)
        items = [n for n in items if _ts(n) >= limit]
    return sorted(items, key=lambda n: n.get("ts", ""), reverse=True)


def unacknowledged(viewer: Actor, hours: int = 24) -> list[dict]:
    return [n for n in notifications(viewer, hours) if not n["acks"] and n["level"] != "BİLGİ"
            and _addressed(n, viewer)]


def acknowledge(viewer: Actor, nid: str) -> None:
    n = _state(_log().read()).get(nid)
    if n is None:
        raise NotifyError("Bildirim bulunamadı.")
    if not (_addressed(n, viewer) or viewer.can("notify.manage")):
        raise NotifyError("Bu bildirim size gönderilmemiş.")
    if any(a["staff_id"] == viewer.staff_id for a in n["acks"]):
        return
    _log().write(viewer.staff_id, EV_ACK, {"id": nid, "name": viewer.full_name, "role": viewer.role})


def escalate_due(now: Optional[datetime] = None, send: bool = True) -> list[str]:
    """Süresi içinde onaylanmayan bildirimleri üst kademe rollerine iletir (sunucu modunda sunucu yapar)."""
    if _remote() is not None:
        return []
    rules = load_rules()
    roles = rules["escalation_roles"]
    if not roles:
        return []
    now = now or _now()
    limit = now - timedelta(minutes=rules["escalation_minutes"])
    out = []
    with _dedupe_lock:
        state = _state(_log().read())
        for n in state.values():
            if not n.get("escalate") or n["acks"] or n["escalated"] is not None or n.get("pending"):
                continue
            t = _ts(n)
            if t > limit or t < now - timedelta(hours=12):
                continue
            staff, emails = _recipients(roles, [])
            _log().write("system", EV_ESC, {"id": n["id"], "roles": roles, "staff": staff,
                                            "minutes": rules["escalation_minutes"], "host": this_station()})
            out.append((n, emails))
    for n, emails in out:
        if send:
            _deliver(n, emails, escalated=True, minutes=rules["escalation_minutes"])
    return [n["id"] for n, _e in out]


# ================================================================= arka plan
_q: "queue.Queue" = queue.Queue(maxsize=500)
_worker_started = False
_worker_lock = threading.Lock()


def _worker() -> None:
    while True:
        ctx, fn, args, kw = _q.get()
        try:
            ctx.run(fn, *args, **kw)
        except Exception:       # bildirim hatası operasyonu hiçbir koşulda durdurmamalı
            pass
        finally:
            _q.task_done()


def _submit(fn, *args, **kw) -> None:
    global _worker_started
    with _worker_lock:
        if not _worker_started:
            threading.Thread(target=_worker, daemon=True, name="gv-notify").start()
            _worker_started = True
    try:
        _q.put_nowait((contextvars.copy_context(), fn, args, kw))   # sunucuda isteğin deposu korunur
    except queue.Full:
        pass


def post(category: str, key: str, subject: str, body: str = "", ref: str = "", actor: str = "system",
         extra: Optional[dict] = None) -> None:
    """Arayüzü bekletmeden bildirim üretir."""
    _submit(emit, category, key, subject, body, ref, actor, True, extra)


def post_escalation_check() -> None:
    _submit(escalate_due)


def wait_idle(timeout: float = 10) -> None:
    """Testler için: kuyruktaki işlerin bitmesini bekler."""
    end = time.time() + timeout
    while _q.unfinished_tasks and time.time() < end:
        time.sleep(0.05)


def send_test(actor: Actor, to: str) -> None:
    from .accounts import valid_email
    require(actor, "notify.manage")
    if not valid_email(to):
        raise NotifyError("Geçerli bir test adresi girin.")
    if _remote() is not None:
        _remote_call("POST", "/v2/notify/test", {"to": to})
        return
    body = (f"Bu ileti GÖKVATAN e-posta bildirim ayarlarının denenmesi için {actor.full_name} ({actor.staff_id}) "
            f"tarafından {this_station()} istasyonundan {datetime.now():%d.%m.%Y %H:%M} tarihinde gönderilmiştir.\n\n"
            "Bu iletiyi aldıysanız ayarlar doğrudur. Yanıtlamayınız.")
    try:
        send_mail(load_smtp(), [to], "[GÖKVATAN BİLGİ] E-posta bildirim denemesi", body)
    except MailError as ex:
        raise NotifyError(str(ex)) from None
    from .accounts import mask_email
    AuditLog().write(actor.staff_id, "SMTP_TEST", {"to": mask_email(to), "host": this_station()})


def category_title(cat: str) -> str:
    return CATEGORIES.get(cat, (cat,))[0]


def roles_text(roles: list) -> str:
    return ", ".join(role_label(r) for r in roles) or "—"
