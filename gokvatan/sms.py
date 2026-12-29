"""Emniyet Yönetim Sistemi (EYS / SMS — ICAO Annex 19, Doc 9859).

Akış:
  1. Bildirim   — her personel yaşadığı veya gördüğü emniyet olayını / tehlikeyi
                  bildirir. İsterse anonim bildirir: o zaman kayda kimlik, rol ve
                  istasyon bilgisi yazılmaz; takip bildirim numarasıyla yapılır.
  2. Değerlendirme — Emniyet Yöneticisi olayı ICAO 5x5 risk matrisiyle
                  (olasılık 1–5 × şiddet A–E) puanlar; kabul edilemez risk ACİL
                  bildirimle ilgili rollere iletilir.
  3. Faaliyet   — düzeltici / önleyici faaliyetler sorumlu personele son tarihle
                  atanır; süresi geçenler bildirim üretir.
  4. Kapanış    — açık faaliyet kalmadığında ve ilk risk kabul edilebilir değilse
                  faaliyet sonrası (artık) risk yeniden değerlendirildiğinde kapatılır.
  5. Göstergeler — aylık bildirim sayısı, kategori ve risk dağılımı, kapanış süresi,
                  gecikmiş faaliyetler (emniyet performans göstergeleri, SPI).

Kayıtlar değiştirilemez: her adım hash zincirli "sms" kaydına yeni bir olay
olarak eklenir; olayın güncel durumu bu olaylardan türetilir. Merkezi sunucu
modunda tüm istasyonlar aynı kaydı paylaşır.
"""
from __future__ import annotations

import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor, AuthorizationError, require, role_label
from cockpit_ai.policy import this_station

from .config import dirs

# ------------------------------------------------------------------ olay türleri (kayıt)
EV_REPORT = "EYS_BILDIRIM"
EV_ASSESS = "EYS_DEGERLENDIRME"
EV_ACTION = "EYS_FAALIYET"
EV_ACTION_ST = "EYS_FAALIYET_DURUM"
EV_NOTE = "EYS_NOT"
EV_STATE = "EYS_DURUM"

ANON = "anonim"
MAX_TITLE = 120
MAX_TEXT = 4000
ASSESS_TARGET_DAYS = 10         # bildirimin değerlendirilme hedefi (SPI)

CATEGORIES = [
    "Pist ihlali (runway incursion)",
    "Pist dışına çıkma / pist aşımı",
    "Ayrım kaybı / hava sahası ihlali",
    "TCAS RA",
    "Kuş / yaban hayatı çarpması",
    "Yabancı madde (FOD)",
    "Apron / yer operasyonu, araç-uçak teması",
    "Yakıt (yakıt acil durumu, ikmal)",
    "Teknik arıza",
    "Hava durumu, türbülans, rüzgâr kesmesi",
    "Kabin / yolcu",
    "Tehlikeli madde",
    "Altyapı ve seyrüsefer cihazı (ILS, ışıklandırma)",
    "İnsan faktörleri / yorgunluk",
    "İletişim / telsiz",
    "Diğer",
]

# ICAO Doc 9859 güvenlik risk matrisi
PROBABILITY = {
    5: ("Sık", "Birçok kez gerçekleşmesi muhtemel (sıklıkla gerçekleşmiş)"),
    4: ("Ara sıra", "Bazen gerçekleşmesi muhtemel (seyrek gerçekleşmiş)"),
    3: ("Uzak", "Gerçekleşmesi pek muhtemel değil ama mümkün (nadiren gerçekleşmiş)"),
    2: ("Olası değil", "Gerçekleşmesi çok düşük ihtimal (gerçekleştiği bilinmiyor)"),
    1: ("Son derece olası değil", "Gerçekleşmesi neredeyse düşünülemez"),
}
SEVERITY = {
    "A": ("Felaket", "Uçak / ekipman kaybı, çok sayıda ölüm"),
    "B": ("Tehlikeli", "Emniyet marjlarında büyük azalma, ciddi yaralanma, büyük hasar"),
    "C": ("Büyük", "Emniyet marjlarında belirgin azalma, ciddi olay, yaralanma"),
    "D": ("Küçük", "Rahatsızlık, kısıtlı operasyon, acil prosedür, küçük olay"),
    "E": ("Önemsiz", "Etkisi çok az"),
}
INTOLERABLE = frozenset({"5A", "5B", "5C", "4A", "4B", "3A"})
ACCEPTABLE = frozenset({"3E", "2D", "2E", "1B", "1C", "1D", "1E"})
TOL = {
    "intolerable": ("Kabul edilemez", "Mevcut koşullarda operasyon durdurulur / risk derhal azaltılır."),
    "tolerable": ("Tolere edilebilir", "Risk azaltma gerekir; üst yönetim onayıyla sürdürülebilir."),
    "acceptable": ("Kabul edilebilir", "Ek önlem gerekmez; izlemeye devam edilir."),
}

ST_NEW, ST_ASSESSED, ST_ACTION, ST_READY, ST_CLOSED, ST_REJECTED = (
    "new", "assessed", "action", "ready", "closed", "rejected")
STATUS_TEXT = {ST_NEW: "Yeni", ST_ASSESSED: "Değerlendirildi", ST_ACTION: "Faaliyet açık",
               ST_READY: "Kapanışa hazır", ST_CLOSED: "Kapatıldı", ST_REJECTED: "Kapsam dışı"}
ACTION_TEXT = {"open": "Açık", "done": "Tamamlandı", "cancelled": "İptal"}

