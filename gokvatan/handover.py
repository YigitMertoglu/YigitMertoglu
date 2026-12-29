"""Vardiya devir teslimi.

Vardiyayı bırakan personel, rolünün izin verdiği kaynaklardan otomatik
derlenen durum özetini (aktif uyarılar, etkin sahalar, acil durumlar, rötarlı
uçuşlar, öncelikli görüşmeler, güvenlik bulguları) kendi notları ve devam eden
işlerle birlikte devralan personele teslim eder.

  * Devralan aynı rolde olmalı ve kendi PIN'i ile onay vermelidir.
  * Devir kaydı hash zincirli "handover" kaydına yazılır (merkezi sunucu
    modunda tüm istasyonlar ortak görür) ve A4 PDF tutanak üretilir.
  * Personel yalnızca kendi rolünün devirlerini görür; Sistem Yöneticisi
    (records.handover) tüm rollerinkini görür.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from cockpit_ai import threats
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CommsLog
from cockpit_ai.permissions import Actor, require, role_label
from cockpit_ai.policy import SecurityPolicy, this_station

from .config import STATUS_TEXT, ZONE_TITLES, ZONES, dirs
from .models import OperationLog, describe_record, is_emergency

EVENT = "VARDIYA_DEVRI"
DEFAULT_WINDOW_H = 8
MAX_WINDOW_H = 24
MAX_NOTES = 4000
MAX_TASKS = 30

# Bölüm anahtarı → (başlık, kimler görür)
SECTIONS = {
    "alerts":      ("Aktif uyarılar", ("radar.view",)),
    "zones":       ("Etkin hava sahası kısıtlamaları", ("radar.view", "safety.view")),
    "notam":       ("NOTAM değişiklikleri", ("notam.view",)),
    "emergencies": ("Vardiya içindeki acil durumlar", ("records.emergency", "radar.view")),
    "flights":     ("Rötarlı / olağan dışı uçuşlar", ("radar.view", "ground.ops")),
    "comms":       ("Öncelikli ve acil görüşmeler", ("comms.log",)),
    "security":    ("Güvenlik bulguları", ("security.view",)),
}


class HandoverError(ValueError):
    pass


def _log() -> AuditLog:
    return AuditLog(log="handover")


def _ts(r: dict) -> datetime:
    try:
        return datetime.fromisoformat(str(r.get("ts") or r.get("timestamp") or "")[:19])
    except ValueError:
        return datetime.min


# ------------------------------------------------------------------ kayıtlar
def all_records() -> list[dict]:
    """Devir kayıtları (en yenisi sonda); her kayıt düz sözlüktür."""
    out = []
    for r in _log().read():
        if r.get("event") != EVENT:
            continue
        d = dict(r.get("details") or {})
        d.update(ts=r.get("ts", ""), ref=(r.get("hash") or "")[:12], pending=bool(r.get("pending")),
                 station=r.get("station", d.get("host", "")))
        out.append(d)
    return out


def records(viewer: Actor) -> list[dict]:
    require(viewer, "shift.handover")
    rows = all_records()
    if viewer.can("records.handover"):
        return rows
    return [r for r in rows if r.get("role") == viewer.role]


def last_record(role: Optional[str] = None) -> Optional[dict]:
    rows = [r for r in all_records() if role is None or r.get("role") == role]
    return rows[-1] if rows else None


def period_start(role: str, now: Optional[datetime] = None) -> datetime:
    """Bu rolün son devrinden bu yana; hiç devir yoksa son 8 saat (en çok 24 saat geriye)."""
    now = now or datetime.now()
    last = last_record(role)
    start = _ts(last) if last else now - timedelta(hours=DEFAULT_WINDOW_H)
    return max(start, now - timedelta(hours=MAX_WINDOW_H))


# ------------------------------------------------------------------ özet
def _row(ts, ref, text, level="") -> dict:
    return {"ts": ts, "ref": ref, "text": text, "level": level}


def snapshot(actor: Actor, ops=None, now: Optional[datetime] = None) -> dict:
    """Rolün görebildiği kaynaklardan vardiya durum özeti."""
    require(actor, "shift.handover")
    now = now or datetime.now()
    since = period_start(actor.role, now)
    sec: dict[str, list] = {}

    def allowed(key: str) -> bool:
        return any(actor.can(p) for p in SECTIONS[key][1])

    if allowed("alerts") and ops is not None:
        sec["alerts"] = [_row(datetime.fromtimestamp(a.since).strftime("%H:%M"), a.ident, f"{a.title}: {a.text}", a.level)
                         for a in ops.sorted_alerts()]
    if allowed("zones"):
        sec["zones"] = [_row("", z.name, f"{ZONE_TITLES.get(z.name, z.kind)} — "
                                         f"{'SFC' if not z.floor_ft else f'{z.floor_ft} ft'} / "
                                         f"{'UNL' if z.ceiling_ft >= 99_999 else f'{z.ceiling_ft} ft'}, "
                                         f"yarıçap {z.radius_nm:.0f} NM", "INFO")
                        for z in ZONES if z.is_active(now)]
    if allowed("notam"):
        from . import notam
        try:
            sec["notam"] = [_row(t, ref, text, lv) for t, ref, text, lv in notam.handover_lines(since)]
        except Exception:
            sec["notam"] = []
    if allowed("emergencies"):
        rows = [r for r in OperationLog().tail(0) if is_emergency(r) and _ts(r) >= since]
        sec["emergencies"] = []
        for r in rows:
            t, ident, act, det = describe_record(r)
            sec["emergencies"].append(_row(_ts(r).strftime("%d.%m %H:%M"), ident, f"{act}: {det}", "WARNING"))
    if allowed("flights") and ops is not None:
        sec["flights"] = [_row("", f.ident, f"{f.callsign}  {f.origin}–{f.dest}  {STATUS_TEXT.get(f.status, f.status)}"
                                           + (f"  ({f.incident})" if f.incident else ""),
                               "CAUTION" if f.status == "DELAYED" else "WARNING")
                          for f in ops.data.flights if f.status in ("DELAYED", "EMERGENCY_LANDED", "CANCELLED")
                          or f.incident]
    if allowed("comms"):
        try:
            rows = CommsLog().entries(actor)
        except Exception:
            rows = []
        sec["comms"] = []
        for r in rows:
            d = r.get("details") or {}
            if d.get("priority") in ("Öncelikli", "Acil") and _ts(r) >= since:
                who = "" if d.get("name") == actor.full_name else f" ({d.get('name', '')})"
                sec["comms"].append(_row(_ts(r).strftime("%d.%m %H:%M"), d.get("flight") or d.get("channel", ""),
                                         f"{d.get('priority')}: {d.get('party', '')} — {d.get('subject', '')}{who}",
                                         "WARNING" if d.get("priority") == "Acil" else "CAUTION"))
    if allowed("security"):
        audit = AuditLog()
        rows = audit.read()
        ok, bad, _total = audit.verify()
        found = threats.analyze(rows, SecurityPolicy.load(), chain_ok=ok, first_bad=bad)
        sec["security"] = [_row(str(f.ts).replace("T", " ")[5:16], f.subject, f"{f.category}: {f.detail}",
                                {"KRİTİK": "WARNING", "YÜKSEK": "WARNING", "ORTA": "CAUTION"}.get(f.severity, "INFO"))
                           for f in found if f.severity in ("KRİTİK", "YÜKSEK", "ORTA")
                           and _ts({"ts": f.ts}) >= since]
    return {"since": since.isoformat(timespec="seconds"), "until": now.isoformat(timespec="seconds"),
            "role": actor.role, "sections": sec}


# ------------------------------------------------------------------ teslim
def sign(outgoing: Actor, incoming_id: str, incoming_pin: str, snap: dict, notes: str = "",
         tasks: Optional[list] = None, accounts: Optional[AccountStore] = None) -> dict:
    """Devralanın PIN'iyle onaylanan devri kaydeder ve kaydı döndürür."""
    require(outgoing, "shift.handover")
    incoming_id = incoming_id.strip()
    notes = (notes or "").strip()
    tasks = [t.strip() for t in (tasks or []) if t and t.strip()]
    if not incoming_id:
        raise HandoverError("Devralan personelin sicil numarası girilmelidir.")
    if incoming_id == outgoing.staff_id:
        raise HandoverError("Vardiya aynı personele devredilemez.")
    if len(notes) > MAX_NOTES:
        raise HandoverError(f"Devir notu en fazla {MAX_NOTES} karakter olabilir.")
    if len(tasks) > MAX_TASKS or any(len(t) > 300 for t in tasks):
        raise HandoverError(f"En fazla {MAX_TASKS} devam eden iş, her biri en çok 300 karakter.")
    if snap.get("role") != outgoing.role:
        raise HandoverError("Durum özeti bu role ait değil; özeti yenileyin.")
    accounts = accounts or AccountStore()
    try:
        incoming = accounts.authenticate(incoming_id, incoming_pin, purpose="handover")
    except AccountError as ex:
        raise HandoverError(f"Devralan doğrulanamadı: {ex}") from None
    if incoming.role != outgoing.role:
        _log_refusal(outgoing, incoming_id, "role")
        raise HandoverError(f"Devralan aynı rolde olmalıdır ({outgoing.role_label}); "
                            f"{incoming.full_name} {incoming.role_label} rolünde.")
    if not incoming.can("shift.handover"):
        raise HandoverError("Devralanın vardiya devri yetkisi yok.")
    details = {
        "role": outgoing.role, "from_id": outgoing.staff_id, "from_name": outgoing.full_name,
        "to_id": incoming.staff_id, "to_name": incoming.full_name, "host": this_station(),
        "since": snap.get("since"), "until": snap.get("until"),
        "notes": notes, "tasks": tasks, "sections": snap.get("sections", {}),
        "counts": {k: len(v) for k, v in snap.get("sections", {}).items()},
    }
    rec = _log().write(outgoing.staff_id, EVENT, details)
    AuditLog().write(outgoing.staff_id, "HANDOVER_SIGNED", {
        "to": incoming.staff_id, "role": outgoing.role, "ref": (rec.get("hash") or "")[:12], "host": this_station()})
    from cockpit_ai import notify
    notify.post("handover", f"{outgoing.role}:{rec.get('ts', '')}",
                f"Vardiya devri: {outgoing.role_label} — {outgoing.full_name} → {incoming.full_name}",
                f"Devreden : {outgoing.full_name} ({outgoing.staff_id})\nDevralan : {incoming.full_name} "
                f"({incoming.staff_id})\nİstasyon : {this_station()}\nDevam eden iş: {len(tasks)}\n\n"
                f"Not:\n{notes or '—'}", outgoing.role, outgoing.staff_id)
    out = dict(details, ts=rec.get("ts", ""), ref=(rec.get("hash") or "")[:12], pending=bool(rec.get("pending")),
               station=rec.get("station", this_station()))
    return out


