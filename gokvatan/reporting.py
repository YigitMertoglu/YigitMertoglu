"""Uçuş operasyon raporu (PDF), yazıcıya gönderme ve dosya açma."""
from __future__ import annotations

import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from avionics import geo as avgeo

from . import __version__
from .config import CATEGORIES, IS_WINDOWS, PHASE_TEXT, STATUS_TEXT, dirs, type_code

try:
    from reportlab.lib import colors as RC
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    RL_OK = True
except ImportError:  # pragma: no cover - reportlab opsiyonel
    RL_OK = False

_FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\DejaVuSans.ttf", r"C:\Windows\Fonts\DejaVuSans-Bold.ttf"),
    (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
]


class FlightReport:
    """A4, siyah-beyaz yazıcı dostu, sayfa numaralı Türkçe uçuş operasyon raporu."""

    _fonts: Optional[tuple[str, str]] = None
    _seq = 0

    @classmethod
    def _font(cls) -> tuple[str, str]:
        if cls._fonts:
            return cls._fonts
        cls._fonts = ("Helvetica", "Helvetica-Bold")
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            for reg, bold in _FONT_CANDIDATES:
                if Path(reg).exists():
                    pdfmetrics.registerFont(TTFont("GV", reg))
                    b = "GV"
                    if Path(bold).exists() and bold != reg:
                        pdfmetrics.registerFont(TTFont("GV-B", bold))
                        b = "GV-B"
                    cls._fonts = ("GV", b)
                    break
        except Exception:
            pass
        return cls._fonts

    @classmethod
    def _txt(cls, s) -> str:
        s = "" if s is None else str(s)
        if cls._font()[0] == "Helvetica":   # Türkçe glif yoksa ASCII'ye indir
            s = s.translate(str.maketrans("çğışöüÇĞİŞÖÜ", "cgisouCGISOU"))
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def make(self, f, m=None, company: Optional[dict] = None, operation: Optional[dict] = None,
             sim_state=None, operator: str = "", out_dir: Optional[Path] = None) -> Path:
        if not RL_OK:
            raise RuntimeError("PDF oluşturmak için reportlab gerekli: pip install reportlab")
        fn, fnb = self._font()
        T = self._txt
        company = company or {}
        op = operation or {}
        now = datetime.now()
        FlightReport._seq += 1
        doc_no = f"GV-OPS-{now:%Y%m%d-%H%M%S}-{f.ident}"
        out_dir = out_dir or dirs().reports
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{doc_no}.pdf"

        black, grey, light = RC.black, RC.HexColor("#444444"), RC.HexColor("#888888")
        sty_h = ParagraphStyle("h", fontName=fnb, fontSize=10.5, leading=13, spaceBefore=10, spaceAfter=4)
        sty_n = ParagraphStyle("n", fontName=fn, fontSize=8.5, leading=11, textColor=grey)
        sty_t = ParagraphStyle("t", fontName=fnb, fontSize=15, leading=18)

        def section(no: int, title: str) -> Paragraph:
            return Paragraph(T(f"{no}. {title.upper()}"), sty_h)

        def kv_table(rows: list, widths=(5.2 * cm, 11.8 * cm)) -> Table:
            t = Table([[T(a), T(b)] for a, b in rows], colWidths=list(widths))
            t.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), fn), ("FONTNAME", (0, 0), (0, -1), fnb),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (0, -1), grey),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, RC.HexColor("#bbbbbb")),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 2), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            return t

        def grid(rows: list, widths: list, align_right_from: int = 99) -> Table:
            t = Table([[T(c) for c in r] for r in rows], colWidths=widths, repeatRows=1)
            t.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), fn), ("FONTNAME", (0, 0), (-1, 0), fnb),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, black), ("LINEBELOW", (0, 0), (-1, 0), 0.5, black),
                ("LINEBELOW", (0, -1), (-1, -1), 0.8, black),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [RC.white, RC.HexColor("#f3f3f3")]),
                ("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT"),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            return t

        co_name = (company.get("name") or "").strip()

        def on_page(canvas, doc_):
            canvas.saveState()
            w, h = A4
            canvas.setFont(fnb, 8)
            canvas.drawString(1.8 * cm, h - 1.2 * cm, T(co_name or "GÖKVATAN Uçuş Operasyon"))
            canvas.setFont(fn, 8)
            canvas.drawRightString(w - 1.8 * cm, h - 1.2 * cm, T(f"Belge No: {doc_no}"))
            canvas.setLineWidth(0.6)
            canvas.line(1.8 * cm, h - 1.35 * cm, w - 1.8 * cm, h - 1.35 * cm)
            canvas.line(1.8 * cm, 1.45 * cm, w - 1.8 * cm, 1.45 * cm)
            canvas.setFillColor(light)
            canvas.drawString(1.8 * cm, 1.05 * cm,
                              T(f"GÖKVATAN {__version__} · Oluşturma: {now:%d.%m.%Y %H:%M} · "
                                "Bu belge sistem kayıtlarından otomatik üretilmiştir."))
            canvas.drawRightString(w - 1.8 * cm, 1.05 * cm, T(f"Sayfa {doc_.page}"))
            canvas.restoreState()

        doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                                topMargin=2.0 * cm, bottomMargin=2.0 * cm,
                                title=f"Uçuş Operasyon Raporu {f.ident}", author=co_name or "GÖKVATAN")
        st: list = []

        # Başlık bloğu
        st.append(Paragraph(T(op.get("report_title") or "Uçuş Operasyon Raporu"), sty_t))
        meta = [x for x in [company.get("address"), company.get("phone") and f"Tel {company['phone']}",
                            company.get("email"), company.get("website")] if x]
        if meta:
            st.append(Paragraph(T(" · ".join(meta)), sty_n))
        st.append(Spacer(1, 0.3 * cm))
        st.append(grid([["Uçuş", "Çağrı işareti", "Kalkış", "Varış", "Durum", "Rapor zamanı (yerel)"],
                        [f.ident, f.callsign, f.origin, f.dest, STATUS_TEXT.get(f.status, f.status),
                         f"{now:%d.%m.%Y %H:%M}"]],
                       [2.3 * cm, 3.6 * cm, 1.8 * cm, 1.8 * cm, 3.0 * cm, 4.5 * cm]))

        no = 1
        if op:
            st.append(section(no, "Operasyon durumu"))
            no += 1
            rows = [("Olay türü", op.get("incident_type", "Normal operasyon")),
                    ("Öncelik", op.get("severity", "Bilgi")),
                    ("Rötar", f"{op.get('delay_min', 0)} dk"),
                    ("İniş meydanı", op.get("landing_site", f.dest)),
                    ("Yolcu/yük aktarımı", op.get("transfer_mode", "Gerekmedi")),
                    ("Sonuç", op.get("resolution", ""))]
            for k, label in (("cause", "Neden"), ("passenger_action", "Yolcu işlemleri"),
                             ("captain_note", "Kaptan notu"), ("ops_note", "Operasyon notu")):
                if (op.get(k) or "").strip():
                    rows.append((label, op[k].strip()))
            st.append(kv_table(rows))
            tl = op.get("timeline") or []
            if tl:
                st.append(Spacer(1, 0.2 * cm))
                st.append(grid([["Saat", "Kayıt"]] + [[a, b] for a, b in tl], [2.5 * cm, 14.5 * cm]))

        st.append(section(no, "Hava aracı"))
        no += 1
        if m:
            st.append(kv_table([
                ("Model / tip kodu", f"{m.name} ({type_code(m.name)})"),
                ("Üretici / sınıf", f"{m.manufacturer} / {m.mtype}"),
                ("Kategori", CATEGORIES.get(m.category, m.category)),
                ("Seyir sürati / servis tavanı", f"{m.speed_kt} kt / {m.alt_ft:,} ft".replace(",", ".")),
                ("Menzil / yakıt akışı", f"{m.range_nm:,} NM / {m.fuel_kgh:,} kg/sa".replace(",", ".")),
                ("Performans verisi kaynağı", m.source)]))
        else:
            st.append(kv_table([("Model", f.model), ("Kategori", CATEGORIES.get(f.kind, f.kind))]))

        st.append(section(no, "Uçuş verileri"))
        no += 1
        route_nm = avgeo.route_length_nm(f.route) if len(f.route) > 1 else 0.0
        rows = [("Planlanan rota uzunluğu", f"{route_nm:.1f} NM ({route_nm * 1.852:.0f} km)"),
                ("Planlanan seyir seviyesi",
                 f"FL{int(sim_state.cruise_alt if sim_state is not None else f.altitude) // 100:03d}"),
                ("Son konum", f"{_dms(f.lat, 'NS')}  {_dms(f.lon, 'EW')}"),
                ("Son baş / sürat", f"{int(f.heading) % 360:03d}° / {f.speed} kt")]
        if sim_state is not None:
            s = sim_state
            rows += [("Uçuş fazı", PHASE_TEXT.get(s.phase, s.phase)),
                     ("Kat edilen / kalan", f"{s.progress_nm:.1f} NM / {s.remaining_nm:.1f} NM"),
                     ("Anlık irtifa / yer sürati", f"{s.alt:,.0f} ft / {s.gs_kt:.0f} kt".replace(",", ".")),
                     ("Kalkış yakıtı (blok − taksi)", f"{s.block_kg:,.0f} kg".replace(",", ".")),
                     ("Yakılan / kalan yakıt", f"{s.burned_kg:,.0f} kg / {s.fob_kg:,.0f} kg".replace(",", "."))]
        if f.incident:
            rows.append(("Olay kaydı", f.incident))
        st.append(kv_table(rows))

        st.append(section(no, "Rota noktaları"))
        no += 1
        wp = [["#", "Enlem", "Boylam", "Bacak NM", "Kümülatif NM", "Rota °"]]
        cum = 0.0
        for i, p in enumerate(f.route):
            seg = avgeo.haversine_nm(f.route[i - 1], p) if i else 0.0
            crs = avgeo.initial_bearing(p, f.route[i + 1]) if i + 1 < len(f.route) else None
            cum += seg
            wp.append([str(i + 1), _dms(p[0], "NS"), _dms(p[1], "EW"), f"{seg:.1f}" if i else "—",
                       f"{cum:.1f}", f"{crs:03.0f}" if crs is not None else "—"])
        st.append(grid(wp, [1.0 * cm, 3.6 * cm, 3.6 * cm, 2.6 * cm, 3.0 * cm, 2.2 * cm], align_right_from=3))

        sig = Table([[T("Hazırlayan"), T("Operasyon sorumlusu"), T("Onaylayan")],
                     [T(operator), "", ""],
                     [T("Ad soyad / imza"), T("Ad soyad / imza"), T("Ad soyad / imza")]],
                    colWidths=[5.66 * cm] * 3, rowHeights=[None, 1.3 * cm, None])
        sig.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), fn), ("FONTNAME", (0, 0), (-1, 0), fnb),
            ("FONTSIZE", (0, 0), (-1, -1), 8), ("TEXTCOLOR", (0, 2), (-1, 2), light),
            ("BOX", (0, 0), (-1, -1), 0.5, black), ("INNERGRID", (0, 0), (-1, -1), 0.25, light),
            ("VALIGN", (0, 1), (-1, 1), "BOTTOM"),
        ]))
        st.append(KeepTogether([section(no, "Onay"), sig]))

        try:
            doc.build(st, onFirstPage=on_page, onLaterPages=on_page)
        except Exception as ex:
            raise RuntimeError(f"PDF oluşturulamadı: {ex}\nHedef: {out}") from ex
        return out


