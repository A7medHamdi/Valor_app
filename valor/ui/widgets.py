"""Shared RTL widgets + the single design system (colours, type scale, cards, tables, dialogs).
Layout is mirrored by hand: sidebar on the right, first table column on the right, text right-aligned."""
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import customtkinter as ctk
from PIL import Image, ImageChops

from ..config import resource_path

# ----------------------------------------------------------------------------- palette
# VALOR identity (from the logo): deep navy, steel grey, silver, black for the mark.
NAVY = "#111B2B"        # primary: sidebar, buttons, table headers
NAVY_2 = "#26364D"      # hover / lighter navy
STEEL = "#526174"       # secondary text
SILVER = "#AEB8C6"      # accents on navy
MIST = "#E7EBF0"
PAPER = "#F5F6F8"
BLACK = NAVY            # "strong" colour used by primary controls (kept under its old name)
INK = "#0F1724"         # body text
DARK = NAVY_2
GRAY = STEEL
MUTED = "#5F6C7F"
LIGHT = "#EEF1F5"       # page background
WHITE = "#FFFFFF"
LINE = "#D3DAE3"
BORDER = "#C3CCD8"      # input / outline border
RED = "#B3261E"
RED_BG = "#FBEBEA"
AMBER = "#9A5B00"
AMBER_BG = "#FFF5E0"
GREEN = "#1E7B3A"

FAMILY = "Segoe UI"
_fonts = {}


def load_fonts(font_dir):
    """Privately load any .ttf in fonts/ (Tajawal/Cairo) on Windows, then pick the best family."""
    global FAMILY
    if sys.platform == "win32" and font_dir.exists():
        import ctypes
        for f in font_dir.glob("*.ttf"):
            try:
                ctypes.windll.gdi32.AddFontResourceExW(str(f), 0x10, 0)  # FR_PRIVATE
            except Exception:
                pass
    fams = set(tkfont.families())
    for cand in ("Cairo", "Tajawal", "Segoe UI", "Tahoma", "Arial"):
        if cand in fams:
            FAMILY = cand
            break


def F(size=13, bold=False):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=FAMILY, size=size, weight="bold" if bold else "normal")
    return _fonts[key]


def style_ttk():
    st = ttk.Style()
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure("Treeview", font=(FAMILY, 12), rowheight=34, background=WHITE, fieldbackground=WHITE,
                 foreground=INK, borderwidth=0, relief="flat")
    st.configure("Treeview.Heading", font=(FAMILY, 11, "bold"), background=BLACK, foreground=WHITE,
                 relief="flat", padding=(6, 9))
    st.map("Treeview.Heading", background=[("active", DARK)])
    st.map("Treeview", background=[("selected", "#D9E0EA")], foreground=[("selected", INK)])
    st.configure("Vertical.TScrollbar", background=LINE, troughcolor=WHITE, bordercolor=WHITE,
                 arrowcolor=GRAY, relief="flat")


# ----------------------------------------------------------------------------- logo
def mark_image(light=True, height=56):
    """The V mark exactly as in the logo (width follows its real proportions). light=True: silver-white for navy."""
    im = Image.open(resource_path("assets/valor_mark_light.png" if light else "assets/valor_mark.png")).convert("RGBA")
    return ctk.CTkImage(light_image=im, dark_image=im, size=(round(im.width * height / im.height), height))