JUST_CULTURE = ("Adil kültür: emniyet bildirimleri yalnızca emniyeti iyileştirmek için kullanılır; bildirimde "
                "bulunan personel aleyhine disiplin işlemine dayanak yapılmaz (kasıt ve ağır ihmal hariç). "
                "ICAO Annex 19, Ek 3 — emniyet verisinin korunması.")


class SmsError(ValueError):
    pass


def tolerability(index: str) -> str:
    if index in INTOLERABLE:
        return "intolerable"
    if index in ACCEPTABLE:
        return "acceptable"
    return "tolerable"


def risk_index(probability: int, severity: str) -> str:
    if probability not in PROBABILITY or severity not in SEVERITY:
        raise SmsError("Olasılık 1–5, şiddet A–E olmalıdır.")
    return f"{probability}{severity}"


# ------------------------------------------------------------------ yardımcılar
def _log() -> AuditLog:
    return AuditLog(log="sms")


def _ts(iso) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(iso)[:19])
    except (TypeError, ValueError):
        return None


def parse_dt(text: str) -> datetime:
    text = (text or "").strip()
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise SmsError("Tarih GG.AA.YYYY SS:DD biçiminde olmalıdır (ör. 19.12.2026 14:30).")


def parse_date(text: str) -> date:
    text = (text or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise SmsError("Tarih GG.AA.YYYY biçiminde olmalıdır (ör. 31.12.2026).")


def fmt_dt(iso) -> str:
    d = _ts(iso)
    return d.strftime("%d.%m.%Y %H:%M") if d else "—"


def fmt_date(iso) -> str:
    d = _ts(iso)
    return d.strftime("%d.%m.%Y") if d else "—"


def _clean(text: str, limit: int, what: str, required: bool = False) -> str:
    text = (text or "").strip()
    if required and not text:
        raise SmsError(f"{what} boş bırakılamaz.")
    if len(text) > limit:
        raise SmsError(f"{what} en fazla {limit} karakter olabilir.")
    return text


def _write(actor: Optional[Actor], event: str, details: dict) -> dict:
    who = actor.staff_id if actor else ANON
    details = dict(details)
    if actor:
        details.setdefault("by_name", actor.full_name)
    return _log().write(who, event, details)


# ------------------------------------------------------------------ durum (kayıttan türetilir)
@dataclass
class Snapshot:
    reports: dict
    actions: dict


def _fold(rows: list[dict]) -> Snapshot:
    reports: dict[str, dict] = {}
    actions: dict[str, dict] = {}
    for r in rows:
        ev, d, ts = r.get("event", ""), dict(r.get("details") or {}), r.get("ts", "")
        if not ev.startswith("EYS_"):
            continue
        by = r.get("actor", "")
        if ev == EV_REPORT:
            rep = dict(d, ts=ts, ref=(r.get("hash") or "")[:12], pending=bool(r.get("pending")),
                       assessments=[], actions=[], notes=[], history=[], state="open", closed_ts="", close_note="")
            rep["history"].append((ts, "Bildirim alındı", "" if d.get("anonymous") else d.get("reporter_name", "")))
            reports[d["id"]] = rep
            continue
        rep = reports.get(d.get("report", ""))
        if rep is None:
            continue
        name = d.get("by_name", by)
        if ev == EV_ASSESS:
            a = dict(d, ts=ts)
            rep["assessments"].append(a)
            stage = "Artık risk" if d.get("stage") == "residual" else "Risk değerlendirmesi"
            rep["history"].append((ts, f"{stage}: {d.get('index')} — {TOL[d.get('tolerability', 'tolerable')][0]}", name))
        elif ev == EV_ACTION:
            a = dict(d, ts=ts, status="open", done_ts="", done_note="", done_by="")
            actions[d["id"]] = a
            rep["actions"].append(d["id"])
            rep["history"].append((ts, f"Faaliyet {d['id']} atandı: {d.get('owner_name', '')}, "
                                       f"son tarih {fmt_date(d.get('due'))}", name))
        elif ev == EV_ACTION_ST:
            a = actions.get(d.get("action", ""))
            if a is None or a["status"] != "open":
                continue
            a.update(status=d.get("status", "done"), done_ts=ts, done_note=d.get("note", ""), done_by=name)
            rep["history"].append((ts, f"Faaliyet {a['id']} {ACTION_TEXT.get(a['status'], a['status']).lower()}", name))
        elif ev == EV_NOTE:
            rep["notes"].append((ts, name, d.get("text", "")))
            rep["history"].append((ts, "İnceleme notu eklendi", name))
        elif ev == EV_STATE:
            st = d.get("state", "open")
            rep["state"] = st
            if st in ("closed", "rejected"):
                rep["closed_ts"], rep["close_note"] = ts, d.get("note", "")
            else:
                rep["closed_ts"], rep["close_note"] = "", ""
            text = {"closed": "Olay kapatıldı", "rejected": "Kapsam dışı bırakıldı", "open": "Yeniden açıldı"}.get(st, st)
            rep["history"].append((ts, f"{text}: {d.get('note', '')}".rstrip(": "), name))
    return Snapshot(reports, actions)


def snapshot() -> Snapshot:
    return _fold(_log().read())


def latest(rep: dict, stage: Optional[str] = None) -> Optional[dict]:
    rows = [a for a in rep["assessments"] if stage is None or a.get("stage", "initial") == stage]
    return rows[-1] if rows else None


def current_risk(rep: dict) -> Optional[dict]:
    """Faaliyet sonrası (artık) değerlendirme varsa o, yoksa ilk değerlendirme."""
    return latest(rep, "residual") or latest(rep, "initial")


def report_actions(snap: Snapshot, rep: dict) -> list[dict]:
    return [snap.actions[i] for i in rep["actions"] if i in snap.actions]


def close_blockers(snap: Snapshot, rep: dict) -> list[str]:
    out = []
    if rep["state"] != "open":
        out.append("Olay açık değil.")
        return out
    init = latest(rep, "initial")
    if init is None:
        out.append("Risk değerlendirmesi yapılmadı.")
    acts = report_actions(snap, rep)
    n_open = sum(1 for a in acts if a["status"] == "open")
    if n_open:
        out.append(f"{n_open} açık faaliyet var.")
    if init is not None and init["tolerability"] != "acceptable":
        res = latest(rep, "residual")
        if res is None:
            out.append("İlk risk kabul edilebilir değil: faaliyet sonrası (artık) risk değerlendirilmeli.")
        elif res["tolerability"] == "intolerable":
            out.append("Artık risk hâlâ kabul edilemez.")
        if not any(a["status"] == "done" for a in acts):
            out.append("İlk risk kabul edilebilir değil: en az bir faaliyet tamamlanmış olmalı.")
    return out


def status(snap: Snapshot, rep: dict) -> str:
    if rep["state"] == "closed":
        return ST_CLOSED
    if rep["state"] == "rejected":
        return ST_REJECTED
    if not rep["assessments"]:
        return ST_NEW
    if any(a["status"] == "open" for a in report_actions(snap, rep)):
        return ST_ACTION
    return ST_READY if not close_blockers(snap, rep) else ST_ASSESSED


def is_overdue(action: dict, today: Optional[date] = None) -> bool:
    today = today or date.today()
    try:
        return action["status"] == "open" and date.fromisoformat(action.get("due", "")) < today
    except ValueError:
        return False


# ------------------------------------------------------------------ görünürlük
def reports(viewer: Actor, snap: Optional[Snapshot] = None) -> list[dict]:
    """Yönetici tüm olayları, diğer personel yalnızca kendi (anonim olmayan) bildirimlerini görür. En yeni önce."""
    require(viewer, "sms.report")
    snap = snap or snapshot()
    rows = list(snap.reports.values())
    if not viewer.can("sms.manage"):
        rows = [r for r in rows if not r.get("anonymous") and r.get("reporter_id") == viewer.staff_id]
    return sorted(rows, key=lambda r: r.get("ts", ""), reverse=True)


def get(viewer: Actor, rid: str, snap: Optional[Snapshot] = None) -> dict:
    snap = snap or snapshot()
    rep = snap.reports.get(rid.strip().upper())
    if rep is None:
        raise SmsError(f"{rid} numaralı bildirim bulunamadı.")
    require(viewer, "sms.report")
    if not viewer.can("sms.manage") and (rep.get("anonymous") or rep.get("reporter_id") != viewer.staff_id):
        raise AuthorizationError("Bu bildirimin ayrıntısını yalnızca Emniyet Yöneticisi görebilir.")
    return rep


def lookup(viewer: Actor, rid: str) -> dict:
    """Bildirim numarasıyla durum sorgusu (anonim bildirimin takibi): içerik değil yalnızca durum döner."""
    require(viewer, "sms.report")
    snap = snapshot()
    rep = snap.reports.get((rid or "").strip().upper())
    if rep is None:
        raise SmsError("Bu numarayla kayıtlı bildirim yok.")
    acts = report_actions(snap, rep)
    return {"id": rep["id"], "received": rep["ts"], "category": rep.get("category", ""),
            "status": STATUS_TEXT[status(snap, rep)], "actions": len(acts),
            "actions_done": sum(1 for a in acts if a["status"] == "done"), "closed": rep.get("closed_ts", "")}


def my_actions(viewer: Actor, snap: Optional[Snapshot] = None) -> list[dict]:
    require(viewer, "sms.report")
    snap = snap or snapshot()
    rows = [a for a in snap.actions.values() if a.get("owner_id") == viewer.staff_id]
    return sorted(rows, key=lambda a: (a["status"] != "open", a.get("due", "")))


def all_actions(viewer: Actor, snap: Optional[Snapshot] = None) -> list[dict]:
    require(viewer, "sms.manage")
    snap = snap or snapshot()
    return sorted(snap.actions.values(), key=lambda a: (a["status"] != "open", a.get("due", "")))


# ------------------------------------------------------------------ işlemler
def _new_id(now: datetime, taken) -> str:
    while True:
        rid = f"EYS-{now:%y%m}-{secrets.token_hex(2).upper()}"
        if rid not in taken:
            return rid


def submit(actor: Actor, occurred: datetime, location: str, category: str, title: str, description: str,
           immediate: str = "", flight: str = "", anonymous: bool = False, now: Optional[datetime] = None) -> dict:
    require(actor, "sms.report")
    now = now or datetime.now()
    if category not in CATEGORIES:
        raise SmsError("Olay kategorisi seçilmelidir.")
    if occurred > now + timedelta(minutes=10):
        raise SmsError("Olay zamanı ileri bir tarih olamaz.")
    if occurred < now - timedelta(days=5 * 365):
        raise SmsError("Olay zamanı 5 yıldan eski olamaz.")
    details = {
        "id": _new_id(now, snapshot().reports),
        "occurred": occurred.isoformat(timespec="minutes"),
        "location": _clean(location, 120, "Olay yeri", True),
        "category": category,
        "flight": _clean(flight, 20, "Uçuş").upper(),
        "title": _clean(title, MAX_TITLE, "Kısa başlık", True),
        "description": _clean(description, MAX_TEXT, "Olay açıklaması", True),
        "immediate": _clean(immediate, 2000, "Alınan ilk önlem"),
        "anonymous": bool(anonymous),
    }
    if not anonymous:
        details.update(reporter_id=actor.staff_id, reporter_name=actor.full_name, reporter_role=actor.role,
                       host=this_station())
        rec = _write(actor, EV_REPORT, details)
    else:
        rec = _write(None, EV_REPORT, details)       # kimlik, rol ve istasyon yazılmaz
    from cockpit_ai import notify
    who = "Anonim bildirim" if anonymous else f"{actor.full_name} ({actor.role_label})"
    notify.post("sms", details["id"], f"Emniyet olay bildirimi {details['id']}: {details['title']}",
                f"Bildirim no : {details['id']}\nKategori    : {category}\nOlay zamanı : "
                f"{fmt_dt(details['occurred'])}\nYer         : {details['location']}\nUçuş        : "
                f"{details['flight'] or '—'}\nBildiren    : {who}\n\n{details['description']}",
                details["id"], ANON if anonymous else actor.staff_id)
    return dict(details, ts=rec.get("ts", ""), pending=bool(rec.get("pending")))


def _open_report(actor: Actor, rid: str, perm: str = "sms.manage") -> tuple[Snapshot, dict]:
    require(actor, perm)
    snap = snapshot()
    rep = snap.reports.get(rid)
    if rep is None:
        raise SmsError(f"{rid} numaralı bildirim bulunamadı.")
    return snap, rep


def assess(actor: Actor, rid: str, probability: int, severity: str, stage: str = "initial",
           hazard: str = "", factors: str = "") -> dict:
    snap, rep = _open_report(actor, rid)
    if rep["state"] != "open":
        raise SmsError("Kapatılmış olay değerlendirilemez; önce yeniden açın.")
    if stage not in ("initial", "residual"):
        raise SmsError("Geçersiz değerlendirme aşaması.")
    if stage == "residual" and latest(rep, "initial") is None:
        raise SmsError("Artık risk için önce ilk risk değerlendirmesi yapılmalıdır.")
    idx = risk_index(int(probability), severity)
    tol = tolerability(idx)
    d = {"report": rid, "stage": stage, "probability": int(probability), "severity": severity, "index": idx,
         "tolerability": tol, "hazard": _clean(hazard, 1000, "Tehlike tanımı", stage == "initial"),
         "factors": _clean(factors, 2000, "Katkıda bulunan etkenler")}
    rec = _write(actor, EV_ASSESS, d)
    AuditLog().write(actor.staff_id, "SMS_RISK", {"report": rid, "index": idx, "stage": stage})
    if tol == "intolerable":
        from cockpit_ai import notify
        notify.post("sms_risk", f"{rid}:{stage}:{idx}", f"KABUL EDİLEMEZ RİSK {rid} ({idx}): {rep.get('title', '')}",
                    f"Bildirim no : {rid}\nKategori    : {rep.get('category')}\nRisk        : {idx} — "
                    f"{PROBABILITY[int(probability)][0]} / {SEVERITY[severity][0]}\nTehlike     : {d['hazard'] or '—'}\n"
                    f"Değerlendiren: {actor.full_name}\n\n{TOL[tol][1]}", rid, actor.staff_id)
    return dict(d, ts=rec.get("ts", ""))


def add_action(actor: Actor, rid: str, text: str, owner_id: str, due: date, kind: str = "Düzeltici",
               accounts: Optional[AccountStore] = None, today: Optional[date] = None) -> dict:
    snap, rep = _open_report(actor, rid)
    if rep["state"] != "open":
        raise SmsError("Kapatılmış olaya faaliyet atanamaz.")
    if latest(rep, "initial") is None:
        raise SmsError("Faaliyet atamadan önce risk değerlendirmesi yapılmalıdır.")
    if due < (today or date.today()):
        raise SmsError("Son tarih bugünden önce olamaz.")
    if kind not in ("Düzeltici", "Önleyici"):
        raise SmsError("Faaliyet türü Düzeltici veya Önleyici olmalıdır.")
    owner_id = (owner_id or "").strip()
    accounts = accounts or AccountStore()
    acc = next((a for a in accounts.list() if a.staff_id == owner_id), None)
    if acc is None or not acc.active:
        raise SmsError("Sorumlu personel bulunamadı veya hesabı pasif.")
    if not acc.actor().can("sms.report"):
        raise SmsError("Sorumlu personelin emniyet modülüne erişimi yok.")
    n = len(rep["actions"]) + 1
    aid = f"{rid}-F{n}"
    while aid in snap.actions:
        n += 1
        aid = f"{rid}-F{n}"
    d = {"report": rid, "id": aid, "kind": kind, "text": _clean(text, 1000, "Faaliyet tanımı", True),
         "owner_id": acc.staff_id, "owner_name": acc.full_name, "owner_role": acc.role, "due": due.isoformat()}
    rec = _write(actor, EV_ACTION, d)
    return dict(d, ts=rec.get("ts", ""), status="open")


def set_action(actor: Actor, action_id: str, new_status: str, note: str = "") -> None:
    require(actor, "sms.report")
    snap = snapshot()
    a = snap.actions.get(action_id)
    if a is None:
        raise SmsError("Faaliyet bulunamadı.")
    if a["status"] != "open":
        raise SmsError("Faaliyet zaten kapatılmış.")
    rep = snap.reports.get(a["report"])
    if rep is None or rep["state"] != "open":
        raise SmsError("Faaliyetin bağlı olduğu olay açık değil.")
    manager = actor.can("sms.manage")
    if new_status == "done":
        if not manager and a.get("owner_id") != actor.staff_id:
            raise AuthorizationError("Faaliyeti yalnızca sorumlusu veya Emniyet Yöneticisi tamamlayabilir.")
        note = _clean(note, 1000, "Tamamlama açıklaması", True)
    elif new_status == "cancelled":
        if not manager:
            raise AuthorizationError("Faaliyeti yalnızca Emniyet Yöneticisi iptal edebilir.")
        note = _clean(note, 1000, "İptal gerekçesi", True)
    else:
        raise SmsError("Geçersiz faaliyet durumu.")
    _write(actor, EV_ACTION_ST, {"report": a["report"], "action": action_id, "status": new_status, "note": note})


def add_note(actor: Actor, rid: str, text: str) -> None:
    _open_report(actor, rid)
    _write(actor, EV_NOTE, {"report": rid, "text": _clean(text, MAX_TEXT, "İnceleme notu", True)})


def close(actor: Actor, rid: str, note: str) -> None:
    snap, rep = _open_report(actor, rid)
    blockers = close_blockers(snap, rep)
    if blockers:
        raise SmsError("Olay kapatılamaz: " + " ".join(blockers))
    _write(actor, EV_STATE, {"report": rid, "state": "closed", "note": _clean(note, 2000, "Kapanış özeti", True)})
    AuditLog().write(actor.staff_id, "SMS_CLOSED", {"report": rid})


def reject(actor: Actor, rid: str, note: str) -> None:
    snap, rep = _open_report(actor, rid)
    if rep["state"] != "open":
        raise SmsError("Olay açık değil.")
    if any(a["status"] == "open" for a in report_actions(snap, rep)):
        raise SmsError("Açık faaliyeti olan olay kapsam dışı bırakılamaz.")
    _write(actor, EV_STATE, {"report": rid, "state": "rejected", "note": _clean(note, 2000, "Gerekçe", True)})


def reopen(actor: Actor, rid: str, note: str) -> None:
    _snap, rep = _open_report(actor, rid)
    if rep["state"] == "open":
        raise SmsError("Olay zaten açık.")
    _write(actor, EV_STATE, {"report": rid, "state": "open", "note": _clean(note, 2000, "Gerekçe", True)})


def check_overdue(today: Optional[date] = None, send: bool = True) -> list[str]:
    """Süresi geçen açık faaliyetler için günde bir kez bildirim üretir; bildirilenlerin listesini döndürür."""
    from cockpit_ai import notify
    today = today or date.today()
    snap = snapshot()
    sent_keys = {(r.get("details") or {}).get("key") for r in notify._log().read() if r.get("event") == notify.EVENT}
    out = []
    for a in snap.actions.values():
        rep = snap.reports.get(a["report"])
        if rep is None or rep["state"] != "open" or not is_overdue(a, today):
            continue
        key = f"{a['id']}:{today.isoformat()}"
        if f"sms_overdue:{key}" in sent_keys:
            continue
        days = (today - date.fromisoformat(a["due"])).days
        body = (f"Faaliyet   : {a['id']} ({a.get('kind', '')})\nOlay       : {rep['id']} — {rep.get('title', '')}\n"
                f"Sorumlu    : {a.get('owner_name')} ({role_label(a.get('owner_role', ''))})\nSon tarih  : "
                f"{fmt_date(a.get('due'))} ({days} gün gecikme)\n\n{a.get('text', '')}")
        if send:
            notify.post("sms_overdue", key, f"Süresi geçen faaliyet {a['id']} ({days} gün)", body, a["id"])
        out.append(a["id"])
    return out


# ------------------------------------------------------------------ göstergeler (SPI)
def _months(now: datetime, n: int) -> list[str]:
    y, m = now.year, now.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


MONTHS_TR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]


