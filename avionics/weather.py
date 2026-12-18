"""METAR çözümleme, uçuş kategorisi ve pist rüzgar bileşenleri.

Kaynak: WMO No. 306 FM-15 METAR kodu, ICAO Annex 3.
Canlı veri: aviationweather.gov Data API (ücretsiz, anahtarsız).

Örnek:
    >>> m = parse_metar("LTFM 181350Z 03012G25KT 9999 FEW030 BKN045 12/04 Q1018 NOSIG")
    >>> m.wind_dir, m.wind_kt, m.gust_kt, m.category
    (30, 12, 25, 'VFR')
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Optional

from .geo import wind_components

SM_M = 1609.344

WX_CODES = {
    "RA": "yağmur", "SN": "kar", "DZ": "çisenti", "GR": "dolu", "GS": "küçük dolu",
    "TS": "oraj", "FG": "sis", "BR": "pus", "HZ": "kuru pus", "FU": "duman",
    "SA": "kum", "DU": "toz", "SH": "sağanak", "FZ": "donan", "SQ": "bora",
    "FC": "hortum", "SS": "kum fırtınası", "DS": "toz fırtınası", "PL": "buz taneleri",
    "VC": "civarda", "MI": "sığ", "BC": "kümeler halinde", "BL": "savrulan", "DR": "sürüklenen",
    "UP": "bilinmeyen yağış", "IC": "buz kristalleri", "VA": "volkanik kül",
}


@dataclass
class Metar:
    raw: str
    station: str = ""
    time: str = ""
    wind_dir: Optional[int] = None      # None = VRB
    wind_kt: int = 0
    gust_kt: Optional[int] = None
    wind_var: Optional[tuple[int, int]] = None
    visibility_m: int = 9999
    cavok: bool = False
    weather: list = field(default_factory=list)
    clouds: list = field(default_factory=list)   # [(kapsam, taban_ft, tip)]
    vertical_vis_ft: Optional[int] = None
    temp_c: Optional[int] = None
    dew_c: Optional[int] = None
    qnh_hpa: Optional[float] = None
    trend: str = ""

    @property
    def ceiling_ft(self) -> Optional[int]:
        """Tavan: en alçak BKN/OVC tabanı veya dikey görüş."""
        bases = [b for cov, b, _ in self.clouds if cov in ("BKN", "OVC")]
        if self.vertical_vis_ft is not None:
            bases.append(self.vertical_vis_ft)
        return min(bases) if bases else None

    @property
    def category(self) -> str:
        """FAA uçuş kategorisi: VFR / MVFR / IFR / LIFR."""
        ceil = self.ceiling_ft if self.ceiling_ft is not None else 99_999
        vis_sm = self.visibility_m / SM_M
        if ceil < 500 or vis_sm < 1:
            return "LIFR"
        if ceil < 1000 or vis_sm < 3:
            return "IFR"
        if ceil <= 3000 or vis_sm <= 5:
            return "MVFR"
        return "VFR"

    @property
    def has_hazard(self) -> list[str]:
        out = []
        for w in self.weather:
            if "TS" in w:
                out.append("Oraj (TS) — rüzgar kesmesi / dolu riski")
            if "FZ" in w:
                out.append("Donan yağış — buzlanma riski")
            if "GR" in w or "GS" in w:
                out.append("Dolu")
            if "VA" in w:
                out.append("Volkanik kül — motor riski, uçuşa kapalı")
            if "FG" in w:
                out.append("Sis — düşük görüş prosedürleri (LVP)")
        if any(t == "CB" for _, _, t in self.clouds):
            out.append("Cumulonimbus (CB) bulutu")
        if self.temp_c is not None and self.dew_c is not None and self.temp_c - self.dew_c <= 2 and self.temp_c <= 3:
            out.append("Sıcaklık/çiy noktası yakın ve soğuk — buzlanma/sis olasılığı")
        if self.gust_kt and self.gust_kt - self.wind_kt >= 15:
            out.append(f"Sert hamle ({self.gust_kt} kt) — rüzgar kesmesi dikkat")
        return out

    def describe(self) -> str:
        parts = [f"{self.station} {self.time}"]
        if self.wind_dir is None and self.wind_kt:
            parts.append(f"Rüzgar değişken {self.wind_kt} kt")
        elif self.wind_kt == 0:
            parts.append("Rüzgar sakin")
        else:
            parts.append(f"Rüzgar {self.wind_dir:03d}° {self.wind_kt} kt" + (f" hamle {self.gust_kt} kt" if self.gust_kt else ""))
        parts.append("CAVOK" if self.cavok else f"Görüş {self.visibility_m if self.visibility_m < 9999 else '10 km+'} m")
        if self.weather:
            parts.append("Hadise: " + ", ".join(decode_wx(w) for w in self.weather))
        if self.clouds:
            parts.append("Bulut: " + ", ".join(f"{c} {b} ft{(' ' + t) if t else ''}" for c, b, t in self.clouds))
        if self.temp_c is not None:
            parts.append(f"Sıcaklık {self.temp_c}°C / Çiy {self.dew_c}°C")
        if self.qnh_hpa:
            parts.append(f"QNH {self.qnh_hpa:.0f} hPa")
        parts.append(f"Kategori: {self.category}")
        return " · ".join(parts)


def decode_wx(code: str) -> str:
    inten = ""
    if code.startswith("+"):
        inten, code = "kuvvetli ", code[1:]
    elif code.startswith("-"):
        inten, code = "hafif ", code[1:]
    words = [WX_CODES.get(code[i:i + 2], code[i:i + 2]) for i in range(0, len(code), 2)]
    return inten + " ".join(words)


_WIND = re.compile(r"^(VRB|\d{3})(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)$")
_VAR = re.compile(r"^(\d{3})V(\d{3})$")
_CLOUD = re.compile(r"^(FEW|SCT|BKN|OVC)(\d{3})(CB|TCU)?$")
_VV = re.compile(r"^VV(\d{3}|///)$")
_TEMP = re.compile(r"^(M?\d{2})/(M?\d{2})?$")
_QNH = re.compile(r"^([QA])(\d{4})$")
_WX = re.compile(r"^(\+|-|VC)?(MI|BC|PR|DR|BL|SH|TS|FZ)?(DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PO|SQ|FC|SS|DS)+$")


def _t(s: str) -> int:
    return -int(s[1:]) if s.startswith("M") else int(s)


def parse_metar(raw: str) -> Metar:
    tokens = raw.strip().split()
    m = Metar(raw=raw.strip())
    if tokens and tokens[0] in ("METAR", "SPECI"):
        tokens = tokens[1:]
    if tokens:
        m.station = tokens.pop(0)
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("NOSIG", "BECMG", "TEMPO"):
            m.trend = " ".join(tokens[i:])
            break
        if tok.startswith("RMK"):
            break
        if re.fullmatch(r"\d{6}Z", tok):
            m.time = tok
        elif tok in ("AUTO", "COR"):
            pass
        elif (w := _WIND.match(tok)):
            spd = int(w.group(2))
            gst = int(w.group(3)) if w.group(3) else None
            if w.group(4) == "MPS":
                spd = round(spd * 1.944)
                gst = round(gst * 1.944) if gst else None
            m.wind_dir = None if w.group(1) == "VRB" else int(w.group(1))
            m.wind_kt, m.gust_kt = spd, gst
        elif (v := _VAR.match(tok)):
            m.wind_var = (int(v.group(1)), int(v.group(2)))
        elif tok == "CAVOK":
            m.cavok = True
            m.visibility_m = 9999
        elif re.fullmatch(r"\d{4}", tok) and not m.time == tok:
            m.visibility_m = int(tok)
        elif (sm := re.fullmatch(r"(M|P)?(\d+)(?:/(\d+))?SM", tok)):
            val = int(sm.group(2)) / int(sm.group(3)) if sm.group(3) else float(sm.group(2))
            # "1 1/2SM" gibi iki parçalı yazımda önceki tam sayıyı ekle
            if sm.group(3) and i > 0 and re.fullmatch(r"\d", tokens[i - 1]):
                val += int(tokens[i - 1])
            m.visibility_m = min(9999, int(val * SM_M))
        elif (c := _CLOUD.match(tok)):
            m.clouds.append((c.group(1), int(c.group(2)) * 100, c.group(3) or ""))
        elif (vv := _VV.match(tok)):
            m.vertical_vis_ft = 0 if vv.group(1) == "///" else int(vv.group(1)) * 100
        elif tok in ("NSC", "SKC", "CLR", "NCD"):
            pass
        elif (t := _TEMP.match(tok)):
            m.temp_c = _t(t.group(1))
            m.dew_c = _t(t.group(2)) if t.group(2) else None
        elif (q := _QNH.match(tok)):
            m.qnh_hpa = float(q.group(2)) if q.group(1) == "Q" else round(int(q.group(2)) / 100 * 33.8639, 1)
        elif _WX.match(tok):
            m.weather.append(tok)
        i += 1
    return m


@dataclass
class RunwayWind:
    runway: str
    heading: float
    headwind: float
    crosswind: float
    gust_crosswind: float
    within_limit: bool


def runway_winds(metar: Metar, runways: list[tuple[str, float]], max_xwind_kt: float = 33.0,
                 max_tailwind_kt: float = 10.0) -> list[RunwayWind]:
    """Her pist için karşı/yan rüzgar bileşenleri. En iyi pist ilk sırada.

    max_xwind varsayılanı 33 kt: A320/B737 gösterilmiş (demonstrated) yan rüzgar
    değerine yakın. Hafif uçaklar için ~15 kt kullanın."""
    out = []
    for name, hdg in runways:
        if metar.wind_dir is None:          # değişken: en kötü durumu varsay
            hw, xw = -metar.wind_kt * 0.0, float(metar.wind_kt)
        else:
            hw, xw = wind_components(metar.wind_dir, metar.wind_kt, hdg)
        g = metar.gust_kt or metar.wind_kt
        gxw = abs(xw) * (g / metar.wind_kt) if metar.wind_kt else 0.0
        ok = gxw <= max_xwind_kt and -hw <= max_tailwind_kt
        out.append(RunwayWind(name, hdg, round(hw, 1), round(xw, 1), round(gxw, 1), ok))
    out.sort(key=lambda r: (not r.within_limit, -r.headwind, abs(r.crosswind)))
    return out


def density_altitude_ft(elev_ft: float, qnh_hpa: float, oat_c: float) -> float:
    """Yoğunluk irtifası: sıcak ve yüksek meydanlarda (ör. Erzurum 5763 ft) kalkış performansını düşürür."""
    pa = elev_ft + (1013.25 - qnh_hpa) * 27.0
    isa = 15.0 - 2.0 * pa / 1000.0
    return pa + 120.0 * (oat_c - isa)


def fetch_metar(icao: str, timeout: float = 5.0) -> Optional[str]:
    """aviationweather.gov'dan ham METAR çeker. Ağ yoksa None."""
    url = f"https://aviationweather.gov/api/data/metar?ids={icao.upper()}&format=json"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "GOKVATAN-EFB/4.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8") or "[]")
        if data:
            return data[0].get("rawOb")
    except Exception:
        return None
    return None
