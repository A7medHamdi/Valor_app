"""Shared RTL widgets (customtkinter + ttk). Layout is mirrored by hand:
sidebar on the right, first table column on the right, text right-aligned."""
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import customtkinter as ctk

BLACK = "#0B0B0B"
DARK = "#1F1F1F"
GRAY = "#6B6B6B"
LIGHT = "#F3F3F3"
WHITE = "#FFFFFF"
LINE = "#DADADA"
RED = "#B3261E"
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
    st.configure("Treeview", font=(FAMILY, 11), rowheight=30, background=WHITE, fieldbackground=WHITE,
                 foreground=DARK, borderwidth=0)
    st.configure("Treeview.Heading", font=(FAMILY, 11, "bold"), background=BLACK, foreground=WHITE,
                 relief="flat", padding=6)
    st.map("Treeview.Heading", background=[("active", DARK)])
    st.map("Treeview", background=[("selected", "#D9D9D9")], foreground=[("selected", BLACK)])


def label(parent, text, size=13, bold=False, color=DARK, anchor="e", **kw):
    return ctk.CTkLabel(parent, text=text, font=F(size, bold), text_color=color, anchor=anchor,
                        justify="right", **kw)


def button(parent, text, command, kind="primary", width=140, height=38, **kw):
    styles = {"primary": (BLACK, DARK, WHITE), "light": (LIGHT, LINE, BLACK),
              "danger": (RED, "#8C1D18", WHITE), "ghost": ("transparent", LINE, BLACK)}
    fg, hover, txt = styles[kind]
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, font=F(13, True),
                         fg_color=fg, hover_color=hover, text_color=txt, corner_radius=8,
                         border_width=1 if kind in ("light", "ghost") else 0, border_color=LINE, **kw)


def entry(parent, width=180, placeholder="", textvariable=None, **kw):
    e = ctk.CTkEntry(parent, width=width, height=36, font=F(13), placeholder_text=placeholder,
                     textvariable=textvariable, fg_color=WHITE, border_color=LINE, text_color=DARK, **kw)
    try:
        e._entry.configure(justify="right")
    except Exception:
        pass
    return e


def combo(parent, values, width=180, command=None, editable=False):
    c = ctk.CTkComboBox(parent, values=list(values) or [""], width=width, height=36, font=F(13),
                        dropdown_font=F(13), command=command, fg_color=WHITE, border_color=LINE,
                        button_color=BLACK, button_hover_color=DARK, text_color=DARK,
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
    label(parent, text, 13, True).grid(row=row, column=col * 2 + 1, padx=pad, pady=pad, sticky="e")


class Card(ctk.CTkFrame):
    def __init__(self, parent, title, value="0", sub="", accent=BLACK):
        super().__init__(parent, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        self._t = label(self, title, 12, False, GRAY)
        self._t.pack(fill="x", padx=16, pady=(12, 0))
        self._v = label(self, value, 22, True, accent)
        self._v.pack(fill="x", padx=16, pady=(2, 0))
        self._s = label(self, sub, 11, False, GRAY)
        self._s.pack(fill="x", padx=16, pady=(0, 12))

    def set(self, value, sub=""):
        self._v.configure(text=value)
        self._s.configure(text=sub)


class Table(ctk.CTkFrame):
    """cols: [(key, title, width, anchor)] in LOGICAL order (first = rightmost)."""

    def __init__(self, parent, cols, height=8):
        super().__init__(parent, fg_color=WHITE, corner_radius=10, border_width=1, border_color=LINE)
        self.keys = [c[0] for c in cols]
        disp = list(reversed(cols))
        self.tree = ttk.Treeview(self, columns=[c[0] for c in disp], show="headings", height=height,
                                 selectmode="browse")
        for key, title, width, anchor in disp:
            self.tree.heading(key, text=title, anchor="center")
            self.tree.column(key, width=width, anchor=anchor, stretch=True)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="left", fill="y", padx=(2, 0), pady=2)
        self.tree.pack(side="right", fill="both", expand=True, padx=2, pady=2)
        self.tree.tag_configure("low", foreground=RED)
        self.tree.tag_configure("zero", foreground=RED, background="#FBEAEA")
        self.tree.tag_configure("odd", background="#F7F7F7")

    def set_rows(self, rows):
        """rows: [(iid, [values in logical order], tag or None)]"""
        self.tree.delete(*self.tree.get_children())
        for i, (iid, vals, tag) in enumerate(rows):
            tags = [tag] if tag else (["odd"] if i % 2 else [])
            self.tree.insert("", "end", iid=str(iid), values=list(reversed([str(v) for v in vals])), tags=tags)

    def selected(self):
        s = self.tree.selection()
        return s[0] if s else None


class BarChart(tk.Canvas):
    """Tiny dependency-free bar chart (values may be negative)."""

    def __init__(self, parent, height=220):
        super().__init__(parent, height=height, bg=WHITE, highlightthickness=0)
        self.data = []
        self.title = ""
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, data, title=""):
        self.data, self.title = data, title
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        self.create_text(w - 10, 14, text=self.title, anchor="e", font=(FAMILY, 11, "bold"), fill=DARK)
        if not self.data:
            self.create_text(w / 2, h / 2, text="لا توجد بيانات في هذه الفترة", font=(FAMILY, 12), fill=GRAY)
            return
        vals = [v for _, v in self.data]
        top, bot = max(max(vals), 0), min(min(vals), 0)
        span = (top - bot) or 1
        l, r, t, b = 20, w - 20, 36, h - 28
        zero_y = t + (top / span) * (b - t)
        self.create_line(l, zero_y, r, zero_y, fill=LINE)
        n = len(self.data)
        slot = (r - l) / n
        bw = max(6, min(40, slot * 0.6))
        for i, (lbl, v) in enumerate(reversed(self.data)):  # newest on the left? keep oldest on the right (RTL)
            cx = l + slot * (i + 0.5)
            y = t + ((top - v) / span) * (b - t)
            self.create_rectangle(cx - bw / 2, min(y, zero_y), cx + bw / 2, max(y, zero_y),
                                  fill=BLACK if v >= 0 else RED, outline="")
            self.create_text(cx, b + 12, text=lbl, font=(FAMILY, 8), fill=GRAY)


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


def notify(parent, message, kind="info"):
    d = Dialog(parent, "VALOR", 460, 190)
    color = {"info": DARK, "error": RED, "ok": GREEN}.get(kind, DARK)
    label(d, message, 14, True, color, wraplength=400).pack(fill="x", padx=24, pady=(28, 12))
    button(d, "حسناً", d.destroy, width=120).pack(pady=10)
    d.wait_window()


def confirm(parent, message, yes="نعم", no="إلغاء", danger=False):
    d = Dialog(parent, "تأكيد", 480, 200)
    label(d, message, 14, True, wraplength=420).pack(fill="x", padx=24, pady=(26, 12))
    row = ctk.CTkFrame(d, fg_color="transparent")
    row.pack(pady=10)

    def ok():
        d.result = True
        d.destroy()
    button(row, yes, ok, "danger" if danger else "primary", width=120).pack(side="right", padx=6)
    button(row, no, d.destroy, "light", width=120).pack(side="right", padx=6)
    d.wait_window()
    return bool(d.result)