def brand_header(width=250, height=96):
    """Sidebar head: navy -> navy-steel gradient that ends exactly in the sidebar navy, a soft silver glow like the
    light behind the logo, and the light V mark in its true proportions."""
    base, top = Image.new("RGB", (width, height), NAVY), Image.new("RGB", (width, height), NAVY_2)
    img = Image.composite(top, base, Image.linear_gradient("L").rotate(180).resize((width, height)))
    fade = Image.linear_gradient("L").rotate(180).resize((width, height))          # 255 at the top -> 0 at the bottom edge
    glow = ImageChops.multiply(ImageChops.invert(Image.radial_gradient("L")).resize((width, height)), fade)
    glow = glow.point(lambda p: int(p * 0.42))
    img = Image.composite(Image.new("RGB", (width, height), SILVER), img, glow)
    mk = Image.open(resource_path("assets/valor_mark_light.png")).convert("RGBA")
    h = round(height * 0.5)
    mk = mk.resize((round(mk.width * h / mk.height), h), Image.LANCZOS)
    img.paste(mk, ((width - mk.width) // 2, (height - h) // 2), mk)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(width, height))


# ----------------------------------------------------------------------------- basic parts
def label(parent, text, size=13, bold=False, color=INK, anchor="e", **kw):
    return ctk.CTkLabel(parent, text=text, font=F(size, bold), text_color=color, anchor=anchor,
                        justify="right", **kw)


def section(parent, text, pady=(14, 6)):
    """Consistent section heading (use above every table / group of fields)."""
    lb = label(parent, text, 15, True)
    lb.pack(fill="x", pady=pady)
    return lb


def divider(parent, color=LINE):
    return ctk.CTkFrame(parent, height=1, fg_color=color, corner_radius=0)


def button(parent, text, command, kind="primary", width=140, height=40, **kw):
    styles = {"primary": (BLACK, DARK, WHITE), "light": (WHITE, LIGHT, INK),
              "danger": (RED, "#8C1D18", WHITE), "ghost": ("transparent", LINE, INK)}
    fg, hover, txt = styles[kind]
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, font=F(13, True),
                         fg_color=fg, hover_color=hover, text_color=txt, corner_radius=10,
                         border_width=1 if kind in ("light", "ghost") else 0, border_color=BORDER, **kw)


def entry(parent, width=180, placeholder="", textvariable=None, **kw):
    e = ctk.CTkEntry(parent, width=width, height=38, font=F(13), placeholder_text=placeholder,
                     textvariable=textvariable, fg_color=WHITE, border_color=BORDER, text_color=INK,
                     corner_radius=8, **kw)
    try:
        e._entry.configure(justify="right")
    except Exception:
        pass
    return e


def combo(parent, values, width=180, command=None, editable=False):
    c = ctk.CTkComboBox(parent, values=list(values) or [""], width=width, height=38, font=F(13),
                        dropdown_font=F(13), command=command, fg_color=WHITE, border_color=BORDER,
                        button_color=BLACK, button_hover_color=DARK, text_color=INK, corner_radius=8,
                        state="normal" if editable else "readonly")
    try:
        c._entry.configure(justify="right")
    except Exception:
        pass
    return c


def set_combo(c, values, keep=False, default=""):
    cur = c.get()
    c.configure(values=list(values) or [""])
    if keep and cur in values:
        c.set(cur)
    else:
        c.set(default if default is not None else "")


def form_row(parent, text, widget, row, col=0, pad=6):
    """label on the right of its field (RTL)."""
    widget.grid(row=row, column=col * 2, padx=pad, pady=pad, sticky="e")
    label(parent, text, 13, True, GRAY).grid(row=row, column=col * 2 + 1, padx=pad, pady=pad, sticky="e")


# ----------------------------------------------------------------------------- statistic cards
class Card(ctk.CTkFrame):
    """Number card. dark=True is the one highlighted card of a row. tone: good / bad / warn colours the value."""

    def __init__(self, parent, title, value="0", sub="", dark=False, small=False):
        super().__init__(parent, fg_color=BLACK if dark else WHITE, corner_radius=14,
                         border_width=0 if dark else 1, border_color=LINE)
        self.dark = dark
        self._base = WHITE if dark else INK
        self._muted = SILVER if dark else MUTED
        ctk.CTkFrame(self, height=3, fg_color=STEEL if dark else SILVER, corner_radius=0).pack(fill="x", padx=18, pady=(0, 0))
        self._t = label(self, title, 12, False, self._muted)
        self._t.pack(fill="x", padx=16, pady=(9, 0))
        self._v = label(self, value, 20 if small else 24, True, self._base)
        self._v.pack(fill="x", padx=16, pady=(2, 0))
        self._s = label(self, sub, 11, False, self._muted)
        self._s.pack(fill="x", padx=16, pady=(0, 12))

    def set(self, value, sub="", tone=None):
        tones = {"good": "#7EE2A0" if self.dark else GREEN, "bad": "#FF8A80" if self.dark else RED,
                 "warn": "#FFC46B" if self.dark else AMBER}
        self._v.configure(text=value, text_color=tones.get(tone, self._base))
        self._s.configure(text=sub)


class Strip(ctk.CTkFrame):
    """Horizontal summary bar of 'caption / value' pairs (used under tables)."""

    def __init__(self, parent):
        super().__init__(parent, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)

    def set(self, items):
        for w in list(self.winfo_children() or []):
            w.destroy()
        for cap, val in items:
            f = ctk.CTkFrame(self, fg_color="transparent")
            f.pack(side="right", padx=20, pady=10)
            label(f, cap, 11, False, MUTED).pack(fill="x")
            label(f, val, 16, True, INK).pack(fill="x")


# ----------------------------------------------------------------------------- tables
class Table(ctk.CTkFrame):
    """cols: [(key, title, width, anchor)] in LOGICAL order (first = rightmost)."""

    def __init__(self, parent, cols, height=8, multi=False):
        super().__init__(parent, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        self.keys = [c[0] for c in cols]
        disp = list(reversed(cols))
        self.tree = ttk.Treeview(self, columns=[c[0] for c in disp], show="headings", height=height,
                                 selectmode="extended" if multi else "browse")
        for key, title, width, anchor in disp:
            self.tree.heading(key, text=title, anchor="center")
            self.tree.column(key, width=width, anchor=anchor, stretch=True)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="left", fill="y", padx=(2, 0), pady=2)
        self.tree.pack(side="right", fill="both", expand=True, padx=2, pady=2)
        self.tree.tag_configure("low", foreground=AMBER, background=AMBER_BG)
        self.tree.tag_configure("zero", foreground=RED, background=RED_BG)
        self.tree.tag_configure("bad", foreground=RED)
        self.tree.tag_configure("odd", background="#F3F5F8")
        self.tree.bind("<MouseWheel>", self._wheel)

    def _wheel(self, e):
        """Scroll the table itself only when it has hidden rows; otherwise let the page scroll."""
        try:
            lo, hi = self.tree.yview()
        except Exception:
            return None
        if lo <= 0.0 and hi >= 1.0:
            return None
        self.tree.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def set_rows(self, rows):
        """rows: [(iid, [values in logical order], tag or None)]"""
        self.tree.delete(*self.tree.get_children())
        for i, (iid, vals, tag) in enumerate(rows):
            tags = [tag] if tag else (["odd"] if i % 2 else [])
            self.tree.insert("", "end", iid=str(iid), values=list(reversed([str(v) for v in vals])), tags=tags)

    def selected(self):
        s = self.tree.selection()
        return s[0] if s else None

    def selected_all(self):
        return list(self.tree.selection())


class BarChart(tk.Canvas):
    """Small dependency-free bar chart (values may be negative)."""

    def __init__(self, parent, height=220):
        super().__init__(parent, height=height, bg=WHITE, highlightthickness=1, highlightbackground=LINE)
        self.data = []
        self.title = ""
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, data, title=""):
        self.data, self.title = data, title
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        self.create_text(w - 14, 16, text=self.title, anchor="e", font=(FAMILY, 11, "bold"), fill=INK)
        if not self.data:
            self.create_text(w / 2, h / 2, text="لا توجد بيانات في هذه الفترة", font=(FAMILY, 12), fill=MUTED)
            return
        vals = [v for _, v in self.data]
        top, bot = max(max(vals), 0), min(min(vals), 0)
        span = (top - bot) or 1
        l, r, t, b = 24, w - 24, 44, h - 30
        zero_y = t + (top / span) * (b - t)
        for frac in (0.0, 0.5, 1.0):                       # light guide lines
            y = t + frac * (b - t)
            self.create_line(l, y, r, y, fill="#E6EAF0")
        self.create_line(l, zero_y, r, zero_y, fill=BORDER)
        n = len(self.data)
        slot = (r - l) / n
        bw = max(6, min(38, slot * 0.55))
        for i, (lbl, v) in enumerate(reversed(self.data)):  # oldest on the right (RTL)
            cx = l + slot * (i + 0.5)
            y = t + ((top - v) / span) * (b - t)
            self.create_rectangle(cx - bw / 2, min(y, zero_y), cx + bw / 2, max(y, zero_y),
                                  fill=BLACK if v >= 0 else RED, outline="")
            if n <= 10:
                self.create_text(cx, (y - 9) if v >= 0 else (y + 9), text=f"{v:,.0f}", font=(FAMILY, 9),
                                 fill=GRAY)
            self.create_text(cx, b + 14, text=lbl, font=(FAMILY, 8), fill=MUTED)