def _dms(value: float, hemi: str) -> str:
    h = hemi[0] if value >= 0 else hemi[1]
    v = abs(value)
    d = int(v)
    mnt = (v - d) * 60
    width = 2 if hemi == "NS" else 3
    return f"{d:0{width}d}°{mnt:05.2f}′{h}"


class PrintDispatcher:
    """PDF'i varsayılan yazıcıya gönderir; sonucu yazdırma günlüğüne işler."""

    def __init__(self, log_path: Optional[Path] = None):
        self.log_path = log_path or (dirs().logs / "yazdirma_kayitlari.txt")

    def print_pdf(self, pdf_path: Path, flight_id: str) -> tuple[bool, str]:
        ts = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        ok, method = False, ""
        try:
            if IS_WINDOWS:
                import os
                os.startfile(str(pdf_path), "print")  # type: ignore[attr-defined]
                ok, method = True, "Windows yazdırma"
            else:
                r = subprocess.run(["lp", str(pdf_path)], capture_output=True, timeout=10)
                ok, method = r.returncode == 0, "lp"
            msg = f"{ts} | {flight_id} | {'GÖNDERİLDİ' if ok else 'BAŞARISIZ'} | {method} | {pdf_path.name}"
        except Exception as ex:
            msg = f"{ts} | {flight_id} | HATA | {ex} | {pdf_path.name}"
        try:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(msg + "\n")
        except OSError:
            pass
        return ok, msg


def open_file(path: Path) -> None:
    try:
        if IS_WINDOWS:
            import os
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def elapsed_text(start: float) -> str:
    s = max(0, int(time.time() - start))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"
