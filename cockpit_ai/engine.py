"""CockpitAI karar destek motoru (arayüzden bağımsız).

Çalışma sırası:
  1. Kullanıcı mesajında hesaplanabilir bir görev varsa (METAR, yakıt planı,
     divert, FTL, TCAS, motor trendi, denetim zinciri...) bunu `avionics`
     modülleriyle DETERMİNİSTİK olarak hesaplar. Sayısal sonuçlar asla bir
     dil modelinin tahminine bırakılmaz → halüsinasyon riski yok.
  2. Serbest sorular için yerel Ollama (gizlilik: veri makineden çıkmaz)
     varsa ona rol + canlı bağlam ile sorar.
  3. Hiçbiri yoksa rol bazlı yerleşik bilgi tabanından yanıt verir.

Her yanıt rol yetkisine tabidir; ör. Yer Hizmetleri personeli TCAS
verisini, Teknik Ekip uçuş listesini göremez.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from typing import Callable, Optional

from avionics import airports, diversion, fatigue, fuel, health, weather
from avionics.geo import haversine_nm

from .audit import AuditLog
from .permissions import Actor

ContextProvider = Callable[[], dict]

ROLE_FOCUS = {
    "admin": "Sistem yönetimi, tüm operasyon modülleri.",
    "ops": "Uçuş harekât: planlama, yakıt, NOTAM, divert, ekip FTL.",
    "captain": "Kokpit karar desteği: METAR, pist rüzgarı, yakıt, divert, TCAS.",
    "atc": "Trafik ayrımı, STCA/TCAS, kısıtlı sahalar.",
    "technical": "Arıza ilk değerlendirme, MEL, motor trend izleme.",
    "ground": "Yolcu hakları, rötar/iptal prosedürleri, aktarım koordinasyonu.",
    "cybersecurity": "Erişim denetimi, hatalı girişler, kayıt bütünlüğü.",
    "safety": "Emniyet yönetimi: olay ve risk değerlendirmesi, METAR, TCAS, yakıt, divert.",
}

_METAR_RX = re.compile(r"\b([A-Z]{4}\s\d{6}Z\s.*)", re.S)


def _norm(s: str) -> str:
    return s.lower().translate(str.maketrans("çğıöşüâî", "cgiosuai"))


class CockpitEngine:
    OLLAMA = "http://localhost:11434"

    def __init__(self, actor: Actor, context: Optional[ContextProvider] = None,
                 audit: Optional[AuditLog] = None, use_llm: bool = True):
        self.actor = actor
        self.context = context or (lambda: {})
        self.audit = audit or AuditLog()
        self.use_llm = use_llm
        self._ollama_model: Optional[str] = None
        self.backend = "builtin"

    # ------------------------------------------------------------ backend
    def detect_backend(self) -> str:
        if not self.use_llm:
            return "builtin"
        try:
            req = urllib.request.Request(f"{self.OLLAMA}/api/tags", headers={"User-Agent": "GOKVATAN/4.0"})
            with urllib.request.urlopen(req, timeout=1.5) as r:
                models = [m["name"] for m in json.loads(r.read()).get("models", [])]
            if models:
                self._ollama_model = next((m for m in models if any(k in m.lower() for k in
                                           ("llama3", "qwen", "mistral", "gemma", "phi"))), models[0])
                self.backend = f"ollama:{self._ollama_model}"
                return self.backend
        except Exception:
            pass
        self.backend = "builtin"
        return self.backend

    # ------------------------------------------------------------ ana giriş
    def answer(self, text: str, history: Optional[list] = None) -> str:
        text = (text or "").strip()
        if not text:
            return "Bir soru yazın. 'yardım' yazarak yapabileceklerimi görebilirsiniz."
        self.audit.write(self.actor.staff_id, "AI_QUERY", {"role": self.actor.role, "chars": len(text)})
        try:
            tool = self._tools(text)
        except PermissionError as ex:
            return f"YETKİ YOK — {ex}"
        except Exception as ex:   # hesaplama hatası kullanıcıya açıkça söylenir
            return f"Hesaplama yapılamadı: {ex}"
        if tool:
            return tool
        if self._ollama_model:
            try:
                return self._ask_ollama(text, history or [])
            except Exception:
                pass
        return self._knowledge(text)

    def _need(self, perm: str, what: str) -> None:
        if not self.actor.can(perm):
            raise PermissionError(f"{self.actor.role_label} rolü '{what}' bilgisine erişemez.")

    # ------------------------------------------------------------ araçlar
    def _tools(self, text: str) -> Optional[str]:
        n = _norm(text)
        ctx = self.context() or {}

        if n in ("yardim", "help", "?", "neler yapabilirsin"):
            return self.help()

        # METAR: ham rapor yapıştırıldıysa çöz
        m = _METAR_RX.search(text.upper())
        if m and ("metar" in n or re.search(r"\b\d{5}(G\d{2})?KT\b", text.upper())):
            return self._metar(m.group(1))
        mm = re.search(r"metar\s+([a-z]{3,4})\b", n)
        if mm:
            ap = airports.find(mm.group(1))
            if not ap:
                return f"{mm.group(1).upper()} meydanı veritabanında yok."
            raw = weather.fetch_metar(ap.icao)
            if not raw:
                return (f"{ap.icao} için canlı METAR alınamadı (internet yok veya servis kapalı).\n"
                        f"Ham METAR metnini yapıştırırsanız çözümlerim.")
            return self._metar(raw)

        if any(k in n for k in ("tcas", "trafik", "catisma", "stca", "ayrim")):
            self._need("safety.view", "trafik çatışma")
            adv = ctx.get("advisories") or []
            if not adv:
                return "Şu an aktif trafik tavsiyesi (TA/RA/STCA) yok. Tüm uçaklar ayrım minimumlarının dışında."
            return "Aktif trafik tavsiyeleri (en kritik önce):\n" + "\n".join(f"  • {a}" for a in adv[:8])

        if "yakit" in n or "fuel" in n:
            self._need("safety.view", "yakıt planı")
            return self._fuel(text, ctx)

        if any(k in n for k in ("divert", "acil", "en yakin meydan", "emergency")):
            self._need("safety.view", "divert danışmanı")
            return self._divert(text, ctx)

        if "ftl" in n or "yorgunluk" in n or "gorev suresi" in n or "fdp" in n:
            return self._ftl(n)

        if any(k in n for k in ("motor", "egt", "titresim", "ectm")):
            self._need("maintenance.view", "motor trend")
            return self._engine(text)

        if "mel" in n.split() or "minimum equipment" in n or "ertele" in n:
            self._need("maintenance.view", "MEL")
            return self._mel()

        if any(k in n for k in ("denetim", "audit", "butunluk", "hatali giris", "siber")):
            self._need("audit.view", "denetim kaydı")
            s = self.audit.security_summary()
            lines = [f"Denetim zinciri: {'BÜTÜN' if s['chain_ok'] else 'KIRIK — kayıt #' + str(s['first_bad'])}",
                     f"Toplam kayıt: {s['records']}", f"Hesap kilitleme olayı: {s['lockouts']}"]
            if s["failed_logins"]:
                lines.append("Hatalı giriş denemeleri (son 500 kayıt):")
                for k, v in sorted(s["failed_logins"].items(), key=lambda x: -x[1])[:10]:
                    lines.append(f"  • {k}: {v} deneme" + ("  — kaba kuvvet (brute-force) şüphesi şüphesi" if v >= 5 else ""))
            if not s["chain_ok"]:
                lines.append("ÖNERİ: Log dosyasını adli kopya olarak alın, olay müdahale prosedürünü başlatın.")
            return "\n".join(lines)

        if any(k in n for k in ("aktif ucus", "ucuslari", "ucus listesi", "durum")):
            self._need("radar.view", "uçuş listesi")
            fl = [f for f in ctx.get("flights") or [] if f.get("source") != "schedule" or f["status"] == "ACTIVE"]
            if not fl:
                return "Kayıtlı aktif uçuş yok."
            rows = [f"Aktif uçuşlar ({len(fl)}):"]
            for f in fl[:15]:
                eta = f"ETA {f['eta_min']:.0f} dk" if f.get("eta_min") else ""
                rows.append(f"  • {f['ident']} {f['callsign']} {f['origin']}→{f['dest']} FL{int(f['alt']) // 100:03d} "
                            f"{f.get('phase', '')} GS {f.get('gs', 0):.0f} kt {eta} yakıt:{f.get('fuel_status', '?')}")
            return "\n".join(rows)
        return None

    # ------------------------------------------------------------ alt hesaplar
    def _metar(self, raw: str) -> str:
        m = weather.parse_metar(raw.strip().split("\n")[0])
        out = [m.describe()]
        ap = airports.find(m.station)
        if ap:
            rws = weather.runway_winds(m, ap.runway_headings())
            if rws and m.wind_kt:
                b = rws[0]
                out.append(f"Önerilen pist: {b.runway} — karşı {b.headwind:+.0f} kt, yan {abs(b.crosswind):.0f} kt"
                           + (f" (hamlede {b.gust_crosswind:.0f} kt)" if m.gust_kt else ""))
            if m.qnh_hpa and m.temp_c is not None:
                da = weather.density_altitude_ft(ap.elev_ft, m.qnh_hpa, m.temp_c)
                out.append(f"Yoğunluk irtifası: {da:,.0f} ft (meydan {ap.elev_ft:,} ft)"
                           + ("  — kalkış performansı düşer" if da - ap.elev_ft > 2000 else ""))
        for hz in m.has_hazard:
            out.append("UYARI: " + hz)
        return "\n".join(out)

    def _find_model(self, text: str, ctx: dict) -> Optional[tuple[str, dict]]:
        models = ctx.get("models") or {}
        n = _norm(text)
        best = None
        for name, d in models.items():
            key = _norm(name)
            tokens = [t for t in re.split(r"[\s\-]+", key) if len(t) >= 3]
            if key in n or any(t in n for t in tokens if any(ch.isdigit() for ch in t) or len(t) >= 5):
                if best is None or len(key) > len(_norm(best[0])):
                    best = (name, d)
        return best

    def _fuel(self, text: str, ctx: dict) -> str:
        codes = [c for c in re.findall(r"\b[A-Za-z]{3,4}\b", text) if airports.find(c)]
        found = self._find_model(text, ctx)
        flight = self._find_flight(text, ctx)
        if flight and not (found and len(codes) >= 2):
            st = flight.get("fuel_status_detail")
            if st:
                return (f"{flight['ident']} yakıt durumu: {st['level']}\n  FOB {st['fob_kg']:,} kg · varışa yakma {st['burn_to_dest_kg']:,} kg"
                        f" · inişte {st['landing_fuel_kg']:,} kg (final rezerv {st['final_reserve_kg']:,} kg)\n  {st['message']}")
        if not found or len(codes) < 2:
            return ("Yakıt planı için uçak modeli ve iki meydan yazın. Örnek:\n"
                    "  'yakıt A320 ESB IST'  veya  'yakıt Boeing 737-8 AYT ADB karşı rüzgar 40'")
        name, d = found
        a, b = airports.find(codes[0]), airports.find(codes[1])
        hw = 0.0
        mh = re.search(r"(karsi|kuyruk)\s*ruzgar\w*\s*(\d+)", _norm(text))
        if mh:
            hw = float(mh.group(2)) * (1 if mh.group(1) == "karsi" else -1)
        perf = fuel.AircraftPerf(name, d["fuel_kgh"], d["speed_kt"], d["alt_ft"], d["range_nm"],
                                 "piston" if "hafif" in _norm(d.get("mtype", "")) else "turbine")
        dist = haversine_nm(a.pos, b.pos)
        alt_ap = min((x for x in airports.AIRPORTS if x.icao != b.icao and x.longest_rwy_m >= 2000),
                     key=lambda x: haversine_nm(x.pos, b.pos))
        p = fuel.plan(perf, dist, None, hw, haversine_nm(b.pos, alt_ap.pos))
        lines = [f"ICAO yakıt planı — {name}  {a.iata}→{b.iata}  (alternatif {alt_ap.iata})"]
        lines += [f"  {k:<16}: {v}" for k, v in p.as_rows()]
        lines += ["  UYARI: " + w for w in p.warnings]
        return "\n".join(lines)

    def _find_flight(self, text: str, ctx: dict) -> Optional[dict]:
        up = text.upper()
        found = [f for f in ctx.get("flights") or []
                 if f["ident"].upper() in up or (f["callsign"] and f["callsign"].upper() in up)
                 or (f.get("flight") and f["flight"] in up.replace(" ", "").replace("-", ""))]
        # Tarifede aynı numara her gün uçar: havadaki uçuş öne alınır
        return next((f for f in found if f.get("status") == "ACTIVE"), found[0] if found else None)

    def _divert(self, text: str, ctx: dict) -> str:
        f = self._find_flight(text, ctx)
        if not f:
            ids = ", ".join(x["ident"] for x in (ctx.get("flights") or [])[:8])
            return f"Hangi uçuş? Örnek: 'acil TK-1846 motor arızası'. Uçuşlar: {ids or '—'}"
        if f.get("lat") is None:
            return f"{f['ident']} için konum bilgisi yok (uçuş havada değil ya da gözetim verisi gelmiyor)."
        n = _norm(text)
        emergency = "Motor arızası"
        for key in diversion.URGENCY:
            if _norm(key.split()[0]) in n:
                emergency = key
        opts = diversion.advise((f["lat"], f["lon"]), f.get("gs") or 300, f.get("req_rwy_m", 2000), emergency,
                                fob_kg=f.get("fob_kg"), burn_kgh=f.get("burn_kgh"))
        lines = [f"{f['ident']} için divert önerileri — {emergency} (konum {f['lat']:.2f}N {f['lon']:.2f}E, FL{int(f['alt']) // 100:03d}):"]
        for o in opts[:4]:
            lines.append("  " + o.line())
            lines.append("      " + "; ".join(o.notes[:3]))
        if f.get("position_estimated"):
            lines.append("Konum tarife saatlerinden hesaplanan tahmindir, gözetim verisi değildir; gerçek konumu ATC'den "
                         "doğrulayın.")
        lines.append("Not: Kesin karar kaptan pilotundur; ATC'ye 'MAYDAY/PAN PAN' bildirimi ve transponder 7700.")
        return "\n".join(lines)

    def _ftl(self, n: str) -> str:
        t = re.search(r"(\d{1,2})[:.](\d{2})", n)
        s = re.search(r"(\d+)\s*sektor", n)
        h = re.search(r"(\d+(?:[.,]\d+)?)\s*saat", n)
        if not t:
            return ("FTL hesabı için görev başlangıç saati, sektör sayısı ve planlanan süreyi yazın.\n"
                    "Örnek: 'ftl 06:30 4 sektör 11 saat'")
        start = datetime.now().replace(hour=int(t.group(1)), minute=int(t.group(2)), second=0, microsecond=0)
        sectors = int(s.group(1)) if s else 2
        hours = float(h.group(1).replace(",", ".")) if h else 10.0
        rep = fatigue.assess(start, int(hours * 60), sectors)
        mx = rep.max_fdp_min
        lines = [f"EASA ORO.FTL.205 — başlangıç {start:%H:%M}, {sectors} sektör",
                 f"  Azami FDP : {mx // 60}:{mx % 60:02d}",
                 f"  Planlanan : {int(hours)}:{int(hours * 60) % 60:02d}",
                 f"  WOCL çakışması: {rep.wocl_min} dk",
                 f"  Risk: {rep.risk}"]
        lines += ["  • " + x for x in rep.findings]
        return "\n".join(lines)

    def _engine(self, text: str) -> str:
        tail = re.search(r"\b(TC-[A-Z]{3}|[A-Z]{2}-\d+)\b", text.upper())
        name = tail.group(1) if tail else "TC-GVA"
        seed = sum(map(ord, name))
        # Demo: tescile göre deterministik sentetik veri (gerçek sistemde ACARS/QAR verisi)
        degrade = -8.0 - (seed % 20)
        event = 100 if seed % 3 == 0 else None
        s = health.synthetic(name, cycles=140, degrade_per_1000=degrade, start_margin=38, event_at=event, seed=seed)
        r = health.analyse(name + " #1", s)
        lines = [f"Motor trend analizi — {r.engine} (son {len(s)} çevrim, demo verisi)",
                 f"  EGT marjı: {s[-1].egt_margin_c:.1f} °C, eğilim {r.egt_slope_per_1000:+.1f} °C / 1000 çevrim",
                 f"  Limite (15 °C) kalan: {r.cycles_to_limit if r.cycles_to_limit is not None else '—'} çevrim",
                 f"  Durum: {r.status}"]
        lines += ["  BULGU: " + a for a in (r.vib_anomalies + r.oil_findings)[:5]]
        lines.append("  Öneri: " + r.recommendation)
        return "\n".join(lines)

    @staticmethod
    def _mel() -> str:
        return ("MEL (Minimum Equipment List) erteleme kategorileri — ICAO / EASA MMEL:\n"
                "  • A: MEL'de belirtilen özel süre (ör. 'sonraki 2 uçuş')\n"
                "  • B: 3 ardışık takvim günü\n"
                "  • C: 10 ardışık takvim günü\n"
                "  • D: 120 ardışık takvim günü\n"
                "Prosedür: arıza teknik kayda (TLB) yazılır → MEL maddesi ve (O)/(M) prosedürleri uygulanır → "
                "kokpitte INOP etiketi → kaptan bilgilendirilir. MEL'de olmayan arızada uçak sevk edilemez (AOG).")

    # ------------------------------------------------------------ dil modeli
    def _ask_ollama(self, text: str, history: list) -> str:
        ctx = self.context() or {}
        safe_ctx = {}
        if self.actor.can("radar.view"):
            safe_ctx["flights"] = [{k: f.get(k) for k in ("ident", "callsign", "origin", "dest", "alt", "phase", "fuel_status")}
                                   for f in (ctx.get("flights") or [])[:10]]
        if self.actor.can("safety.view"):
            safe_ctx["advisories"] = (ctx.get("advisories") or [])[:5]
            safe_ctx["zones"] = ctx.get("zones") or []
        system = (f"Sen GÖKVATAN CockpitAI'sin. Kullanıcı: {self.actor.full_name}, rol: {self.actor.role_label}. "
                  f"Odak: {ROLE_FOCUS.get(self.actor.role, '')} Kullanıcının dilinde kısa, teknik ve doğru yanıt ver. "
                  "Emin olmadığın sayısal değer uydurma; güncel AIP/NOTAM/üretici dokümanına yönlendir. "
                  "Rolün yetkisi dışındaki operasyonel bilgileri paylaşma.\n"
                  f"Canlı bağlam: {json.dumps(safe_ctx, ensure_ascii=False)}")
        msgs = [{"role": "system", "content": system}] + history[-12:] + [{"role": "user", "content": text}]
        payload = json.dumps({"model": self._ollama_model, "messages": msgs, "stream": False}).encode("utf-8")
        req = urllib.request.Request(f"{self.OLLAMA}/api/chat", data=payload, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read()).get("message", {}).get("content", "").strip() or self._knowledge(text)

    # ------------------------------------------------------------ bilgi tabanı
    def _knowledge(self, text: str) -> str:
        n = _norm(text)
        if any(k in n for k in ("rotar", "tazminat", "yolcu hak", "iptal", "shy")):
            return ("SHY-YOLCU (Hava Yolcu Hakları Yönetmeliği) özet — güncel metni SHGM'den doğrulayın:\n"
                    "  İkram (yiyecek/içecek, gerekirse konaklama) yükümlülüğü:\n"
                    "    • ≤1500 km: ≥2 saat rötar · 1500–3500 km: ≥3 saat · >3500 km: ≥4 saat\n"
                    "  ≥5 saat rötar: yolcunun bilet bedeli iadesi hakkı.\n"
                    "  İptal / uçağa alınmama tazminatı:\n"
                    "    • İç hat: 100 € · ≤1500 km: 250 € · 1500–3500 km: 400 € · >3500 km: 600 €\n"
                    "  Olağanüstü haller (hava, ATC grevi, güvenlik) tazminatı düşürebilir, ikramı düşürmez.\n"
                    "Prosedür: rötar bildirimi → yolcuya yazılı hak bildirimi → ikram/konaklama → kayıt (DELAY).")
        if any(k in n for k in ("notam", "kapali saha", "saha")):
            zones = (self.context() or {}).get("zones") or []
            return "Tanımlı kısıtlı sahalar:\n" + ("\n".join(f"  • {z}" for z in zones) or "  —") + \
                   "\nRota kontrolü bacak (segment) bazlıdır ve saha alt/üst limitleri dikkate alınır."
        if "kus" in n:
            return ("Kuş çarpması riski irtifa (<3000 ft en yüksek), mevsim (Mart–Mayıs, Ağustos–Ekim göç), "
                    "günün saati (şafak/alacakaranlık) ve göç koridoruna yakınlıkla hesaplanır. "
                    "Yüksek riskte: 10.000 ft altında 250 kt, iniş ışıkları açık, BIRDTAM kontrolü.")
        if "squawk" in n or "transponder" in n or "7700" in n:
            return "Transponder acil kodları: 7500 yasa dışı müdahale · 7600 telsiz arızası · 7700 genel acil durum."
        return self.help(prefix="Bu soruyu tam anlayamadım.\n\n")

    def help(self, prefix: str = "") -> str:
        a = self.actor
        items = []
        if a.can("radar.view"):
            items.append("'aktif uçuşlar' — canlı uçuş durumu (faz, ETA, yakıt)")
        if a.can("safety.view"):
            items += ["'metar LTFM' veya ham METAR yapıştır — çözüm + pist rüzgarı + yoğunluk irtifası",
                      "'yakıt A320 ESB IST [karşı rüzgar 30]' — ICAO yakıt planı",
                      "'yakıt TK-1846' — uçuş içi MINIMUM/MAYDAY FUEL izleme",
                      "'acil TK-1846 motor arızası' — divert meydan sıralaması",
                      "'tcas' / 'trafik' — STCA/TCAS tavsiyeleri"]
        items.append("'ftl 06:30 4 sektör 11 saat' — EASA görev süresi kontrolü")
        if a.can("maintenance.view"):
            items += ["'motor TC-JRA' — EGT trendi / titreşim anomalisi", "'mel' — erteleme kategorileri"]
        if a.can("ground.ops") or a.role in ("admin", "ops"):
            items.append("'rötar tazminatı' — SHY-YOLCU yolcu hakları")
        if a.can("audit.view"):
            items.append("'denetim' — log bütünlüğü ve brute-force analizi")
        return prefix + f"{a.role_label} olarak şunları sorabilirsiniz:\n" + "\n".join("  • " + i for i in items)