def month_label(key: str) -> str:
    y, m = key.split("-")
    return f"{MONTHS_TR[int(m) - 1]} {y[2:]}"


def indicators(viewer: Actor, months: int = 12, now: Optional[datetime] = None,
               snap: Optional[Snapshot] = None) -> dict:
    require(viewer, "sms.manage")
    now = now or datetime.now()
    snap = snap or snapshot()
    keys = _months(now, months)
    start = keys[0]
    reps = [r for r in snap.reports.values() if (r.get("ts") or "")[:7] >= start]
    monthly = Counter((r.get("ts") or "")[:7] for r in reps)
    by_cat = Counter(r.get("category", "Diğer") for r in reps)
    st = Counter(status(snap, r) for r in reps)
    tol = Counter()
    matrix_all: Counter = Counter()
    for r in reps:
        init = latest(r, "initial")
        if init:
            tol[init["tolerability"]] += 1
            matrix_all[init["index"]] += 1
    matrix_open: Counter = Counter()
    for r in snap.reports.values():
        if r["state"] == "open":
            cur = current_risk(r)
            if cur:
                matrix_open[cur["index"]] += 1
    close_days = [(_ts(r["closed_ts"]) - _ts(r["ts"])).total_seconds() / 86400 for r in reps
                  if r["state"] == "closed" and _ts(r["closed_ts"]) and _ts(r["ts"])]
    assessed = [r for r in reps if latest(r, "initial")]
    on_time = sum(1 for r in assessed if _ts(latest(r, "initial")["ts"]) and _ts(r["ts"]) and
                  (_ts(latest(r, "initial")["ts"]) - _ts(r["ts"])).days <= ASSESS_TARGET_DAYS)
    acts = list(snap.actions.values())
    open_acts = [a for a in acts if a["status"] == "open"]
    overdue = [a for a in open_acts if is_overdue(a, now.date())]
    done = [a for a in acts if a["status"] == "done"]
    late_done = sum(1 for a in done if _ts(a.get("done_ts")) and a.get("due") and
                    _ts(a["done_ts"]).date() > date.fromisoformat(a["due"]))
    return {
        "months": [(k, month_label(k), monthly.get(k, 0)) for k in keys],
        "total": len(reps), "anonymous": sum(1 for r in reps if r.get("anonymous")),
        "by_category": by_cat.most_common(), "status": st, "tolerability": tol,
        "matrix_all": matrix_all, "matrix_open": matrix_open,
        "open": sum(1 for r in snap.reports.values() if r["state"] == "open"),
        "unassessed": sum(1 for r in snap.reports.values() if r["state"] == "open" and not r["assessments"]),
        "mean_close_days": (sum(close_days) / len(close_days)) if close_days else None,
        "assessed_on_time": (on_time, len(assessed)),
        "actions_open": len(open_acts), "actions_overdue": len(overdue), "actions_done": len(done),
        "actions_late_done": late_done,
        "period": (keys[0], keys[-1]),
    }


