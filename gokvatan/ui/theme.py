"""Ortak görsel dil: koyu gri operasyon konsolu teması (ttk), yazı tipleri ve yardımcı bileşenler.

Tüm pencereler bu modülü kullanır; renk ve yazı tipi tek yerden yönetilir.
"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable, Optional

# ----------------------------------------------------------------- renkler
BG = "#1f2225"          # pencere zemini
PANEL = "#26292d"       # panel / başlık şeridi
RAISED = "#2e3236"      # buton
RAISED_HI = "#383d42"
FIELD = "#15181a"       # giriş alanı, tablo
BORDER = "#3a3f45"
TEXT = "#d5d9dc"
MUTED = "#8b939b"
DIM = "#5f676e"
SELECT = "#34587f"
PRIMARY = "#2f5f8f"
PRIMARY_HI = "#3a6ea3"
DANGER = "#7d2f2f"
DANGER_HI = "#923838"

OK = "#62b36f"
CAUTION = "#e0a83a"
WARNING = "#e05050"
INFO = "#7fa7cf"

LEVEL_COLORS = {
    "LOSS": WARNING, "RA": WARNING, "MAYDAY_FUEL": WARNING, "EMERG": WARNING, "FEED": WARNING,
    "TA": CAUTION, "MINIMUM_FUEL": CAUTION, "AIRSPACE": CAUTION, "NOTAM": CAUTION, "SCHED": CAUTION,
    "LOW_FUEL": "#cfc06a", "PROXIMATE": "#cfc06a", "LOW": "#cfc06a",
    "NORMAL": TEXT,
}

# Haritalar
SCOPE = {
    "sea": "#0d1317", "land": "#171c20", "land_home": "#1b2226", "border": "#323c44",
    "border_home": "#4a5762", "lake": "#0d1317", "grid": "#18222a", "grid_text": "#46525c",
    "airport": "#74818c", "airport_text": "#808c96", "runway": "#a3adb6",
    "zone_on": "#b48a3c", "zone_off": "#4b555d", "zone_notam": "#a97fcf", "bird": "#4a6b4e",
    "route": "#2c3944", "route_sel": "#5c8fc4", "history": "#6f7a84",
    "label": "#c9d0d6", "label_dim": "#7f8a93", "select": "#e8edf1", "scale": "#7d8891",
}

TRACK_COLORS = {
    "passenger": "#d7dde2",
    "cargo": "#d2b77a",
    "military": "#86b4e3",
    "civil": "#9ccc98",
}

# ----------------------------------------------------------------- yazı tipleri
FONTS: dict[str, tuple] = {}


def _pick(root: tk.Misc, *names: str) -> str:
    fams = {f.lower(): f for f in tkfont.families(root)}
    for n in names:
        if n.lower() in fams:
            return fams[n.lower()]
    return names[-1]


def setup(root: tk.Misc) -> None:
    """Kök pencere oluşturulduktan hemen sonra bir kez çağrılır."""
    if FONTS:
        _style(root)
        return
    ui = _pick(root, "Segoe UI", "Noto Sans", "DejaVu Sans", "Helvetica")
    mono = _pick(root, "Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Liberation Mono", "Courier")
    small = 8 if sys.platform.startswith("win") else 8
    FONTS.update({
        "ui": (ui, 9), "ui_b": (ui, 9, "bold"), "small": (ui, small), "small_b": (ui, small, "bold"),
        "title": (ui, 11, "bold"), "big": (ui, 14, "bold"),
        "mono": (mono, 9), "mono_b": (mono, 9, "bold"), "mono_s": (mono, 8), "mono_l": (mono, 11, "bold"),
    })
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=ui, size=9)
        except tk.TclError:
            pass
    try:
        tkfont.nametofont("TkFixedFont").configure(family=mono, size=9)
    except tk.TclError:
        pass
    root.option_add("*Menu.background", PANEL)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.activeBackground", SELECT)
    root.option_add("*Menu.activeForeground", "#ffffff")
    root.option_add("*Menu.relief", "flat")
    root.option_add("*Menu.borderWidth", 1)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    root.option_add("*TCombobox*Listbox.font", FONTS["ui"])
    _style(root)


def _style(root: tk.Misc) -> None:
    s = ttk.Style(root)
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass
    f = FONTS
    s.configure(".", background=BG, foreground=TEXT, fieldbackground=FIELD, bordercolor=BORDER,
                lightcolor=BORDER, darkcolor=BORDER, troughcolor=FIELD, focuscolor=SELECT,
                selectbackground=SELECT, selectforeground="#ffffff", insertcolor=TEXT, font=f["ui"])
    s.configure("TFrame", background=BG)
    s.configure("Panel.TFrame", background=PANEL)
    s.configure("Field.TFrame", background=FIELD)
    s.configure("TLabel", background=BG, foreground=TEXT)
    s.configure("Panel.TLabel", background=PANEL)
    s.configure("Muted.TLabel", foreground=MUTED)
    s.configure("Caution.TLabel", foreground=CAUTION)
    s.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
    s.configure("Section.TLabel", foreground=MUTED, font=f["small_b"])
    s.configure("PanelSection.TLabel", background=PANEL, foreground=MUTED, font=f["small_b"])
    s.configure("Title.TLabel", font=f["title"])
    s.configure("PanelTitle.TLabel", background=PANEL, font=f["title"])
    s.configure("Value.TLabel", font=f["mono"])
    s.configure("PanelValue.TLabel", background=PANEL, font=f["mono"])
    s.configure("Status.TLabel", background=PANEL, foreground=MUTED, font=f["small"], padding=(8, 2))
    s.configure("StatusOk.TLabel", background=PANEL, foreground=OK, font=f["small"], padding=(8, 2))
    s.configure("StatusWarn.TLabel", background=PANEL, foreground=CAUTION, font=f["small"], padding=(8, 2))
    s.configure("StatusBad.TLabel", background=PANEL, foreground=WARNING, font=f["small"], padding=(8, 2))
    s.configure("Clock.TLabel", background=PANEL, foreground=TEXT, font=f["mono_b"])

    s.configure("TButton", background=RAISED, foreground=TEXT, bordercolor=BORDER, lightcolor=RAISED,
                darkcolor=RAISED, padding=(10, 3), relief="flat", focusthickness=0)
    s.map("TButton", background=[("disabled", BG), ("pressed", SELECT), ("active", RAISED_HI)],
          foreground=[("disabled", DIM)])
    s.configure("Primary.TButton", background=PRIMARY, lightcolor=PRIMARY, darkcolor=PRIMARY,
                foreground="#ffffff", bordercolor=PRIMARY)
    s.map("Primary.TButton", background=[("disabled", BG), ("active", PRIMARY_HI)])
    s.configure("Danger.TButton", background=DANGER, lightcolor=DANGER, darkcolor=DANGER,
                foreground="#ffffff", bordercolor=DANGER)
    s.map("Danger.TButton", background=[("disabled", BG), ("active", DANGER_HI)])
    s.configure("Tool.TButton", background=PANEL, lightcolor=PANEL, darkcolor=PANEL, bordercolor=PANEL,
                padding=(8, 2), width=0)
    s.map("Tool.TButton", background=[("active", RAISED_HI)])

    for name, bg in (("Tool", PANEL), ("", BG)):
        style = f"{name}.TCheckbutton" if name else "TCheckbutton"
        s.configure(style, background=bg, foreground=TEXT, indicatorbackground=FIELD,
                    indicatorforeground=TEXT, padding=(4, 1))
        s.map(style, background=[("active", bg)], indicatorbackground=[("selected", PRIMARY)])
        style = f"{name}.TRadiobutton" if name else "TRadiobutton"
        s.configure(style, background=bg, foreground=TEXT, indicatorbackground=FIELD, padding=(4, 1))
        s.map(style, background=[("active", bg)], indicatorbackground=[("selected", PRIMARY)])
    # Segmentli filtre düğmeleri
    s.configure("Seg.Toolbutton", background=RAISED, foreground=MUTED, bordercolor=BORDER,
                lightcolor=RAISED, darkcolor=RAISED, padding=(10, 2), font=f["ui"], width=0)
    s.map("Seg.Toolbutton", background=[("selected", SELECT), ("active", RAISED_HI)],
          foreground=[("selected", "#ffffff"), ("active", TEXT)])

    s.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, bordercolor=BORDER, lightcolor=FIELD,
                darkcolor=FIELD, padding=(4, 2), insertcolor=TEXT)
    s.map("TEntry", bordercolor=[("focus", PRIMARY_HI)], fieldbackground=[("readonly", BG)])
    s.configure("TCombobox", fieldbackground=FIELD, foreground=TEXT, background=RAISED, bordercolor=BORDER,
                lightcolor=FIELD, darkcolor=FIELD, arrowcolor=MUTED, padding=(4, 2))
    s.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
          bordercolor=[("focus", PRIMARY_HI)], selectbackground=[("readonly", FIELD)],
          selectforeground=[("readonly", TEXT)])
    s.configure("TSpinbox", fieldbackground=FIELD, foreground=TEXT, background=RAISED, arrowcolor=MUTED)

    s.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT, rowheight=21,
                bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD, font=f["mono"])
    s.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", "#ffffff")])
    s.configure("Treeview.Heading", background=PANEL, foreground=MUTED, bordercolor=BORDER,
                lightcolor=PANEL, darkcolor=PANEL, relief="flat", font=f["small_b"], padding=(4, 3))
    s.map("Treeview.Heading", background=[("active", RAISED)])
    s.configure("Ui.Treeview", font=f["ui"])

    s.configure("TNotebook", background=BG, bordercolor=BORDER, tabmargins=(0, 0, 0, 0))
    s.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, bordercolor=BORDER,
                lightcolor=PANEL, padding=(12, 4), font=f["ui"])
    s.map("TNotebook.Tab", background=[("selected", BG)], foreground=[("selected", TEXT)],
          lightcolor=[("selected", PRIMARY_HI)])
    s.configure("TLabelframe", background=BG, bordercolor=BORDER, lightcolor=BG, darkcolor=BG)
    s.configure("TLabelframe.Label", background=BG, foreground=MUTED, font=f["small_b"])
    s.configure("TSeparator", background=BORDER)
    s.configure("TPanedwindow", background=BORDER)
    s.configure("Sash", sashthickness=4, gripcount=0, background=BORDER)
    for orient in ("Vertical", "Horizontal"):
        s.configure(f"{orient}.TScrollbar", background=RAISED, troughcolor=BG, bordercolor=BG,
                    lightcolor=RAISED, darkcolor=RAISED, arrowcolor=MUTED, gripcount=0)
        s.map(f"{orient}.TScrollbar", background=[("active", RAISED_HI)])
    s.configure("TProgressbar", background=PRIMARY, troughcolor=FIELD, bordercolor=BORDER)


# ----------------------------------------------------------------- bileşenler
def section(parent: tk.Misc, text: str, panel: bool = False) -> ttk.Frame:
    """Küçük, büyük harfli bölüm başlığı + ince çizgi."""
    fr = ttk.Frame(parent, style="Panel.TFrame" if panel else "TFrame")
    ttk.Label(fr, text=text.upper(), style="PanelSection.TLabel" if panel else "Section.TLabel").pack(side="left")
    ttk.Separator(fr, orient="horizontal").pack(side="left", fill="x", expand=True, padx=(8, 0), pady=(2, 0))
    return fr


def text_box(parent: tk.Misc, height: int = 10, wrap: str = "word") -> tk.Text:
    t = tk.Text(parent, height=height, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat",
                highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER,
                font=FONTS["mono"], wrap=wrap, padx=8, pady=6, selectbackground=SELECT)
    t.tag_configure("h", foreground="#ffffff", font=FONTS["mono_b"])
    t.tag_configure("ok", foreground=OK)
    t.tag_configure("warn", foreground=CAUTION)
    t.tag_configure("bad", foreground=WARNING)
    t.tag_configure("muted", foreground=MUTED)
    return t


def write_lines(t: tk.Text, lines: list) -> None:
    t.configure(state="normal")
    t.delete("1.0", "end")
    for item in lines:
        text, tag = item if isinstance(item, tuple) else (item, "")
        t.insert("end", text + "\n", tag)
    t.configure(state="disabled")


def tree(parent: tk.Misc, columns: list[tuple[str, str, int, str]], height: int = 10,
         ui_font: bool = False) -> ttk.Treeview:
    """columns: (anahtar, başlık, genişlik, hizalama 'w'|'e'|'center')."""
    holder = ttk.Frame(parent)
    tv = ttk.Treeview(holder, columns=[c[0] for c in columns], show="headings", height=height,
                      style="Ui.Treeview" if ui_font else "Treeview", selectmode="browse")
    for key, title, width, anchor in columns:
        tv.heading(key, text=title, anchor=anchor)
        tv.column(key, width=width, minwidth=30, anchor=anchor, stretch=anchor == "w")
    sb = ttk.Scrollbar(holder, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    for level, col in LEVEL_COLORS.items():
        tv.tag_configure(level, foreground=col)
    tv.tag_configure("dim", foreground=DIM)
    tv.tag_configure("bold", font=FONTS["mono_b"])
    tv.holder = holder  # type: ignore[attr-defined]
    return tv


def center(win: tk.Toplevel, parent: Optional[tk.Misc] = None) -> None:
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    if parent is not None and parent.winfo_ismapped():
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
    else:
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 3
    win.geometry(f"+{max(0, x)}+{max(0, y)}")


class Dialog(tk.Toplevel):
    """Standart iletişim penceresi: üst başlık şeridi, gövde, sağ altta düğme çubuğu."""

    def __init__(self, parent: tk.Misc, title: str, subtitle: str = "", size: Optional[str] = None,
                 modal: bool = False, resizable: bool = True):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.configure(bg=BG)
        self.resizable(resizable, resizable)
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass
        head = ttk.Frame(self, style="Panel.TFrame", padding=(14, 9))
        head.pack(fill="x")
        ttk.Label(head, text=title, style="PanelTitle.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(head, text=subtitle, style="PanelMuted.TLabel", wraplength=720,
                      justify="left").pack(anchor="w", pady=(1, 0))
        tk.Frame(self, height=1, bg=BORDER).pack(fill="x")
        self.body = ttk.Frame(self, padding=(14, 12))
        self.body.pack(fill="both", expand=True)
        tk.Frame(self, height=1, bg=BORDER).pack(fill="x")
        self.buttons = ttk.Frame(self, style="Panel.TFrame", padding=(14, 8))
        self.buttons.pack(fill="x")
        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._modal = modal
        self._size = size

    def add_button(self, text: str, command: Callable, kind: str = "", side: str = "right") -> ttk.Button:
        style = {"primary": "Primary.TButton", "danger": "Danger.TButton"}.get(kind, "TButton")
        b = ttk.Button(self.buttons, text=text, command=command, style=style)
        b.pack(side=side, padx=(6, 0) if side == "right" else (0, 6))
        return b

    def show(self) -> None:
        if self._size:
            self.geometry(self._size)
        center(self, self.master)
        self.deiconify()
        self.lift()
        self.focus_force()
        if self._modal:
            try:
                self.grab_set()
            except tk.TclError:
                pass

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


def form_grid(parent: tk.Misc, rows: list[tuple[str, tk.Widget]], start_row: int = 0, col: int = 0,
              label_width: int = 0) -> None:
    for i, (label, widget) in enumerate(rows):
        ttk.Label(parent, text=label, style="Muted.TLabel", width=label_width or None).grid(
            row=start_row + i, column=col, sticky="w", padx=(0, 10), pady=3)
        widget.grid(row=start_row + i, column=col + 1, sticky="ew", pady=3)


def dms(value: float, hemi: str) -> str:
    h = hemi[0] if value >= 0 else hemi[1]
    v = abs(value)
    d = int(v)
    m = (v - d) * 60
    return f"{d:0{2 if hemi == 'NS' else 3}d}°{m:04.1f}′{h}"


def export_tree(tv: ttk.Treeview, parent: tk.Misc, default_name: str, on_done: Optional[Callable] = None) -> None:
    """Tablodaki görünen satırları CSV olarak kaydeder (Excel uyumlu)."""
    import csv
    from tkinter import filedialog
    path = filedialog.asksaveasfilename(parent=parent, title="CSV olarak dışa aktar", defaultextension=".csv",
                                        initialfile=default_name, filetypes=[("CSV", "*.csv")])
    if not path:
        return
    cols = tv["columns"]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([tv.heading(c, "text") for c in cols])
        n = 0
        for iid in tv.get_children():
            w.writerow(tv.item(iid, "values"))
            n += 1
    if on_done:
        on_done(path, n)


def page_header(parent: tk.Misc, title: str, subtitle: str = "") -> ttk.Frame:
    """Modül sayfası başlığı."""
    fr = ttk.Frame(parent, padding=(16, 12, 16, 8))
    ttk.Label(fr, text=title, style="Title.TLabel", font=FONTS["big"]).pack(anchor="w")
    if subtitle:
        ttk.Label(fr, text=subtitle, style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
    return fr


class Tile(tk.Frame):
    """Gösterge kutucuğu: başlık, büyük değer, alt satır. Tıklanabilir."""

    def __init__(self, parent: tk.Misc, title: str, command: Optional[Callable] = None, width: int = 190):
        super().__init__(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, width=width, height=86)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.bar = tk.Frame(self, bg=BORDER, width=3)
        self.bar.pack(side="left", fill="y")
        inner = tk.Frame(self, bg=PANEL)
        inner.pack(side="left", fill="both", expand=True, padx=12, pady=8)
        self.lbl_title = tk.Label(inner, text=title.upper(), bg=PANEL, fg=MUTED, font=FONTS["small_b"], anchor="w")
        self.lbl_title.pack(fill="x")
        self.lbl_value = tk.Label(inner, text="—", bg=PANEL, fg=TEXT, font=(FONTS["big"][0], 18, "bold"), anchor="w")
        self.lbl_value.pack(fill="x")
        self.lbl_sub = tk.Label(inner, text="", bg=PANEL, fg=MUTED, font=FONTS["small"], anchor="w")
        self.lbl_sub.pack(fill="x")
        self.command = command
        if command:
            for w in (self, inner, self.lbl_title, self.lbl_value, self.lbl_sub):
                w.bind("<Button-1>", lambda _e: command())
                w.configure(cursor="hand2")
            self.bind("<Enter>", lambda _e: self.configure(highlightbackground=PRIMARY_HI))
            self.bind("<Leave>", lambda _e: self.configure(highlightbackground=BORDER))

    def set(self, value: str, sub: str = "", color: str = TEXT, accent: Optional[str] = None) -> None:
        self.lbl_value.configure(text=value, fg=color)
        self.lbl_sub.configure(text=sub)
        self.bar.configure(bg=accent or (color if color != TEXT else BORDER))
