"""Hava durumu görüntüsü (scope): çevrimdışı vektör harita üzerinde iz sembolleri ve veri blokları.

Projeksiyon: 39°K referanslı eşdikdörtgen (yerel ölçekte yön ve mesafe korunur);
ölçek "piksel / deniz mili" olarak tutulur, yakınlaştırma sürekli.

Katmanlar:
  "map"  — kara/göl, ızgara, meydan ve pistler, kısıtlı sahalar, kuş koridorları
           (yalnızca görünüm değiştiğinde yeniden çizilir)
  "dyn"  — rotalar, izler, hız vektörleri, veri blokları, çatışma çizgileri
           (her tikte yeniden çizilir)
"""
from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Optional

from avionics import airports as avair
from avionics import geo as avgeo

from .. import mapdata
from ..config import BIRD_ROUTES, ZONE_TITLES, ZONES, type_code
from ..ops import EMERG_TAG
from . import theme as T

COS0 = math.cos(math.radians(39.0))
LAT_LIM = (31.0, 46.5)
LON_LIM = (19.0, 49.0)
RANGE_LIM = (25.0, 1400.0)      # ekran genişliğinin kapsadığı NM


class Scope(tk.Canvas):
    def __init__(self, parent: tk.Misc, ops, *,
                 on_select: Callable[[Optional[str]], None],
                 on_cursor: Callable[[Optional[float], Optional[float]], None],
                 on_context: Callable[[str, int, int], None],
                 on_view: Callable[[], None]):
        super().__init__(parent, bg=T.SCOPE["sea"], highlightthickness=0, cursor="arrow")
        self.ops = ops
        self.on_select, self.on_cursor, self.on_context, self.on_view = on_select, on_cursor, on_context, on_view
        self.clat, self.clon = 38.9, 34.6
        self.scale = 1.6                 # px / NM
        self.layers = {"grid": True, "zones": True, "birds": True, "routes": True,
                       "history": True, "vectors": True, "labels": True}
        self.vector_min = 2
        self.filter = "all"
        self.selected: Optional[str] = None
        self._drag = None
        self._moved = False
        self._pick_cb: Optional[Callable[[float, float], None]] = None
        self._hit: list[tuple[str, float, float, tuple]] = []
        # Veri bloğu konumları (sembole göre ofset): operatörün sürükleyerek verdiği konum kalıcıdır;
        # otomatik konum bir sonraki çizimde tercih edilir (bloklar her çizimde yer değiştirmesin).
        self.label_offsets: dict[str, tuple[float, float]] = {}
        self._auto_off: dict[str, int] = {}          # iz → son seçilen aday konumun sırası
        self._lbl_drag: Optional[tuple[str, float, float, float, float]] = None
        self._size = (0, 0)
        self._fitted = False
        self.bind("<Configure>", self._on_configure)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion_drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._double)
        self.bind("<ButtonPress-3>", self._context)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self.on_cursor(None, None))
        self.bind("<MouseWheel>", lambda e: self.zoom_at(1.25 if e.delta > 0 else 0.8, e.x, e.y))
        self.bind("<Button-4>", lambda e: self.zoom_at(1.25, e.x, e.y))
        self.bind("<Button-5>", lambda e: self.zoom_at(0.8, e.x, e.y))

    # ------------------------------------------------------------ projeksiyon
    @property
    def wh(self) -> tuple[int, int]:
        return max(self.winfo_width(), 1), max(self.winfo_height(), 1)

    def ll2xy(self, lat: float, lon: float) -> tuple[float, float]:
        w, h = self.wh
        return (w / 2 + (lon - self.clon) * 60 * COS0 * self.scale,
                h / 2 - (lat - self.clat) * 60 * self.scale)

    def xy2ll(self, x: float, y: float) -> tuple[float, float]:
        w, h = self.wh
        return (self.clat - (y - h / 2) / (60 * self.scale),
                self.clon + (x - w / 2) / (60 * COS0 * self.scale))

    @property
    def range_nm(self) -> float:
        return self.wh[0] / self.scale

    def view_bbox(self) -> tuple[float, float, float, float]:
        w, h = self.wh
        la1, lo1 = self.xy2ll(0, h)
        la2, lo2 = self.xy2ll(w, 0)
        return lo1, la1, lo2, la2

    def fit_region(self) -> None:
        """Türkiye FIR'ını ekrana sığdırır."""
        w, h = self.wh
        self.clat, self.clon = 38.9, 34.6
        self.scale = min(w / (22.5 * 60 * COS0), h / (8.6 * 60))
        self.redraw()

    def center_on(self, lat: float, lon: float, range_nm: Optional[float] = None) -> None:
        self.clat, self.clon = lat, lon
        if range_nm:
            self.scale = self.wh[0] / range_nm
        self._clamp()
        self.redraw()

    def zoom_at(self, factor: float, x: float, y: float) -> None:
        lat, lon = self.xy2ll(x, y)
        w, _ = self.wh
        new = min(max(self.scale * factor, w / RANGE_LIM[1]), w / RANGE_LIM[0])
        if abs(new - self.scale) < 1e-9:
            return
        self.scale = new
        nx, ny = self.ll2xy(lat, lon)        # imleç altındaki nokta sabit kalsın
        self.clat, self.clon = self.xy2ll(self.wh[0] / 2 + nx - x, self.wh[1] / 2 + ny - y)
        self._clamp()
        self.redraw()

    def _clamp(self) -> None:
        self.clat = min(max(self.clat, LAT_LIM[0]), LAT_LIM[1])
        self.clon = min(max(self.clon, LON_LIM[0]), LON_LIM[1])

    # ------------------------------------------------------------ etkileşim
    def start_pick(self, cb: Callable[[float, float], None]) -> None:
        self._pick_cb = cb
        self.configure(cursor="crosshair")
        self.draw_dynamic()

    def cancel_pick(self) -> None:
        self._pick_cb = None
        self.configure(cursor="arrow")
        self.draw_dynamic()

    @property
    def picking(self) -> bool:
        return self._pick_cb is not None

    def _hit_test(self, x: float, y: float) -> Optional[str]:
        best, bd = None, 14.0
        top = self._label_at(x, y)
        if top:
            return top[0]
        for ident, tx, ty, box in self._hit:
            d = math.hypot(tx - x, ty - y)
            if d < bd:
                best, bd = ident, d
        return best

    def _press(self, e) -> None:
        self.focus_set()
        if self._pick_cb is not None:
            cb = self._pick_cb
            lat, lon = self.xy2ll(e.x, e.y)
            self.cancel_pick()
            cb(lat, lon)
            return
        self._drag = (e.x, e.y)
        self._moved = False
        hit = self._label_at(e.x, e.y)
        self._lbl_drag = None
        if hit:
            ident, tx, ty, box = hit
            self._lbl_drag = (ident, e.x, e.y, box[0] - tx, box[1] - ty)

    def _label_at(self, x: float, y: float):
        for ident, tx, ty, box in reversed(self._hit):        # üstte çizilen önce
            if box and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return ident, tx, ty, box
        return None

    def _motion_drag(self, e) -> None:
        if not self._drag:
            return
        dx, dy = e.x - self._drag[0], e.y - self._drag[1]
        if not self._moved and abs(dx) + abs(dy) < 4:
            return
        self._moved = True
        if self._lbl_drag:                  # veri bloğu taşınıyor (harita kaydırılmaz)
            ident, x0, y0, ox, oy = self._lbl_drag
            self.label_offsets[ident] = (ox + e.x - x0, oy + e.y - y0)
            self.draw_dynamic()
            return
        self.move("all", dx, dy)
        self.clat += dy / (60 * self.scale)
        self.clon -= dx / (60 * COS0 * self.scale)
        self._drag = (e.x, e.y)
        self._hit = [(i, x + dx, y + dy, (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) if b else None)
                     for i, x, y, b in self._hit]

    def _release(self, e) -> None:
        if self._drag and not self._moved:
            ident = self._hit_test(e.x, e.y)
            self.selected = ident
            self.on_select(ident)
            self.draw_dynamic()
        elif self._moved and not self._lbl_drag:
            self._clamp()
            self.redraw()
        self._drag = None
        self._lbl_drag = None

    def reset_labels(self) -> None:
        """Operatörün taşıdığı veri bloklarını otomatik yerleşime döndürür."""
        self.label_offsets.clear()
        self._auto_off.clear()
        self.draw_dynamic()

    def _double(self, e) -> None:
        ident = self._hit_test(e.x, e.y)
        f = self.ops.get(ident) if ident else None
        if f:
            self.center_on(f.lat, f.lon)

    def _context(self, e) -> None:
        ident = self._hit_test(e.x, e.y)
        if ident:
            self.selected = ident
            self.on_select(ident)
            self.draw_dynamic()
            self.on_context(ident, e.x_root, e.y_root)

    def _motion(self, e) -> None:
        self.on_cursor(*self.xy2ll(e.x, e.y))

    def _on_configure(self, _e) -> None:
        size = self.wh
        if size == self._size:
            return
        self._size = size
        if not self._fitted and size[0] > 200:
            self._fitted = True
            self.fit_region()
        else:
            self.redraw()

    # ------------------------------------------------------------ çizim
    def redraw(self) -> None:
        self.draw_static()
        self.draw_dynamic()
        self.on_view()

    def draw_static(self) -> None:
        self.delete("map")
        w, h = self.wh
        S = T.SCOPE
        self.create_rectangle(0, 0, w, h, fill=S["sea"], outline="", tags="map")
        lo1, la1, lo2, la2 = self.view_bbox()
        base = mapdata.load()

        def visible(p) -> bool:
            b = p.bbox
            return not (b[2] < lo1 or b[0] > lo2 or b[3] < la1 or b[1] > la2)

        k = 60 * self.scale
        kx = k * COS0
        cx, cy = w / 2, h / 2
        for p in base["land"]:
            if not visible(p):
                continue
            home = p.name == "TUR"
            pts = []
            for la, lo in zip(p.lats, p.lons):
                pts += (cx + (lo - self.clon) * kx, cy - (la - self.clat) * k)
            self.create_polygon(pts, fill=S["land_home"] if home else S["land"],
                                outline=S["border_home"] if home else S["border"], width=1, tags="map")
        for p in base["lakes"]:
            if not visible(p):
                continue
            pts = []
            for la, lo in zip(p.lats, p.lons):
                pts += (cx + (lo - self.clon) * kx, cy - (la - self.clat) * k)
            self.create_polygon(pts, fill=S["lake"], outline=S["border"], width=1, tags="map")

        if self.layers["grid"]:
            step = 0.5 if self.range_nm < 260 else 1.0
            lat = math.floor(la1 / step) * step
            while lat <= la2:
                _, y = self.ll2xy(lat, self.clon)
                self.create_line(0, y, w, y, fill=S["grid"], tags="map")
                self.create_text(4, y - 2, text=_fmt_deg(lat, "NS"), anchor="sw", fill=S["grid_text"],
                                 font=T.FONTS["mono_s"], tags="map")
                lat += step
            lon = math.floor(lo1 / step) * step
            while lon <= lo2:
                x, _ = self.ll2xy(self.clat, lon)
                self.create_line(x, 0, x, h, fill=S["grid"], tags="map")
                self.create_text(x + 3, 3, text=_fmt_deg(lon, "EW"), anchor="nw", fill=S["grid_text"],
                                 font=T.FONTS["mono_s"], tags="map")
                lon += step

        if self.layers["birds"]:
            for name, pts in BIRD_ROUTES:
                coords = []
                for la, lo in avgeo.densify(pts, 20.0):
                    coords += self.ll2xy(la, lo)
                self.create_line(*coords, fill=S["bird"], width=1, dash=(2, 4), tags="map")
                x, y = self.ll2xy(*pts[0])
                self.create_text(x + 6, y, text=name.upper(), anchor="w", fill=S["bird"],
                                 font=T.FONTS["mono_s"], tags="map")

        if self.layers["zones"]:
            for z in ZONES:
                x, y = self.ll2xy(z.lat, z.lon)
                r = z.radius_nm * self.scale
                active = z.is_active()
                if hasattr(z, "notam"):                     # NOTAM ile gelen saha
                    col = S.get("zone_notam", "#b58ad6") if active else S["zone_off"]
                else:
                    col = S["zone_on"] if active else S["zone_off"]
                self.create_oval(x - r, y - r, x + r, y + r, outline=col, width=1,
                                 dash=() if active else (4, 4), tags="map")
                if active:
                    self.create_oval(x - r + 3, y - r + 3, x + r - 3, y + r - 3, outline=col, width=1,
                                     dash=(1, 5), tags="map")
                fl = "SFC" if z.floor_ft == 0 else f"FL{z.floor_ft // 100:03d}"
                cl = "UNL" if z.ceiling_ft >= 99_999 else f"FL{z.ceiling_ft // 100:03d}"
                state = "" if active else "  PASİF"
                self.create_text(x, y - r - 3, text=f"{z.name}  {fl}-{cl}{state}", anchor="s", fill=col,
                                 font=T.FONTS["mono_s"], tags="map")
                if r > 40:
                    self.create_text(x, y - r + 12, text=ZONE_TITLES.get(z.name, z.kind).upper(), anchor="n",
                                     fill=col, font=T.FONTS["mono_s"], tags="map")

        nm_px = self.scale
        for ap in avair.AIRPORTS:
            x, y = self.ll2xy(ap.lat, ap.lon)
            if not (-30 <= x <= w + 30 and -30 <= y <= h + 30):
                continue
            drew_rwy = False
            if nm_px > 6:
                seen = set()
                for name, hdg, length in ap.runways:
                    key = round(hdg % 180)
                    if key in seen:
                        continue
                    seen.add(key)
                    half = length / 1852 / 2 * nm_px
                    a = math.radians(hdg + 5)       # manyetik → yaklaşık gerçek (Türkiye ~+5° D)
                    dx, dy = math.sin(a) * half, -math.cos(a) * half
                    off = 0.0
                    if name[-1:] in "LR" and len(ap.runways) > 2:
                        off = (1 if name.endswith("R") else -1) * 0.35 * nm_px
                    ox, oy = math.cos(a) * off, math.sin(a) * off
                    self.create_line(x - dx + ox, y - dy + oy, x + dx + ox, y + dy + oy, fill=S["runway"],
                                     width=2, tags="map")
                    drew_rwy = True
            if not drew_rwy:
                r = 3 if ap.longest_rwy_m >= 3000 else 2
                if ap.military:
                    self.create_rectangle(x - r, y - r, x + r, y + r, outline=S["airport"], tags="map")
                else:
                    self.create_oval(x - r, y - r, x + r, y + r, outline=S["airport"], tags="map")
            if self.range_nm < 700 or ap.longest_rwy_m >= 3500:
                self.create_text(x + 6, y + 5, text=ap.icao, anchor="nw", fill=S["airport_text"],
                                 font=T.FONTS["mono_s"], tags="map")
        self.tag_lower("map")

    def _visible_kind(self, kind: str) -> bool:
        return self.filter == "all" or self.filter == kind

    def draw_dynamic(self) -> None:
        self.delete("dyn")
        self._hit = []
        w, h = self.wh
        S = T.SCOPE
        ops = self.ops
        flights = ops.traffic()
        sel = self.selected

        if self.layers["routes"]:
            for f in flights:
                if f.ident == sel or not self._visible_kind(f.kind) or len(f.route) < 2:
                    continue
                coords = []
                for la, lo in avgeo.densify(f.route, 40.0):
                    coords += self.ll2xy(la, lo)
                self.create_line(*coords, fill=S["route"], width=1, tags="dyn")
        fsel = ops.get(sel) if sel else None
        if fsel and len(fsel.route) >= 2:
            coords = []
            for la, lo in avgeo.densify(fsel.route, 15.0):
                coords += self.ll2xy(la, lo)
            self.create_line(*coords, fill=S["route_sel"], width=1, tags="dyn")
            for i, (la, lo) in enumerate(fsel.route):
                x, y = self.ll2xy(la, lo)
                self.create_polygon(x, y - 4, x + 4, y + 3, x - 4, y + 3, outline=S["route_sel"], fill="",
                                    tags="dyn")
                if i in (0, len(fsel.route) - 1):
                    self.create_text(x, y + 6, text=fsel.origin if i == 0 else fsel.dest, anchor="n",
                                     fill=S["route_sel"], font=T.FONTS["mono_s"], tags="dyn")

        pos = {f.ident: self.ll2xy(f.lat, f.lon) for f in flights}
        for a in ops.advisories:
            if a.level == "PROXIMATE" or a.a not in pos or a.b not in pos:
                continue
            (x1, y1), (x2, y2) = pos[a.a], pos[a.b]
            col = T.LEVEL_COLORS.get(a.level, T.CAUTION)
            self.create_line(x1, y1, x2, y2, fill=col, width=1, dash=() if a.level in ("RA", "LOSS") else (5, 3),
                             tags="dyn")
            self.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 3,
                             text=f"{a.t_cpa_s:.0f}s {abs(a.vsep_cpa_ft):.0f}ft", anchor="s", fill=col,
                             font=T.FONTS["mono_s"], tags="dyn")

        tracks = []
        for f in flights:
            t = self._draw_track(f, pos[f.ident], f.ident == sel)
            if t is not None:
                tracks.append(t)
        self._layout_blocks(tracks, w, h)
        # Bloklar önem sırasının tersine çizilir: seçili ve uyarılı izlerin blokları en üstte kalır
        for t in sorted(tracks, key=lambda t: (t["rank"], t["ident"]), reverse=True):
            self._draw_block(t)

        self._draw_scale(w, h)
        if ops.est and not ops.is_live:
            self.create_text(12, 12, anchor="nw", fill=T.CAUTION, font=T.FONTS["small_b"], tags="dyn",
                             text="TAHMİNİ KONUM: tarife saatlerinden hesaplandı, gözetim verisi değildir")
        if self._pick_cb is not None:
            msg = "KONUM SEÇİMİ  —  haritada bir noktaya tıklayın   (Esc: iptal)"
            tid = self.create_text(w / 2, 14, text=msg, anchor="n", fill="#ffffff", font=T.FONTS["ui_b"], tags="dyn")
            x1, y1, x2, y2 = self.bbox(tid)
            r = self.create_rectangle(x1 - 10, y1 - 4, x2 + 10, y2 + 4, fill=T.PRIMARY, outline="", tags="dyn")
            self.tag_lower(r, tid)

    # Önem sırası: küçük olan önce yerleşir (en iyi yeri alır) ve en üstte çizilir
    _RANK = {"EMERG": 1, "RA": 1, "LOSS": 1, "MAYDAY_FUEL": 1, "TA": 2, "AIRSPACE": 2, "MINIMUM_FUEL": 2, "LOW_FUEL": 2}

    def _draw_track(self, f, xy, selected: bool) -> Optional[dict]:
        """İz sembolü, geçmiş noktaları ve hız vektörünü çizer; veri bloğu bilgisini döndürür (blok sonra yerleşir)."""
        x, y = xy
        w, h = self.wh
        if not (-60 <= x <= w + 60 and -60 <= y <= h + 60):
            return None
        ops = self.ops
        S = T.SCOPE
        st = ops.state(f.ident)
        live = getattr(f, "live", False)
        landed = (st and st.phase in ("LANDED", "GROUND")) or f.status in ("COMPLETED", "EMERGENCY_LANDED")
        coast = live and f.coasting
        estimated = getattr(st, "estimated", False)     # tarifeden hesaplanan konum: kesikli sembol
        shown = self._visible_kind(f.kind)
        level = ops.worst_level(f.ident)
        base = T.TRACK_COLORS.get(f.kind, S["label"])
        col = T.LEVEL_COLORS.get(level, base) if level else base
        if not shown or landed or coast:
            col = S["label_dim"] if shown else "#3c464e"

        if self.layers["history"] and shown:
            for i, (la, lo) in enumerate(ops.history.get(f.ident, [])[:-1]):
                hx, hy = self.ll2xy(la, lo)
                self.create_rectangle(hx - 1, hy - 1, hx + 1, hy + 1, fill=S["history"], outline="", tags="dyn")

        s = 4 if shown else 3
        self.create_rectangle(x - s, y - s, x + s, y + s, outline=col, width=1 if not selected else 2, tags="dyn",
                              dash=(2, 2) if coast or estimated else ())
        if f.kind == "military" and shown:
            self.create_line(x - s, y - s, x + s, y + s, fill=col, tags="dyn")
        if not shown:
            self._hit.append((f.ident, x, y, None))
            return None

        gs = st.gs_kt if st and st.gs_kt else f.speed
        trk = ops.ground_track(f) if st else f.heading
        if self.layers["vectors"] and not landed and not coast and gs:
            L = gs * self.vector_min / 60 * self.scale
            a = math.radians(trk)
            self.create_line(x, y, x + math.sin(a) * L, y - math.cos(a) * L, fill=col, tags="dyn")

        # Veri bloğu içeriği
        alt = st.alt if st else f.altitude
        afl = int(round(alt / 100))
        vs = st.vs_fpm if st else 0
        arrow = "↑" if vs > 300 else ("↓" if vs < -300 else " ")
        lines = []
        alert_txt = None
        if level and live and level in ("TA", "RA", "LOSS"):
            alert_txt = "STCA"                      # yer sistemi öngörüsü: hava aracının TCAS tavsiyesi bilinmez
        elif level == "EMERG":
            alert_txt = EMERG_TAG.get(f.emergency, "EMRG")
        elif level:
            adv = next((a for a in ops.advisories if a.level == level and f.ident in (a.a, a.b)), None)
            if adv and level in ("RA", "LOSS"):
                act = adv.action_a if adv.a == f.ident else adv.action_b
                sense = {"CLIMB": "CLB", "DESCEND": "DES"}.get((act or "").split(",")[0].strip(), "")
                alert_txt = f"RA {sense}".strip()
            else:
                alert_txt = {"TA": "TA", "MAYDAY_FUEL": "MAYDAY FUEL", "MINIMUM_FUEL": "MIN FUEL",
                             "LOW_FUEL": "LOW FUEL", "AIRSPACE": "SAHA"}.get(level, level)
        if self.layers["labels"] or selected or level:
            lines.append((f.ident, T.FONTS["mono_b"]))
            lines.append((f"{afl:03d}{arrow}{int(gs):>4d}", T.FONTS["mono"]))
            if coast:
                lines.append((f"CST {min(f.pos_age, 999):.0f}s", T.FONTS["mono"]))
            elif live and not f.plan:                   # planla eşleşmeyen iz: SSR kodu (Mod A)
                lines.append((f"A{f.squawk}" if f.squawk else f.icao, T.FONTS["mono"]))
            else:
                lines.append((f"{f.dest:<4}{type_code(f.model)}", T.FONTS["mono"]))
        else:
            lines.append((f.ident, T.FONTS["mono_s"]))
        lh = 12
        cw = self._char_w()
        bw = max(len(t) for t, _ in lines) * cw + 6
        bh = lh * len(lines) + (lh if alert_txt else 0)
        tcol = col if level else (S["select"] if selected else S["label"])
        if landed:
            tcol = S["label_dim"]
        rank = 0 if selected else (4 if landed else self._RANK.get(level or "", 3))
        return {"ident": f.ident, "x": x, "y": y, "bw": bw, "bh": bh, "lh": lh, "lines": lines, "alert": alert_txt,
                "level": level, "col": col, "tcol": tcol, "selected": selected, "rank": rank}

    def _draw_block(self, t: dict) -> None:
        S = T.SCOPE
        x, y, (bx, by, bx2, by2) = t["x"], t["y"], t["box"]
        cw, lh = self._char_w(), t["lh"]
        # Bağlantı (leader) çizgisi: sembolden bloğun en yakın noktasına
        cx, cy = min(max(x, bx), bx2), min(max(y, by), by2)
        if math.hypot(cx - x, cy - y) > 6:
            self.create_line(x, y, cx, cy, fill=t["col"] if t["selected"] else S["label_dim"], tags="dyn")
        ty = by
        if t["alert"]:
            acol = T.LEVEL_COLORS.get(t["level"], T.CAUTION)
            self.create_rectangle(bx, ty, bx + len(t["alert"]) * cw + 6, ty + lh, fill=acol, outline="", tags="dyn")
            self.create_text(bx + 3, ty, text=t["alert"], anchor="nw", fill="#000000", font=T.FONTS["mono_b"],
                             tags="dyn")
            ty += lh
        for text, font in t["lines"]:
            self.create_text(bx + 3, ty, text=text, anchor="nw", fill=t["tcol"], font=font, tags="dyn")
            ty += lh
        if t["selected"]:
            self.create_rectangle(bx - 1, by - 1, bx2 + 1, by2 + 1, outline=S["select"], tags="dyn")
        elif t["ident"] in self.label_offsets:        # elle taşınmış blok: ince çerçeve
            self.create_rectangle(bx - 1, by - 1, bx2 + 1, by2 + 1, outline=S["label_dim"], tags="dyn")
        self._hit.append((t["ident"], x, y, t["box"]))

    _cw = 0

    def _char_w(self) -> int:
        if not Scope._cw:
            import tkinter.font as tkfont
            Scope._cw = max(tkfont.Font(font=T.FONTS["mono_b"]).measure("0"), 6)
        return Scope._cw

    # ------------------------------------------------------------ veri bloğu yerleşimi
    def _layout_blocks(self, tracks: list[dict], w: int, h: int) -> None:
        """Veri bloklarını çakışmayacak yerlere koyar (QC A-2).

        Önem sırasıyla (seçili, RA/ayrım kaybı, TA ve diğer uyarılar, diğerleri, inmiş) her blok için sembolün
        çevresindeki 40 aday konum (8 yön × 5 uzaklık) denenir. Bedel: yerleşmiş bloklarla, diğer iz sembolleriyle
        ve harita yazılarıyla (saha, meydan, göç koridoru adları) örtüşen alan ve ekran dışında kalan kısım;
        uzak konumlar ve konum değiştirmek küçük bir ek bedel taşır (bloklar her çizimde yer değiştirmesin).
        Operatörün sürükleyerek taşıdığı blok olduğu yerde kalır ve diğerleri onu engel sayar."""
        statics = []
        for item in self.find_withtag("map"):
            if self.type(item) == "text":
                b = self.bbox(item)
                if b:
                    statics.append(b)
        syms = [(t["x"] - 6, t["y"] - 6, t["x"] + 6, t["y"] + 6, t["ident"]) for t in tracks]
        placed: list[tuple] = []
        keep: dict[str, tuple[float, float]] = {}
        for t in sorted(tracks, key=lambda t: (t["rank"], t["ident"])):
            ident = t["ident"]
            if ident in self.label_offsets:
                dx, dy = self.label_offsets[ident]
            else:
                k = self._best_offset(t, placed, syms, statics, w, h, self._auto_off.get(ident))
                dx, dy, _pen = self._candidates(t["bw"], t["bh"])[k]
                keep[ident] = k
            bx, by = t["x"] + dx, t["y"] + dy
            t["box"] = (bx, by, bx + t["bw"], by + t["bh"])
            placed.append(t["box"])
        self._auto_off = keep

    @staticmethod
    def _candidates(bw: float, bh: float) -> list[tuple[float, float, float]]:
        """(dx, dy, ek bedel). İlk aday sağ üst (alışılmış veri bloğu yeri)."""
        out = []
        for ring, d in enumerate((12, 34, 62, 95, 130)):
            k = d * 0.5
            dirs = [(d, -bh - k), (d, k), (-bw - d, -bh - k), (-bw - d, k),
                    (d + 4, -bh / 2), (-bw - d - 4, -bh / 2), (-bw / 2, -bh - d - 4), (-bw / 2, d + 4)]
            for i, (dx, dy) in enumerate(dirs):
                out.append((dx, dy, ring * 160 + i * 3))
        return out

    @staticmethod
    def _best_offset(t: dict, placed, syms, statics, w: int, h: int, prev: Optional[int]) -> int:
        """En düşük bedelli aday konumun sırası (Scope._candidates)."""
        x, y, bw, bh, me = t["x"], t["y"], t["bw"], t["bh"], t["ident"]
        reach = bw + bh + 90
        near_p = [p for p in placed if abs(p[0] - x) < reach + 60 and abs(p[1] - y) < reach]
        near_s = [s for s in syms if s[4] != me and abs(s[0] - x) < reach and abs(s[1] - y) < reach]
        near_t = [s for s in statics if abs(s[0] - x) < reach + 120 and abs(s[1] - y) < reach]

        def overlap(bx, by) -> float:
            x1, y1, x2, y2 = bx - 2, by - 1, bx + bw + 2, by + bh + 1
            c = 0.0
            for p in near_p:
                ox, oy = min(x2, p[2]) - max(x1, p[0]), min(y2, p[3]) - max(y1, p[1])
                if ox > 0 and oy > 0:
                    c += 4 * ox * oy + 1500      # başka blokla örtüşme: en uzak halkadan bile pahalı
            for p in near_s:
                ox, oy = min(x2, p[2]) - max(x1, p[0]), min(y2, p[3]) - max(y1, p[1])
                if ox > 0 and oy > 0:
                    c += 3 * ox * oy + 700
            for p in near_t:
                ox, oy = min(x2, p[2]) - max(x1, p[0]), min(y2, p[3]) - max(y1, p[1])
                if ox > 0 and oy > 0:
                    c += ox * oy + 40
            out = max(0, -x1) + max(0, x2 - w) + max(0, -y1) + max(0, y2 - h)
            return c + out * bh * 2

        SWITCH = 40.0                       # konum değiştirmenin bedeli (titremeyi önler)
        cands = Scope._candidates(bw, bh)
        best, best_cost = 0, float("inf")
        if prev is not None and 0 <= prev < len(cands):
            dx, dy, pen = cands[prev]
            best, best_cost = prev, overlap(x + dx, y + dy) + pen - SWITCH
        for k, (dx, dy, pen) in enumerate(cands):
            if best_cost <= pen:            # adaylar ek bedele göre sıralı: daha iyisi kalmadı
                break
            c = overlap(x + dx, y + dy) + pen
            if c < best_cost:
                best, best_cost = k, c
        return best

    def _draw_scale(self, w, h) -> None:
        S = T.SCOPE
        target = 140 / self.scale
        nice = next((n for n in (5, 10, 20, 25, 50, 100, 200, 250, 500) if n >= target * 0.6), 500)
        L = nice * self.scale
        x0, y0 = 14, h - 16
        self.create_line(x0, y0, x0 + L, y0, fill=S["scale"], tags="dyn")
        for i in range(5):
            xx = x0 + L * i / 4
            self.create_line(xx, y0, xx, y0 - (6 if i in (0, 4) else 3), fill=S["scale"], tags="dyn")
        self.create_text(x0, y0 - 8, text="0", anchor="s", fill=S["scale"], font=T.FONTS["mono_s"], tags="dyn")
        self.create_text(x0 + L, y0 - 8, text=f"{nice} NM", anchor="s", fill=S["scale"], font=T.FONTS["mono_s"],
                         tags="dyn")


def _fmt_deg(v: float, hemi: str) -> str:
    h = hemi[0] if v >= 0 else hemi[1]
    d = abs(v)
    return f"{int(d)}°{int(round((d % 1) * 60)):02d}′{h}" if d % 1 else f"{int(d)}°{h}"