# ------------------------------------------------------------------ PDF
_TOL_HEX = {"intolerable": "#c9302c", "tolerable": "#e0a83a", "acceptable": "#4f9a5b"}


def _pdf(title: str, doc_no: str, story_fn, out_dir: Optional[Path], company: Optional[dict],
         footer: str = "Emniyet Yönetim Sistemi · Hash zincirli EYS kaydından üretilmiştir. GİZLİDİR.") -> Path:
    from reportlab.lib import colors as RC
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    from . import __version__
    from .marka import pdf_isim
    from .reporting import FlightReport

    fn, fnb = FlightReport._font()
    T = FlightReport._txt
    out_dir = out_dir or dirs().reports
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{doc_no}.pdf"
    co = ((company or {}).get("name") or "").strip()
    grey = RC.HexColor("#444444")
    S = {
        "t": ParagraphStyle("t", fontName=fnb, fontSize=15, leading=18),
        "h": ParagraphStyle("h", fontName=fnb, fontSize=10.5, leading=13, spaceBefore=10, spaceAfter=4),
        "n": ParagraphStyle("n", fontName=fn, fontSize=8.5, leading=11.5),
        "m": ParagraphStyle("m", fontName=fn, fontSize=8.5, leading=11, textColor=grey),
    }

    def P(text, style="n"):
        return Paragraph(T(text).replace("\n", "<br/>"), S[style])

    def kv(rows, widths=(4.6 * cm, 12.4 * cm)):
        t = Table([[P(a), P(b)] for a, b in rows], colWidths=list(widths))
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (0, -1), fnb), ("TEXTCOLOR", (0, 0), (0, -1), grey),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, RC.HexColor("#bbbbbb")),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    def grid(head, rows, widths):
        t = Table([[P(h) for h in head]] + [[P(c) for c in r] for r in rows], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("LINEABOVE", (0, 0), (-1, 0), 0.8, RC.black), ("LINEBELOW", (0, 0), (-1, 0), 0.5, RC.black),
            ("LINEBELOW", (0, -1), (-1, -1), 0.8, RC.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [RC.white, RC.HexColor("#f3f3f3")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return t

    def matrix(counts: Counter, mark: str = ""):
        head = [P("Olasılık \\ Şiddet")] + [P(f"{k} {v[0]}") for k, v in SEVERITY.items()]
        rows, style = [head], []
        for i, (p, (pl, _)) in enumerate(PROBABILITY.items(), 1):
            row = [P(f"{p} {pl}")]
            for j, s in enumerate(SEVERITY, 1):
                idx = f"{p}{s}"
                n = counts.get(idx, 0)
                row.append(P(f"{idx}{'  ●' if idx == mark else ''}{f'  ({n})' if n else ''}"))
                style.append(("BACKGROUND", (j, i), (j, i), RC.HexColor(_TOL_HEX[tolerability(idx)])))
            rows.append(row)
        t = Table(rows, colWidths=[3.4 * cm] + [2.72 * cm] * 5)
        t.setStyle(TableStyle(style + [("GRID", (0, 0), (-1, -1), 0.5, RC.white),
                                       ("BACKGROUND", (0, 0), (-1, 0), RC.HexColor("#e6e6e6")),
                                       ("BACKGROUND", (0, 0), (0, -1), RC.HexColor("#e6e6e6")),
                                       ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        return t

    def on_page(canvas, doc_):
        canvas.saveState()
        w, h = A4
        canvas.setFont(fnb, 8)
        logo_w = pdf_isim(canvas, 1.8 * cm, h - 1.23 * cm, 0.42 * cm)
        canvas.drawString(1.8 * cm + (logo_w + 0.3 * cm if logo_w else 0), h - 1.2 * cm,
                          T(co or ("Uçuş Operasyon" if logo_w else "GÖKVATAN Uçuş Operasyon")))
        canvas.setFont(fn, 8)
        canvas.drawRightString(w - 1.8 * cm, h - 1.2 * cm, T(f"Belge No: {doc_no}"))
        canvas.setLineWidth(0.6)
        canvas.line(1.8 * cm, h - 1.35 * cm, w - 1.8 * cm, h - 1.35 * cm)
        canvas.line(1.8 * cm, 1.45 * cm, w - 1.8 * cm, 1.45 * cm)
        canvas.setFillColor(RC.HexColor("#888888"))
        canvas.drawString(1.8 * cm, 1.05 * cm, T(f"GÖKVATAN {__version__} · {footer}"))
        canvas.drawRightString(w - 1.8 * cm, 1.05 * cm, T(f"Sayfa {doc_.page}"))
        canvas.restoreState()

    story = story_fn(P, kv, grid, matrix, cm)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=2.0 * cm,
                            bottomMargin=2.0 * cm, title=title, author=co or "GÖKVATAN")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return out


def make_report_pdf(viewer: Actor, rid: str, out_dir: Optional[Path] = None, company: Optional[dict] = None) -> Path:
    """Tek olayın inceleme raporu (bildirim, risk, faaliyetler, tarihçe)."""
    require(viewer, "sms.manage")
    snap = snapshot()
    rep = get(viewer, rid, snap)
    acts = report_actions(snap, rep)
    from reportlab.platypus import KeepTogether, Spacer

    def story(P, kv, grid, matrix, cm):
        st = [P("EMNİYET OLAY İNCELEME RAPORU", "t"), Spacer(1, 4),
              P(f"{rep['id']} · {rep.get('category', '')} · Durum: {STATUS_TEXT[status(snap, rep)]}", "m"),
              P("1. BİLDİRİM", "h"),
              kv([("Bildirim no", rep["id"]), ("Alındı", fmt_dt(rep["ts"])), ("Olay zamanı", fmt_dt(rep.get("occurred"))),
                  ("Yer", rep.get("location", "")), ("Uçuş", rep.get("flight") or "—"),
                  ("Kategori", rep.get("category", "")),
                  ("Bildiren", "Anonim (kimlik bilgisi tutulmaz)" if rep.get("anonymous") else
                   f"{rep.get('reporter_name', '')} ({role_label(rep.get('reporter_role', ''))})"),
                  ("Kısa başlık", rep.get("title", "")), ("Açıklama", rep.get("description", "")),
                  ("Alınan ilk önlem", rep.get("immediate") or "—")]),
              P("2. RİSK DEĞERLENDİRMESİ", "h")]
        init, res = latest(rep, "initial"), latest(rep, "residual")
        if init is None:
            st.append(P("Henüz değerlendirilmedi.", "m"))
        for a, label in ((init, "İlk risk"), (res, "Artık risk (faaliyet sonrası)")):
            if a is None:
                continue
            st.append(kv([(label, f"{a['index']} — {PROBABILITY[a['probability']][0]} / {SEVERITY[a['severity']][0]} — "
                                  f"{TOL[a['tolerability']][0]}"),
                          ("Tehlike", a.get("hazard") or "—"), ("Katkıda bulunan etkenler", a.get("factors") or "—"),
                          ("Değerlendiren", f"{a.get('by_name', '')} · {fmt_dt(a.get('ts'))}")]))
            st.append(Spacer(1, 4))
        cur = current_risk(rep)
        if cur:
            st += [Spacer(1, 4), KeepTogether([matrix(Counter(), cur["index"])]), Spacer(1, 2),
                   P("● güncel risk konumu. Kırmızı: kabul edilemez · Sarı: tolere edilebilir · Yeşil: kabul edilebilir "
                     "(ICAO Doc 9859).", "m")]
        st.append(P(f"3. DÜZELTİCİ / ÖNLEYİCİ FAALİYETLER ({len(acts)})", "h"))
        if acts:
            st.append(grid(["No", "Tür", "Faaliyet", "Sorumlu", "Son tarih", "Durum"],
                           [[a["id"].split("-")[-1], a.get("kind", ""), a.get("text", "") +
                             (f"\nSonuç: {a['done_note']}" if a.get("done_note") else ""),
                             a.get("owner_name", ""), fmt_date(a.get("due")),
                             ACTION_TEXT.get(a["status"], a["status"]) + (" (gecikmiş)" if is_overdue(a) else "")]
                            for a in acts],
                           [1.0 * cm, 1.8 * cm, 6.9 * cm, 3.0 * cm, 2.3 * cm, 2.0 * cm]))
        else:
            st.append(P("Faaliyet atanmadı.", "m"))
        st.append(P("4. İNCELEME NOTLARI", "h"))
        st += [P(f"{fmt_dt(t)} · {who}\n{text}") for t, who, text in rep["notes"]] or [P("Not yok.", "m")]
        st.append(P("5. TARİHÇE", "h"))
        st.append(grid(["Zaman", "İşlem", "Personel"], [[fmt_dt(t), what, who] for t, what, who in rep["history"]],
                       [3.4 * cm, 9.6 * cm, 4.0 * cm]))
        if rep["state"] in ("closed", "rejected"):
            st += [P("6. KAPANIŞ", "h"), kv([("Durum", STATUS_TEXT[status(snap, rep)]),
                                              ("Tarih", fmt_dt(rep["closed_ts"])), ("Özet", rep["close_note"])])]
        st += [Spacer(1, 10), P(JUST_CULTURE, "m")]
        return st

    return _pdf("Emniyet Olay İnceleme Raporu", f"GV-EYS-{rep['id']}", story, out_dir, company)


def make_period_pdf(viewer: Actor, months: int = 12, out_dir: Optional[Path] = None,
                    company: Optional[dict] = None, now: Optional[datetime] = None) -> Path:
    """Dönemsel emniyet performans raporu (SPI)."""
    now = now or datetime.now()
    snap = snapshot()
    ind = indicators(viewer, months, now, snap)
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors as RC
    from reportlab.platypus import KeepTogether, Spacer

    from .reporting import FlightReport
    fn = FlightReport._font()[0]

    def bars(cm):
        w, h = 17 * cm, 4.2 * cm
        d = Drawing(w, h)
        data = ind["months"]
        top = max([n for _k, _l, n in data] + [1])
        bw = (w - 30) / len(data)
        d.add(Line(24, 16, w, 16, strokeColor=RC.HexColor("#999999"), strokeWidth=0.5))
        for i, (_k, label, n) in enumerate(data):
            x = 26 + i * bw
            bh = (h - 34) * n / top
            d.add(Rect(x + 3, 16, bw - 6, bh, fillColor=RC.HexColor("#2f5f8f"), strokeColor=None))
            d.add(String(x + bw / 2, 5, FlightReport._txt(label), fontName=fn, fontSize=6.5, textAnchor="middle"))
            if n:
                d.add(String(x + bw / 2, 19 + bh, str(n), fontName=fn, fontSize=7, textAnchor="middle"))
        return d

    def story(P, kv, grid, matrix, cm):
        a, b = ind["period"]
        on, tot = ind["assessed_on_time"]
        mc = ind["mean_close_days"]
        st = [P("EMNİYET PERFORMANS RAPORU", "t"), Spacer(1, 4),
              P(f"Dönem: {month_label(a)} – {month_label(b)} · Hazırlayan: {viewer.full_name} ({viewer.role_label}) · "
                f"{now:%d.%m.%Y %H:%M}", "m"),
              P("1. EMNİYET PERFORMANS GÖSTERGELERİ", "h"),
              kv([("Toplam bildirim", f"{ind['total']} (anonim {ind['anonymous']})"),
                  ("Açık olay", f"{ind['open']} (değerlendirilmeyi bekleyen {ind['unassessed']})"),
                  ("Değerlendirme süresi", f"{on} / {tot} olay {ASSESS_TARGET_DAYS} gün hedefi içinde"
                                           + (f" (%{100 * on / tot:.0f})" if tot else "")),
                  ("Ortalama kapanış süresi", f"{mc:.1f} gün" if mc is not None else "—"),
                  ("Düzeltici faaliyet", f"{ind['actions_open']} açık · {ind['actions_overdue']} gecikmiş · "
                                         f"{ind['actions_done']} tamamlandı ({ind['actions_late_done']} geç)"),
                  ("İlk risk dağılımı", " · ".join(f"{TOL[k][0]} {ind['tolerability'].get(k, 0)}" for k in TOL))]),
              P("2. AYLIK BİLDİRİM SAYISI", "h"), bars(cm),
              P("3. KATEGORİ DAĞILIMI", "h")]
        st.append(grid(["Kategori", "Bildirim", "Pay"],
                       [[c, str(n), f"%{100 * n / ind['total']:.0f}"] for c, n in ind["by_category"]] or [["—", "0", ""]],
                       [12.0 * cm, 2.5 * cm, 2.5 * cm]))
        st += [KeepTogether([P("4. RİSK MATRİSİ — DÖNEMDEKİ OLAYLARIN İLK RİSKİ", "h"), matrix(ind["matrix_all"])]),
               KeepTogether([P("5. RİSK MATRİSİ — AÇIK OLAYLARIN GÜNCEL RİSKİ", "h"), matrix(ind["matrix_open"])]),
               P("6. AÇIK OLAYLAR", "h")]
        rows = [r for r in snap.reports.values() if r["state"] == "open"]
        rows.sort(key=lambda r: ({"intolerable": 0, "tolerable": 1, "acceptable": 2}.get(
            (current_risk(r) or {}).get("tolerability"), -1), r["ts"]))
        st.append(grid(["No", "Alındı", "Kategori / başlık", "Risk", "Durum"],
                       [[r["id"], fmt_date(r["ts"]), f"{r.get('category')}\n{r.get('title')}",
                         (current_risk(r) or {}).get("index", "—"), STATUS_TEXT[status(snap, r)]] for r in rows]
                       or [["—", "", "Açık olay yok", "", ""]],
                       [2.8 * cm, 2.3 * cm, 7.9 * cm, 1.4 * cm, 2.6 * cm]))
        od = [x for x in snap.actions.values() if is_overdue(x, now.date())]
        if od:
            st += [P("7. GECİKMİŞ FAALİYETLER", "h"),
                   grid(["Faaliyet", "Sorumlu", "Son tarih", "Gecikme"],
                        [[f"{x['id']}\n{x.get('text', '')}", x.get("owner_name", ""), fmt_date(x.get("due")),
                          f"{(now.date() - date.fromisoformat(x['due'])).days} gün"] for x in od],
                        [9.0 * cm, 3.6 * cm, 2.2 * cm, 2.2 * cm])]
        st += [Spacer(1, 10), P(JUST_CULTURE, "m")]
        return st

    return _pdf("Emniyet Performans Raporu", f"GV-EYS-SPI-{now:%Y%m%d-%H%M}", story, out_dir, company)
