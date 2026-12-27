"""Denetim kaydı üzerinde kural tabanlı tehdit analizi.

Kurallar (son 24 saat varsayılan):
  * Kaba kuvvet: aynı sicile 10 dk içinde ≥3 hatalı PIN
  * Sicil taraması: kayıtlı olmayan sicil numaralarıyla ≥3 deneme
  * Hesap kilitlenmesi
  * Yetkisiz istasyon girişimi
  * Mesai dışı başarılı giriş (politikadaki saat aralığı)
  * Yeni istasyondan ilk giriş
  * Köprü (API) reddi — 10 dk içinde ≥5 ise yüksek
  * Yönetici yetkisi verilmesi, politika / güvenlik duvarı değişikliği
  * Denetim kaydı zincirinin kırılması (kritik)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .policy import SecurityPolicy

SEVERITIES = ("KRİTİK", "YÜKSEK", "ORTA", "DÜŞÜK", "BİLGİ")
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}


@dataclass
class Finding:
    severity: str
    category: str
    subject: str
    detail: str
    ts: str = ""


def _ts(r: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(r.get("ts", ""))
    except (TypeError, ValueError):
        return None


def _clusters(times: list[datetime], window: timedelta, threshold: int) -> list[tuple[datetime, int]]:
    """Kayan pencerede eşik aşımı yapan kümeler: (başlangıç, adet)."""
    times = sorted(times)
    out, i = [], 0
    while i < len(times):
        j = i
        while j + 1 < len(times) and times[j + 1] - times[i] <= window:
            j += 1
        n = j - i + 1
        if n >= threshold:
            out.append((times[i], n))
            i = j + 1
        else:
            i += 1
    return out


def analyze(rows: list[dict], policy: Optional[SecurityPolicy] = None, now: Optional[datetime] = None,
            hours: int = 24, chain_ok: bool = True, first_bad: Optional[int] = None) -> list[Finding]:
    policy = policy or SecurityPolicy()
    now = now or datetime.now()
    since = now - timedelta(hours=hours)
    out: list[Finding] = []
    if not chain_ok:
        out.append(Finding("KRİTİK", "Kayıt bütünlüğü", "Denetim kaydı",
                           f"Hash zinciri #{first_bad} numaralı kayıtta kırılmış; kayıt dosyası değiştirilmiş olabilir.",
                           now.isoformat(timespec="seconds")))

    seen_hosts: dict[str, set] = defaultdict(set)
    fails: dict[str, list] = defaultdict(list)
    unknown: list = []
    denied: list = []
    for r in rows:
        t = _ts(r)
        if t is None:
            continue
        ev, actor, d = r.get("event", ""), r.get("actor", "?"), r.get("details") or {}
        recent = t >= since
        host = d.get("host", "")
        if ev == "LOGIN_OK":
            if recent:
                if host and seen_hosts[actor] and host not in seen_hosts[actor]:
                    out.append(Finding("ORTA", "Yeni istasyon", actor,
                                       f"İlk kez {host} istasyonundan oturum açıldı.", r["ts"]))
                if policy.is_off_hours(t.hour):
                    out.append(Finding("DÜŞÜK", "Mesai dışı giriş", actor,
                                       f"{t:%H:%M} saatinde oturum açıldı ({host or 'istasyon bilinmiyor'}).", r["ts"]))
            if host:
                seen_hosts[actor].add(host)
        if not recent:
            continue
        if ev == "LOGIN_FAIL":
            reason = d.get("reason")
            if reason == "pin":
                fails[actor].append(t)
            elif reason == "unknown":
                unknown.append((t, actor))
            elif reason == "workstation":
                out.append(Finding("YÜKSEK", "Yetkisiz istasyon", actor,
                                   f"İzin listesinde olmayan {host} istasyonundan giriş denendi.", r["ts"]))
            elif reason == "disabled":
                out.append(Finding("ORTA", "Askıdaki hesap", actor, "Devre dışı hesapla giriş denendi.", r["ts"]))
        elif ev == "ACCOUNT_LOCKED":
            out.append(Finding("YÜKSEK", "Hesap kilitlendi", actor,
                               f"Ardışık hatalı PIN sonrası hesap {int(d.get('seconds', 0)) // 60} dk kilitlendi.", r["ts"]))
        elif ev == "LOGIN_RATE_LIMIT":
            src = d.get("station") or d.get("address") or "?"
            what = {"station": "istasyondan hatalı PIN", "address": "ağ adresinden hatalı PIN",
                    "key": "ağ adresinden geçersiz istasyon anahtarı"}.get(d.get("scope"), "kaynaktan hatalı deneme")
            out.append(Finding("YÜKSEK", "Giriş hız sınırı", src,
                               f"{int(d.get('window_s', 0)) // 60 or 1} dk içinde {d.get('limit', '?')} {what} denemesi; "
                               f"kaynak {max(1, int(d.get('seconds', 0)) // 60)} dk engellendi"
                               + (f" (adres {d['address']})." if d.get("address") and d.get("station") else "."),
                               r["ts"]))
        elif ev == "CLIENT_INTEGRITY":
            src = d.get("station") or "?"
            note = " Oturum açması engellendi." if d.get("blocked") else ""
            status = d.get("status")
            if status == "tampered":
                out.append(Finding("YÜKSEK", "İstemci programı değiştirilmiş", src,
                                   f"Program dosyaları {d.get('version', '?')} sürümünün onaylı kurulumundan farklı "
                                   f"(özet {d.get('digest', '?')}…).{note}", r["ts"]))
            elif status == "unknown":
                out.append(Finding("ORTA", "Onaysız istemci programı", src,
                                   f"Sunucuda onaylı olmayan program ({d.get('version') or 'sürüm bilinmiyor'}).{note}",
                                   r["ts"]))
            elif status == "outdated":
                out.append(Finding("DÜŞÜK", "Eski istemci sürümü", src,
                                   f"İstasyonda {d.get('version') or 'bilinmeyen'} sürümü çalışıyor; güncellenmeli.{note}",
                                   r["ts"]))
            if d.get("signs"):
                out.append(Finding("ORTA", "İstemcide kurcalama işareti", src,
                                   "; ".join(d.get("signs_text") or d.get("signs"))[:300] + ".", r["ts"]))
        elif ev == "BRIDGE_DENIED":
            denied.append((t, d))
        elif ev == "ROLE_CHANGE" and d.get("to") == "admin":
            out.append(Finding("ORTA", "Yetki yükseltme", d.get("staff_id", "?"),
                               f"{actor} tarafından Sistem Yöneticisi rolü verildi.", r["ts"]))
        elif ev in ("POLICY_CHANGE", "FIREWALL_CHANGE", "NOTIFY_RULES_CHANGE", "SMTP_CONFIG"):
            what = {"POLICY_CHANGE": "Erişim politikası", "FIREWALL_CHANGE": "Köprü güvenlik duvarı",
                    "NOTIFY_RULES_CHANGE": "Bildirim kuralları", "SMTP_CONFIG": "E-posta sunucusu"}[ev]
            out.append(Finding("BİLGİ", "Yapılandırma değişikliği", actor,
                               f"{what}: " + "; ".join(f"{k} {v}" for k, v in d.items()), r["ts"]))
        elif ev == "STATION_CONFIG":
            target = d.get("url") or "yerel depo"
            out.append(Finding("ORTA", "Veri deposu değişikliği", d.get("host", actor),
                               f"{actor}: istasyon {d.get('previous', '?')} → {d.get('mode', '?')} ({target}).", r["ts"]))
        elif ev == "OFFLINE_AUTH":
            out.append(Finding("BİLGİ", "Çevrimdışı giriş", actor,
                               f"Merkezi sunucuya ulaşılamadığı için son bilinen hesap kopyasıyla doğrulandı "
                               f"({d.get('host', '?')}).", r["ts"]))
        elif ev == "SESSION_REVOKED":
            out.append(Finding("BİLGİ", "Oturum sonlandırma", d.get("staff_id", "?"),
                               f"{actor} tarafından sonlandırıldı: {d.get('reason', '')}", r["ts"]))
        elif ev == "INTEGRITY_CHECK" and not d.get("ok", True):
            out.append(Finding("YÜKSEK", "Program bütünlüğü", "Kaynak dosyalar",
                               f"Taban çizgisinden sapma: {d.get('modified', 0)} değişmiş, {d.get('added', 0)} yeni, "
                               f"{d.get('removed', 0)} silinmiş dosya.", r["ts"]))

    for actor, times in fails.items():
        for start, n in _clusters(times, timedelta(minutes=10), 3):
            out.append(Finding("YÜKSEK", "Kaba kuvvet şüphesi", actor,
                               f"10 dk içinde {n} hatalı PIN denemesi.", start.isoformat(timespec="seconds")))
    if len(unknown) >= 3:
        ids = sorted({a for _, a in unknown})
        out.append(Finding("ORTA", "Sicil taraması", ", ".join(ids[:6]) + ("…" if len(ids) > 6 else ""),
                           f"Kayıtlı olmayan sicil numaralarıyla {len(unknown)} giriş denemesi.",
                           max(t for t, _ in unknown).isoformat(timespec="seconds")))
    if denied:
        burst = _clusters([t for t, _ in denied], timedelta(minutes=10), 5)
        reasons = defaultdict(int)
        for _, d in denied:
            reasons[d.get("reason", "token")] += 1
        txt = ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items()))
        out.append(Finding("YÜKSEK" if burst else "DÜŞÜK", "Köprü erişim reddi", "Localhost API",
                           f"{len(denied)} istek reddedildi ({txt}).",
                           max(t for t, _ in denied).isoformat(timespec="seconds")))
    out.sort(key=lambda f: (SEV_RANK.get(f.severity, 9), -(datetime.fromisoformat(f.ts).timestamp() if f.ts else 0)))
    return out