# ----------------------------------------------------------------------------- dialogs
class Dialog(ctk.CTkToplevel):
    def __init__(self, parent, title, width=520, height=300):
        super().__init__(parent)
        self.title(title)
        self.configure(fg_color=LIGHT)
        self.geometry(f"{width}x{height}")
        self.transient(parent.winfo_toplevel())
        self.result = None
        self.after(120, self._grab)

    def _grab(self):
        try:
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            pass


def _stripe(d, color):
    ctk.CTkFrame(d, height=5, fg_color=color, corner_radius=0).pack(fill="x")


def notify(parent, message, kind="info"):
    d = Dialog(parent, "VALOR", 480, 210)
    color = {"info": DARK, "error": RED, "ok": GREEN}.get(kind, DARK)
    _stripe(d, color)
    label(d, message, 14, True, color, wraplength=420).pack(fill="x", padx=26, pady=(24, 10))
    button(d, "حسناً", d.destroy, width=130).pack(pady=12)
    d.wait_window()


def confirm(parent, message, yes="نعم", no="إلغاء", danger=False, details=None):
    """details: optional list of short lines (e.g. 'الكمية: 12 ← 14') shown under the question."""
    n = len(details or [])
    d = Dialog(parent, "تأكيد", 520, 220 + 26 * n)
    _stripe(d, RED if danger else BLACK)
    label(d, message, 14, True, wraplength=460).pack(fill="x", padx=26, pady=(22, 8))
    if details:
        box = ctk.CTkFrame(d, fg_color=WHITE, corner_radius=10, border_width=1, border_color=LINE)
        box.pack(fill="x", padx=26, pady=(0, 6))
        for line in details:
            label(box, "•  " + line, 13, False, INK).pack(fill="x", padx=14, pady=3)
    row = ctk.CTkFrame(d, fg_color="transparent")
    row.pack(pady=12)

    def ok():
        d.result = True
        d.destroy()
    button(row, yes, ok, "danger" if danger else "primary", width=150).pack(side="right", padx=6)
    button(row, no, d.destroy, "light", width=120).pack(side="right", padx=6)
    d.wait_window()
    return bool(d.result)
