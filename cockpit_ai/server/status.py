"""Sunucu durumu: veritabanı, kayıtlar, istasyonlar, oturumlar, yedek, güvenlik olayları.

Hem `/v2/admin/status` ucu (güvenlik merkezindeki *Sunucu durumu* sekmesi) hem `--status` komutu kullanır.
Çalışan sunucuya ait bilgiler (çalışma süresi, şu an engelli kaynaklar, üst kademe döngüsü) yalnızca uçta
eklenir; komut satırı veritabanından okunabilenleri gösterir.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select

from ..store import LOGS, use_store
from .db import ServerDB, ServerStore, t_logs, t_tokens

BACKUP_WARN_HOURS = 26          # günlük yedek + pay
WINDOW_HOURS = 24
LOG_LABELS = {"audit": "Denetim", "comms": "Görüşme", "oplog": "Operasyon", "handover": "Vardiya devri",
              "notify": "Bildirim", "sms": "Emniyet (EYS)", "notam": "NOTAM"}


def _parse_ts(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(s)[:19])
    except ValueError:
        return None


def collect(db: ServerDB, verify: bool = False, now: Optional[datetime] = None) -> dict:
    """Veritabanından okunabilen durum. verify=True: tüm kayıt zincirleri baştan doğrulanır (büyük
    veritabanında zaman alabilir)."""
    from ..sessions import SessionRegistry
    from .app import SERVER_STATION
    now = now or datetime.now()
    out: dict = {"time": now.isoformat(timespec="seconds"), "db": {"url": db.describe(), "backend": db.backend,
                                                                  "ok": db.ping()}}
    # --- kayıtlar
    with db.engine.connect() as c:
        counts = dict(c.execute(select(t_logs.c.log, func.count()).group_by(t_logs.c.log)).fetchall())
        last_ts = dict(c.execute(select(t_logs.c.log, func.max(t_logs.c.ts)).group_by(t_logs.c.log)).fetchall())
        tokens = c.execute(select(t_tokens.c.station, t_tokens.c.last_seen)
                           .where(t_tokens.c.closed.is_(None))).fetchall()
    logs = []
    for log in LOGS:
        item = {"name": log, "label": LOG_LABELS.get(log, log), "count": int(counts.get(log, 0)),
                "last": str(last_ts.get(log) or "")[:19]}
        if verify:
            ok, bad, _n = db.verify(log)
            item.update(ok=ok, first_bad=bad)
        logs.append(item)
    out["logs"] = logs
    out["verified"] = verify
    # --- oturumlar ve istasyonlar
    with use_store(ServerStore(db, SERVER_STATION)):
        sessions = SessionRegistry().active()
    per_station = Counter(s.get("host", "") for s in sessions)
    recent = time.time() - 12 * 3600
    tok_station = Counter(st for st, seen in tokens if (seen or 0) >= recent)
    out["stations"] = [{"name": n, "created": str(cr or "")[:19], "last_seen": str(ls or "")[:19],
                        "sessions": per_station.get(n, 0), "tokens": tok_station.get(n, 0)}
                       for n, cr, ls in db.stations()]
    out["sessions"] = {"open": len(sessions), "staff": len({s.get("staff_id") for s in sessions})}
    # --- yedek
    try:
        last = json.loads(db.get_meta("last_backup") or "null")
    except ValueError:
        last = None
    if last:
        ts = _parse_ts(last.get("ts", ""))
        last["age_hours"] = round((now - ts).total_seconds() / 3600, 1) if ts else None
        last["stale"] = last["age_hours"] is None or last["age_hours"] > BACKUP_WARN_HOURS
    out["backup"] = last
    # --- son 24 saatin güvenlik olayları
    since = (now - timedelta(hours=WINDOW_HOURS)).isoformat(timespec="seconds")
    with db.engine.connect() as c:
        rows = c.execute(select(t_logs.c.event, t_logs.c.rec).where(
            t_logs.c.log == "audit", t_logs.c.ts >= since,
            t_logs.c.event.in_(("LOGIN_RATE_LIMIT", "CLIENT_INTEGRITY", "LOGIN_FAIL", "ACCOUNT_LOCKED",
                                "SERVER_START", "SERVER_RESTORE")))).fetchall()
    ev = Counter(r[0] for r in rows)
    client = Counter(json.loads(r[1]).get("details", {}).get("status", "?") for r in rows if r[0] == "CLIENT_INTEGRITY")
    out["security"] = {"window_hours": WINDOW_HOURS, "rate_limit_blocks": ev.get("LOGIN_RATE_LIMIT", 0),
                       "failed_logins": ev.get("LOGIN_FAIL", 0), "locked_accounts": ev.get("ACCOUNT_LOCKED", 0),
                       "client_integrity": dict(client), "restarts": ev.get("SERVER_START", 0)}
    out["warnings"] = warnings(out)
    return out


def warnings(st: dict) -> list[str]:
    w = []
    if not st["db"]["ok"]:
        w.append("Veritabanına ulaşılamıyor.")
    if st.get("verified"):
        bad = [x["label"] for x in st["logs"] if not x.get("ok", True)]
        if bad:
            w.append(f"Kayıt zinciri bozuk: {', '.join(bad)}.")
    b = st.get("backup")
    if not b:
        w.append("Sunucu yedeği hiç alınmamış.")
    elif b.get("stale"):
        w.append(f"Son yedek {b.get('age_hours')} saat önce alınmış (günlük yedek önerilir).")
    sec = st["security"]
    if sec["rate_limit_blocks"]:
        w.append(f"Son 24 saatte {sec['rate_limit_blocks']} giriş hız sınırı engeli.")
    if sec["client_integrity"].get("tampered"):
        w.append(f"Son 24 saatte {sec['client_integrity']['tampered']} değiştirilmiş istemci bildirimi.")
    if not st.get("server", {}).get("tls", True):
        w.append("Sunucu TLS olmadan çalışıyor (PIN'ler ağda şifresiz).")
    return w


def render(st: dict) -> str:
    """Komut satırı için metin."""
    lines = [f"GÖKVATAN sunucu durumu — {st['time'].replace('T', ' ')}",
             f"Veritabanı : {st['db']['url']}  ({'erişilebilir' if st['db']['ok'] else 'ERİŞİLEMİYOR'})"]
    srv = st.get("server")
    if srv:
        lines.append(f"Sunucu     : {srv['version']}, {srv['uptime_text']} çalışıyor, TLS {'açık' if srv['tls'] else 'KAPALI'}, "
                     f"istemci denetimi {srv['client_check']}")
    lines.append("")
    lines.append(f"{'Kayıt':<16}{'Sayı':>8}  {'Son kayıt':<20}" + ("Zincir" if st["verified"] else ""))
    for x in st["logs"]:
        chain = ("" if not st["verified"] else
                 "BÜTÜN" if x["ok"] else f"BOZUK (#{x['first_bad']})")
        lines.append(f"{x['label']:<16}{x['count']:>8}  {x['last'].replace('T', ' ') or '—':<20}{chain}")
    lines.append("")
    lines.append(f"İstasyonlar ({len(st['stations'])}), açık oturum {st['sessions']['open']}:")
    for s in st["stations"]:
        lines.append(f"  {s['name']:<14} son görülme {s['last_seen'].replace('T', ' ') or '—':<20} "
                     f"açık oturum {s['sessions']}")
    b = st.get("backup")
    lines.append("")
    lines.append("Son yedek  : " + (f"{b['ts'].replace('T', ' ')} ({b['age_hours']} saat önce, {b.get('file', '')})"
                                    if b else "hiç alınmamış"))
    sec = st["security"]
    lines.append(f"Son {sec['window_hours']} saat: {sec['failed_logins']} hatalı giriş, {sec['locked_accounts']} hesap "
                 f"kilidi, {sec['rate_limit_blocks']} hız sınırı engeli, istemci bütünlüğü {sec['client_integrity'] or '—'}")
    if st["warnings"]:
        lines.append("")
        lines += [f"UYARI: {w}" for w in st["warnings"]]
    return "\n".join(lines)


def uptime_text(seconds: float) -> str:
    m = int(seconds // 60)
    d, m = divmod(m, 1440)
    h, m = divmod(m, 60)
    return (f"{d} gün " if d else "") + f"{h} sa {m} dk"