def _log_refusal(outgoing: Actor, incoming_id: str, reason: str) -> None:
    AuditLog().write(outgoing.staff_id, "HANDOVER_REFUSED", {"to": incoming_id, "reason": reason,
                                                            "host": this_station()})


# ------------------------------------------------------------------ PDF
def make_pdf(rec: dict, out_dir: Optional[Path] = None, company: Optional[dict] = None) -> Path:
    from reportlab.lib import colors as RC
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from . import __version__
    from .marka import pdf_isim
    from .reporting import FlightReport

    fn, fnb = FlightReport._font()
    T = FlightReport._txt
    ts = _ts(rec)
    doc_no = f"GV-DVR-{ts:%Y%m%d-%H%M%S}-{rec.get('role', '').upper()}"
    out_dir = out_dir or dirs().reports
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{doc_no}.pdf"
    co = ((company or {}).get("name") or "").strip()
    grey, light = RC.HexColor("#444444"), RC.HexColor("#888888")
    sty_t = ParagraphStyle("t", fontName=fnb, fontSize=15, leading=18)
    sty_h = ParagraphStyle("h", fontName=fnb, fontSize=10.5, leading=13, spaceBefore=10, spaceAfter=4)
    sty_n = ParagraphStyle("n", fontName=fn, fontSize=8.5, leading=11.5)
    sty_m = ParagraphStyle("m", fontName=fn, fontSize=8.5, leading=11, textColor=grey)

    def kv(rows, widths=(4.6 * cm, 12.4 * cm)):
        t = Table([[T(a), T(b)] for a, b in rows], colWidths=list(widths))
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), fn), ("FONTNAME", (0, 0), (0, -1), fnb), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("TEXTCOLOR", (0, 0), (0, -1), grey), ("LINEBELOW", (0, 0), (-1, -1), 0.25, RC.HexColor("#bbbbbb")),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    def grid(rows):
        data = [[T("Zaman"), T("Referans"), T("Açıklama")]] + \
               [[T(r.get("ts", "")), T(r.get("ref", "")), Paragraph(T(r.get("text", "")), sty_n)] for r in rows]
        t = Table(data, colWidths=[2.4 * cm, 2.8 * cm, 11.8 * cm], repeatRows=1)
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), fn), ("FONTNAME", (0, 0), (-1, 0), fnb), ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("LINEABOVE", (0, 0), (-1, 0), 0.8, RC.black), ("LINEBELOW", (0, 0), (-1, 0), 0.5, RC.black),
            ("LINEBELOW", (0, -1), (-1, -1), 0.8, RC.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [RC.white, RC.HexColor("#f3f3f3")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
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
        canvas.setFillColor(light)
        canvas.drawString(1.8 * cm, 1.05 * cm, T(f"GÖKVATAN {__version__} · Kayıt özeti {rec.get('ref', '')} · "
                                                 "Hash zincirli vardiya devri kaydından üretilmiştir."))
        canvas.drawRightString(w - 1.8 * cm, 1.05 * cm, T(f"Sayfa {doc_.page}"))
        canvas.restoreState()

    def fmt(iso):
        d = _ts({"ts": iso})
        return d.strftime("%d.%m.%Y %H:%M") if d != datetime.min else "—"

    st = [Paragraph(T("VARDİYA DEVİR TESLİM TUTANAĞI"), sty_t), Spacer(1, 4),
          Paragraph(T(f"{role_label(rec.get('role', ''))} · {fmt(rec.get('ts'))}"), sty_m), Spacer(1, 8),
          Paragraph(T("1. DEVİR BİLGİLERİ"), sty_h),
          kv([("Devreden", f"{rec.get('from_name', '')} (sicil {rec.get('from_id', '')})"),
              ("Devralan", f"{rec.get('to_name', '')} (sicil {rec.get('to_id', '')}) — PIN ile onaylandı"),
              ("Rol", role_label(rec.get("role", ""))),
              ("Kapsanan dönem", f"{fmt(rec.get('since'))} – {fmt(rec.get('until'))}"),
              ("İstasyon", rec.get("station") or rec.get("host", "")),
              ("Kayıt özeti (hash)", rec.get("ref") or "sunucuya gönderilmeyi bekliyor")])]
    no = 2
    st.append(Paragraph(T(f"{no}. DEVREDENİN NOTU"), sty_h))
    st.append(Paragraph(T(rec.get("notes") or "Not girilmedi.").replace("\n", "<br/>"), sty_n))
    no += 1
    st.append(Paragraph(T(f"{no}. DEVAM EDEN İŞLER"), sty_h))
    tasks = rec.get("tasks") or []
    st.append(kv([(f"{i}.", t) for i, t in enumerate(tasks, 1)], (1.0 * cm, 16.0 * cm)) if tasks else Paragraph(T("Devam eden iş yok."), sty_n))
    for key, (title, _perms) in SECTIONS.items():
        rows = (rec.get("sections") or {}).get(key)
        if rows is None:
            continue
        no += 1
        st.append(Paragraph(T(f"{no}. {title.upper()} ({len(rows)})"), sty_h))
        st.append(grid(rows) if rows else Paragraph(T("Kayıt yok."), sty_m))
    st += [Spacer(1, 18), kv([("Devreden imza", ""), ("Devralan imza", "")]),
           Spacer(1, 6), Paragraph(T("Elektronik onay: devralan personel kendi sicil numarası ve PIN'i ile "
                                     "doğrulanmıştır. Islak imza alanları kurum prosedürü gerektiriyorsa kullanılır."), sty_m)]
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=2.0 * cm,
                            bottomMargin=2.0 * cm, title="Vardiya Devir Teslim Tutanağı", author=co or "GÖKVATAN")
    doc.build(st, onFirstPage=on_page, onLaterPages=on_page)
    return out
