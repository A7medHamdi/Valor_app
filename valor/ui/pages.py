"""All screens. Every page has refresh(); the app calls it when the page is shown."""
import datetime as dt
import os
import shutil
import subprocess
import sys
import uuid
import webbrowser
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from ..arabic import (fmt_date, fmt_datetime, fmt_money, fmt_sale_id, fnum, parse_date, parse_int,
                      parse_number)
from ..finance import SOURCES
from ..db import CUSTOMER_KINDS, PAYMENT_METHODS, ValidationError, now_str, today_str
from ..periods import PERIODS, period_range
from .receipts_ui import ReceiptPreview, print_sale, save_pdf_sale, save_png_sale, send_whatsapp
from .widgets import (BLACK, DARK, GRAY, GREEN, INK, LIGHT, LINE, MUTED, RED, WHITE, BarChart, Card, Dialog, F,
                      Strip, Table, button, combo, confirm, divider, entry, form_row, label, mark_image, notify,
                      section, set_combo)

SIZES = ["XS", "S", "M", "L", "XL", "XXL", "3XL", "فري سايز"]
CATEGORIES = ["هودي", "تيشيرت", "بنطلون", "جاكيت", "قميص", "شورت", "سويت شيرت", "طقم", "أخرى"]
FABRICS = ["قطن", "بوليستر", "فليس", "جينز", "كتان", "ميلانج", "أخرى"]
COLORS = ["أسود", "أبيض", "رمادي", "كحلي", "بيج", "زيتي", "أحمر", "أزرق"]


NO_CUSTOMER = "بدون عميل (بيع سريع)"


def merged(base, extra):
    out = list(base)
    for x in extra:
        if x and x not in out:
            out.append(x)
    return out


def open_path(p):
    p = str(p)
    if sys.platform == "win32":
        os.startfile(p)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def guarded(widget, fn):
    """Run fn; show Arabic errors instead of crashing."""
    try:
        return fn()
    except (ValidationError, ValueError) as e:
        notify(widget, str(e), "error")
    except Exception as e:  # unexpected
        import logging
        logging.getLogger("valor").exception("unexpected error")
        notify(widget, f"حدث خطأ غير متوقع: {e}", "error")


class Page(ctk.CTkFrame):
    title = ""
    subtitle = ""

    def __init__(self, app):
        super().__init__(app.content, fg_color=LIGHT, corner_radius=0)
        self.app, self.store = app, app.store
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=30, pady=(20, 4))
        ctk.CTkLabel(head, image=mark_image(False, 30), text="").pack(side="left", padx=(6, 0))   # the V, never stretched
        label(head, self.title, 26, True).pack(fill="x")
        if self.subtitle:
            label(head, self.subtitle, 13, False, MUTED).pack(fill="x", pady=(2, 0))
        divider(self).pack(fill="x", padx=30, pady=(10, 6))
        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0,
                                        scrollbar_button_color="#AEB8C6", scrollbar_button_hover_color="#526174")
        scroll.pack(fill="both", expand=True, padx=(8, 8), pady=(0, 6))
        self.body = ctk.CTkFrame(scroll, fg_color="transparent")     # real content goes here (with side margins)
        self.body.pack(fill="both", expand=True, padx=16, pady=(4, 12))
        self.build()

    def build(self): ...
    def refresh(self): ...

    @property
    def sym(self):
        return self.store.symbol

    def money(self, x):
        return fmt_money(x, self.sym)


# ====================================================================== dashboard
class DashboardPage(Page):
    title = "لوحة التحكم"
    subtitle = "أرقام المخزون والعملاء لحظية، وأرقام المبيعات والأرباح حسب الفترة المختارة"

    def build(self):
        top = ctk.CTkFrame(self.body, fg_color="transparent")
        top.pack(fill="x")
        self.seg = ctk.CTkSegmentedButton(top, values=PERIODS, font=F(13, True), command=self.on_period,
                                          selected_color=BLACK, selected_hover_color=DARK, unselected_color=WHITE,
                                          unselected_hover_color=LINE, text_color=INK)
        self.seg.set("هذا الشهر")
        self.seg.pack(side="right")
        button(top, "تحديث", self.on_refresh, "light", 90, 34).pack(side="right", padx=8)   # re-checks stock against the whole history
        self.custom = ctk.CTkFrame(top, fg_color="transparent")        # shown only for «مخصص»
        self.d1 = entry(self.custom, 120, "من 2026-01-01")
        self.d2 = entry(self.custom, 120, "إلى 2026-12-31")
        self.d1.pack(side="right", padx=3); self.d2.pack(side="right", padx=3)
        button(self.custom, "عرض", self.refresh, "light", 70, 34).pack(side="right", padx=3)
        self.range_lbl = label(top, "", 12, False, MUTED)
        self.range_lbl.pack(side="left")
        self.recon_lbl = label(self.body, "", 12, False, MUTED)
        self.recon_lbl.pack(fill="x", pady=(6, 0))
        self.cards = {}
        grid = ctk.CTkFrame(self.body, fg_color="transparent")
        grid.pack(fill="x", pady=(12, 4))
        names = [("stock_value", "قيمة المخزون الحالية (بالتكلفة)"), ("net_sales", "صافي المبيعات (الفترة)"),
                 ("net", "صافي الربح (الفترة)"), ("due", "المستحق على العملاء"),
                 ("qty", "إجمالي القطع في المخزون"), ("available", "المتاح الآن"),
                 ("alerts", "تنبيهات المخزون"), ("purchases", "مشتريات الفترة")]
        for i, (k, ttl) in enumerate(names):
            c = Card(grid, ttl, dark=(i == 0), small=(i >= 4))
            c.grid(row=i // 4, column=3 - i % 4, padx=6, pady=6, sticky="nsew")
            self.cards[k] = c
        for j in range(4):
            grid.grid_columnconfigure(j, weight=1, uniform="c")
        self.strip = Strip(self.body)
        self.strip.pack(fill="x", pady=(4, 8))
        mid = ctk.CTkFrame(self.body, fg_color="transparent")
        mid.pack(fill="both", expand=True)
        mid.grid_columnconfigure((0, 1), weight=1, uniform="m")
        mid.grid_rowconfigure((0, 1), weight=1)

        def box(r, c, title, widget_factory):
            f = ctk.CTkFrame(mid, fg_color="transparent")
            f.grid(row=r, column=c, sticky="nsew", padx=6, pady=6)
            label(f, title, 15, True).pack(fill="x", pady=(0, 6))
            w = widget_factory(f)
            w.pack(fill="both", expand=True)
            return w
        self.recent = box(0, 1, "آخر المبيعات", lambda f: Table(f, [
            ("id", "رقم", 80, "center"), ("date", "التاريخ", 150, "center"),
            ("qty", "القطع", 60, "center"), ("net", "صافي الربح", 110, "center")], 5))
        self.low = box(0, 0, "تنبيهات انخفاض المخزون", lambda f: Table(f, [
            ("name", "المنتج", 150, "e"), ("color", "اللون", 70, "center"),
            ("size", "المقاس", 60, "center"), ("qty", "المتبقي", 60, "center")], 5))
        self.best = box(1, 1, "الأكثر مبيعاً", lambda f: Table(f, [
            ("name", "المنتج", 170, "e"), ("qty", "القطع", 70, "center"), ("net", "الربح", 110, "center")], 5))
        self.chart = box(1, 0, "الربح اليومي", lambda f: BarChart(f))

    def on_refresh(self):
        """Rebuild every colour/size balance from all purchases, sales, returns and edits and compare."""
        bad = self.store.stock_mismatches()
        if bad:
            lines = [f"{r['name']} — {r['color']} / {r['size']}: المخزَّن {r['stored']} ← السجل {r['ledger']}" for r in bad[:8]]
            if len(bad) > 8:
                lines.append(f"... و{len(bad) - 8} صنف آخر")
            if confirm(self, f"رصيد {len(bad)} صنف يختلف عن رصيد السجل التاريخي "
                             "(مشتريات − مبيعات + مرتجعات ± تعديلات). تصحيحه ليطابق السجل؟\n"
                             "الفواتير والمشتريات القديمة لن تتغير.", "نعم، صحّح الرصيد", details=lines):
                fixed, skipped = self.store.apply_ledger()
                msg = f"تم تصحيح رصيد {fixed} صنف وسُجّل في سجل التعديلات"
                if skipped:
                    msg += f"\nتعذّر تصحيح {len(skipped)} صنف لأن سجله يعطي رصيداً سالباً: راجع حركاته يدوياً"
                notify(self, msg, "ok" if not skipped else "info")
        self.refresh()

    def on_period(self, name):
        if name == "مخصص":
            self.custom.pack(side="right", padx=10)
        else:
            self.custom.pack_forget()
        self.refresh()

    def selected_range(self):
        name = self.seg.get()
        custom = None
        if name == "مخصص":
            custom = (parse_date(self.d1.get(), "تاريخ البداية"), parse_date(self.d2.get(), "تاريخ النهاية"))
        return period_range(name, custom)

    def refresh(self):
        try:
            d1, d2 = self.selected_range()
        except ValueError as e:
            return notify(self, str(e), "error")
        self.range_lbl.configure(text="كل الفترات" if d1 < "1900" else f"الفترة: {fmt_date(d1)} إلى {fmt_date(d2)}")
        d = self.store.dashboard(d1, d2)
        n_bad = len(self.store.stock_mismatches())
        self.recon_lbl.configure(
            text="رصيد كل الأصناف مطابق للسجل التاريخي (مشتريات − مبيعات + مرتجعات ± تعديلات)" if not n_bad
            else f"تنبيه: رصيد {n_bad} صنف لا يطابق السجل التاريخي. اضغط «تحديث» للمراجعة والتصحيح",
            text_color=MUTED if not n_bad else RED)
        L, P, W, c = d["live"], d["period"], d["windows"], self.cards
        c["stock_value"].set(self.money(L["stock_value"]), f"{L['stock_qty']:,} قطعة • تكلفة البضاعة فقط (بدون مصروفات)")
        c["net_sales"].set(self.money(P["net_sales"]), "بعد الخصم والمرتجعات")
        c["net"].set(self.money(P["net_final"]), f"{P['items']} قطعة • بعد كل المصروفات", "bad" if P["net_final"] < 0 else "good")
        c["due"].set(self.money(L["customers_due"]), f"على {L['customers_with_due']} عميل" if L["customers_due"] > 0.004
                     else "لا توجد مبالغ مستحقة", "bad" if L["customers_due"] > 0.004 else None)
        c["qty"].set(f"{L['stock_qty']:,}", "قطعة موجودة فعلاً (كل الألوان والمقاسات)")
        c["available"].set(f"{L['products_available']} منتج", f"{L['colors_available']} لون • {L['sizes_available']} مقاس")
        n_alert = L["low_count"] + L["out_count"]
        c["alerts"].set(str(n_alert), f"{L['low_count']} منخفض • {L['out_count']} نافد" if n_alert else "لا توجد تنبيهات",
                        "bad" if L["out_count"] else ("warn" if L["low_count"] else None))
        c["purchases"].set(self.money(P["paid_purchases"]), "بدون الرصيد الافتتاحي")
        self.strip.set([("مبيعات اليوم", self.money(W["today"])), ("آخر 7 أيام", self.money(W["week"])),
                        ("هذا الشهر", self.money(W["month"])), ("مصروفات التشغيل (الفترة)", self.money(P["expense"] + P["general_expenses"])),
                        ("فواتير الفترة", str(P["n_invoices"])),
                        ("عمليات الإرجاع", str(P["returns_count"]))])
        self.recent.set_rows([(r["id"], [fmt_sale_id(r["id"]), fmt_date(r["sale_date"]), r["eff_qty"],
                                         self.money(r["net"])], None) for r in d["recent"]])
        self.low.set_rows([(r["vid"], [r["name"], r["color"], r["size"], r["qty"]],
                            "zero" if r["qty"] == 0 else "low") for r in d["low"][:30]])
        self.best.set_rows([(i, [r["product_name"], r["qty"], self.money(r["net"])], None)
                            for i, r in enumerate(d["best"])])
        self.chart.set([(r["k"][5:], r["net"]) for r in d["daily"]], "صافي الربح اليومي")


# ====================================================================== inventory
class InventoryPage(Page):
    title = "المخزون"
    subtitle = "كل سطر = منتج + لون. اضغط عليه لعرض المقاسات وكمياتها وتعديلها"

    def build(self):
        self._groups = {}          # table row id -> (product_id, colour)
        self._sel = None           # the selected (product_id, colour), kept across refreshes
        bar = ctk.CTkFrame(self.body, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        self.search = entry(bar, 220, "بحث بالاسم أو الكود أو اللون")
        self.cat = combo(bar, ["كل الفئات"], 140)
        self.color = combo(bar, ["كل الألوان"], 130)
        self.size = combo(bar, ["كل المقاسات"], 120)
        self.low_only = ctk.CTkCheckBox(bar, text="المنخفض فقط", font=F(13), fg_color=BLACK, hover_color=DARK,
                                        command=self.refresh)
        for w in (self.search, self.cat, self.color, self.size, self.low_only):
            w.pack(side="right", padx=4)
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        for c in (self.cat, self.color, self.size):
            c.configure(command=lambda _: self.refresh())
        bar2 = ctk.CTkFrame(self.body, fg_color="transparent"); bar2.pack(fill="x", pady=(0, 8))     # own row: never cut off
        button(bar2, "تعديل الكمية / السعر / التكلفة", self.adjust, "light", 240).pack(side="right", padx=4)
        button(bar2, "سجل التعديلات", self.show_adjustments, "light", 140).pack(side="right", padx=4)
        self.dep_btn = button(bar2, "المقاسات النافدة (0)", self.show_depleted, "light", 210)
        self.dep_btn.pack(side="right", padx=4)
        self.table = Table(self.body, [
            ("name", "المنتج", 200, "e"), ("sku", "الكود", 90, "center"), ("cat", "الفئة", 90, "center"),
            ("fab", "الخامة", 90, "center"), ("color", "اللون", 90, "center"),
            ("qty", "إجمالي الكمية", 110, "center"), ("n", "عدد المقاسات", 100, "center"),
            ("cost", "متوسط التكلفة", 110, "center"), ("val", "قيمة المخزون", 120, "center"),
            ("price", "سعر البيع", 100, "center"), ("state", "الحالة", 90, "center")], 9)
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self.show_sizes())
        self.sizes_title = label(self.body, "اضغط على صنف (منتج + لون) لعرض مقاساته وكمياته", 15, True)
        self.sizes_title.pack(fill="x", pady=(14, 6))
        self.sizes = Table(self.body, [
            ("size", "المقاس", 110, "center"), ("qty", "الكمية", 110, "center"),
            ("cost", "تكلفة القطعة", 130, "center"), ("price", "سعر البيع", 120, "center"),
            ("val", "قيمة المخزون", 130, "center"), ("state", "الحالة", 250, "center")], 6)
        self.sizes.pack(fill="x")
        self.sizes.tree.bind("<Double-1>", lambda e: self.adjust())
        self.totals = Strip(self.body)
        self.totals.pack(fill="x", pady=(12, 0))

    @staticmethod
    def _state(qty, low):
        return "نفد" if qty == 0 else ("منخفض" if qty <= low else "متوفر")

    def _state_txt(self, r, dep):
        d = dep.get(r["vid"])
        if d and d["was"]:
            return f"نفد (كان متوفرًا {d['was']} قطعة)"
        return self._state(r["qty"], r["low_stock"])

    def refresh(self):
        s = self.store
        set_combo(self.cat, ["كل الفئات"] + s.distinct_values("category"), True, "كل الفئات")
        set_combo(self.color, ["كل الألوان"] + s.distinct_values("color"), True, "كل الألوان")
        set_combo(self.size, ["كل المقاسات"] + s.distinct_values("size"), True, "كل المقاسات")
        n_dep = len(s.depleted_sizes())
        self.dep_btn.configure(text=f"المقاسات النافدة ({n_dep})")
        groups = s.list_color_groups(self.search.get(),
                                     "" if self.cat.get() == "كل الفئات" else self.cat.get(),
                                     "" if self.color.get() == "كل الألوان" else self.color.get(),
                                     "" if self.size.get() == "كل المقاسات" else self.size.get(),
                                     bool(self.low_only.get()))
        self._groups, out, sel_iid = {}, [], None
        for i, g in enumerate(groups):
            iid = str(i)
            self._groups[iid] = (g["pid"], g["color"])
            if self._sel == (g["pid"], g["color"]):
                sel_iid = iid
            cost = (g["value"] / g["qty"]) if g["qty"] else g["plain_avg_cost"]
            if g["qty"] == 0:
                st, tag = "نفد", "zero"
            elif g["n_low"]:
                st, tag = "منخفض", "low"       # at least one size is running out
            else:
                st, tag = "متوفر", None
            out.append((iid, [g["name"], g["sku"], g["category"], g["fabric"], g["color"], g["qty"],
                              g["n_sizes"], self.money(cost), self.money(g["value"]),
                              self.money(g["retail_price"]), st], tag))
        self.table.set_rows(out)
        if sel_iid is not None:
            try:
                self.table.tree.selection_set(sel_iid)
                self.table.tree.see(sel_iid)
            except Exception:
                pass
            self.show_sizes(self._sel)
        else:
            self._sel = None
            self.sizes.set_rows([])
            self.sizes_title.configure(text="اضغط على صنف (منتج + لون) لعرض مقاساته وكمياته")
        qty = sum(g["qty"] for g in groups)
        val = sum(g["value"] for g in groups)
        filtered = bool(self.search.get().strip() or self.low_only.get() or self.cat.get() != "كل الفئات"
                        or self.color.get() != "كل الألوان" or self.size.get() != "كل المقاسات")
        self.totals.set([("عدد الأصناف (منتج + لون)", str(len(groups))), ("إجمالي القطع", f"{qty:,}"),
                         ("قيمة المخزون بالتكلفة", self.money(val)),
                         ("النطاق", "حسب الفلاتر الحالية" if filtered else "كل المخزون"),
                         ("المقاسات النافدة (الكل)", str(n_dep))])

    def show_sizes(self, key=None):
        if key is None:
            iid = self.table.selected()
            key = self._groups.get(iid) if iid is not None else None
        if key is None:
            return
        self._sel = key
        rows = self.store.color_sizes(*key)
        if not rows:
            self.sizes.set_rows([])
            return
        total = sum(r["qty"] for r in rows)
        dep = {d["vid"]: d for d in self.store.depleted_sizes(*key)}
        self.sizes_title.configure(text=f"مقاسات: {rows[0]['name']} — {key[1]}   (الإجمالي: {total:,} قطعة)")
        self.sizes.set_rows([(r["vid"], [r["size"], r["qty"], self.money(r["avg_cost"]),
                                         self.money(r["retail_price"]), self.money(r["value"]),
                                         self._state_txt(r, dep)],
                              "zero" if r["qty"] == 0 else ("low" if r["qty"] <= r["low_stock"] else None))
                             for r in rows])

    def adjust(self):
        vid = self.sizes.selected()
        if vid is None and self._sel:
            only = self.store.color_sizes(*self._sel)
            if len(only) == 1:
                vid = only[0]["vid"]
        if vid is None:
            return notify(self, "اضغط على الصنف ثم اختر المقاس من جدول التفاصيل أولاً")
        row = next(r for r in self.store.list_variants() if r["vid"] == int(vid))
        d = Dialog(self, "تعديل الكمية / السعر / التكلفة", 600, 520)
        label(d, f"{row['name']} — {row['color']} / {row['size']}", 15, True).pack(fill="x", padx=20, pady=(16, 2))
        label(d, "التعديل هنا تصحيح يدوي: لا يُسجَّل كمشتريات ولا يغيّر الفواتير والأرباح السابقة.", 12, False, GRAY,
              wraplength=540).pack(fill="x", padx=20)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(pady=8)
        q = entry(f, 200); q.insert(0, str(row["qty"]))
        k = entry(f, 200); k.insert(0, fnum(row['avg_cost']))
        pr = entry(f, 200); pr.insert(0, fnum(row['retail_price']))
        why = entry(f, 280, "اختياري: جرد، تالف، تصحيح خطأ ...")
        form_row(f, "الكمية في المخزون", q, 0)
        form_row(f, "تكلفة القطعة", k, 1)
        form_row(f, "سعر البيع", pr, 2)
        form_row(f, "السبب", why, 3)
        label(d, "• الكمية والتكلفة لهذا اللون والمقاس فقط، والتكلفة الجديدة تُستخدم في المبيعات القادمة.\n"
                 "• سعر البيع يخص المنتج كله (كل ألوانه ومقاساته) وينطبق على المبيعات القادمة فقط.",
              12, False, GRAY, wraplength=540).pack(fill="x", padx=20)

        def save():
            def go():
                def edited(field, original, parser, name):
                    # untouched field -> None: never re-send a displayed (rounded) value as if it were a change
                    return None if field.get().strip() == original else parser(field.get(), name)
                nq = edited(q, str(row["qty"]), parse_int, "الكمية")
                nk = edited(k, fnum(row["avg_cost"]), parse_number, "تكلفة القطعة")
                npr = edited(pr, fnum(row["retail_price"]), parse_number, "سعر البيع")
                lines = []
                if nq is not None and nq != row["qty"]:
                    lines.append(f"الكمية: {row['qty']} ← {nq}")
                if nk is not None and abs(nk - row["avg_cost"]) > 5e-5:
                    lines.append(f"تكلفة القطعة: {self.money(row['avg_cost'])} ← {self.money(nk)}")
                if npr is not None and abs(npr - row["retail_price"]) > 0.005:
                    lines.append(f"سعر البيع (للمنتج كله): {self.money(row['retail_price'])} ← {self.money(npr)}")
                if lines and not confirm(d, f"تأكيد تعديل «{row['name']} — {row['color']} / {row['size']}»؟\n"
                                            "الفواتير القديمة لن تتغير.", "نعم، احفظ التعديل", details=lines):
                    return
                changed = self.store.edit_variant(row["vid"], nq, nk, npr, why.get())
                d.destroy(); self.app.refresh_all(); self.app.sync_excel_async()
                names = {"qty": "الكمية", "cost": "التكلفة", "price": "سعر البيع"}
                notify(self, "تم تسجيل التعديل في السجل: " + "، ".join(names[c] for c in changed), "ok")
            guarded(d, go)
        button(d, "حفظ التعديل", save).pack(pady=10)

    def show_depleted(self):
        DepletedDialog(self)

    def show_adjustments(self):
        d = Dialog(self, "سجل التعديلات (الكمية / السعر / التكلفة)", 960, 520)
        t = Table(d, [("date", "التاريخ", 150, "center"), ("kind", "النوع", 100, "center"),
                      ("name", "المنتج", 180, "e"), ("var", "اللون/المقاس", 110, "center"),
                      ("old", "القيمة القديمة", 110, "center"), ("new", "القيمة الجديدة", 110, "center"),
                      ("why", "السبب", 180, "e")], 15)
        t.pack(fill="both", expand=True, padx=12, pady=12)
        kinds = {"qty": "الكمية", "price": "سعر البيع", "cost": "تكلفة القطعة"}

        def val(r, x):
            return f"{int(x)}" if r["kind"] == "qty" else self.money(x)
        t.set_rows([(r["id"], [fmt_datetime(r["change_date"]), kinds[r["kind"]], r["product_name"],
                               f"{r['color']} / {r['size']}" if r["color"] else "كل الأصناف",
                               val(r, r["old_value"]), val(r, r["new_value"]), r["reason"]], None)
                    for r in self.store.change_history()])


class DepletedDialog(Dialog):
    """All sold-out sizes and how many pieces each one had before it ran out (from the full history)."""

    def __init__(self, page):
        super().__init__(page, "المقاسات النافدة", 900, 580)
        rows = page.store.depleted_sizes()
        label(self, f"{len(rows)} مقاس نافد", 16, True).pack(fill="x", padx=20, pady=(16, 2))
        label(self, "«كان متوفرًا» = ما دخل المخزون في آخر دورة قبل أن ينفد المقاس (مشتريات وزيادات يدوية، والمبيعات "
                    "والمرتجعات والتعديلات محسوبة من السجل). «إجمالي ما دخل» = كل ما دخل من هذا المقاس منذ البداية.",
              12, False, GRAY, wraplength=840).pack(fill="x", padx=20, pady=(0, 8))
        t = Table(self, [("name", "المنتج", 200, "e"), ("color", "اللون", 100, "center"), ("size", "المقاس", 80, "center"),
                         ("was", "كان متوفرًا", 120, "center"), ("tot", "إجمالي ما دخل", 130, "center")], 14)
        t.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        t.set_rows([(r["vid"], [r["name"], r["color"], r["size"], f"{r['was']} قطعة" if r["was"] else "—",
                                f"{r['total_in']} قطعة" if r["total_in"] else "—"], "zero") for r in rows])


# ====================================================================== products
class ProductDialog(Dialog):
    def __init__(self, page, product_id=None, on_done=None):
        super().__init__(page, "تعديل منتج" if product_id else "منتج جديد", 760, 760)
        self.page, self.store, self.pid, self.on_done = page, page.store, product_id, on_done
        self.image_path = ""
        p = self.store.get_product(product_id) if product_id else None
        f = ctk.CTkFrame(self, fg_color=WHITE, corner_radius=10)
        f.pack(fill="x", padx=16, pady=(14, 6))
        self.name = entry(f, 230)
        self.cat = combo(f, merged(CATEGORIES, self.store.distinct_values("category")), 200, editable=True)
        self.fab = combo(f, merged(FABRICS, self.store.distinct_values("fabric")), 200, editable=True)
        self.price = entry(f, 200)
        self.low = entry(f, 200)
        self.notes = entry(f, 230)
        self.cat.set(""); self.fab.set("")
        form_row(f, "اسم المنتج", self.name, 0, 0); form_row(f, "الفئة", self.cat, 0, 1)
        form_row(f, "نوع الخامة", self.fab, 1, 0); form_row(f, "سعر البيع للقطعة", self.price, 1, 1)
        form_row(f, "حد تنبيه النفاد", self.low, 2, 0); form_row(f, "ملاحظات", self.notes, 2, 1)
        self.low.insert(0, self.store.get_setting("low_stock_default", "3"))
        self.img_lbl = label(f, "لا توجد صورة", 12, False, GRAY)
        self.img_lbl.grid(row=3, column=1, columnspan=3, padx=8, pady=6, sticky="e")
        button(f, "اختيار صورة", self.pick_image, "light", 120).grid(row=3, column=0, padx=8, pady=6)
        if p:
            self.name.insert(0, p["name"]); self.cat.set(p["category"]); self.fab.set(p["fabric"])
            self.price.insert(0, fnum(p['retail_price'])); self.low.delete(0, "end")
            self.low.insert(0, str(p["low_stock"])); self.notes.insert(0, p["notes"])
            self.image_path = p["image_path"]
            if self.image_path:
                self.img_lbl.configure(text=f"الصورة: {Path(self.image_path).name}")
        label(self, "الألوان والمقاسات (لكل لون/مقاس كمية مستقلة)", 14, True).pack(fill="x", padx=20, pady=(8, 0))
        self.scroll = ctk.CTkScrollableFrame(self, fg_color=WHITE, height=300)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=6)
        self.rows = []
        if p:
            for v in self.store.product_variants(p["id"]):
                r = ctk.CTkFrame(self.scroll, fg_color="transparent"); r.pack(fill="x", pady=2)
                label(r, f"{v['color']} / {v['size']}  —  الكمية: {v['qty']}  —  متوسط التكلفة: "
                         f"{fmt_money(v['avg_cost'], self.store.symbol)}", 13).pack(side="right", padx=6)
                if v["qty"] == 0:
                    button(r, "حذف الصنف", lambda vid=v["id"], tx=f"{v['color']} / {v['size']}": self.drop_variant(vid, tx),
                           "ghost", 100, 30
                           ).pack(side="left")
            label(self.scroll, "أضف ألواناً/مقاسات جديدة بالأسفل (الكمية والتكلفة اختياريتان):", 12, False, GRAY
                  ).pack(fill="x", pady=(8, 2))
        else:
            label(self.scroll, "الكمية والتكلفة هنا تُسجَّل كرصيد افتتاحي. ولاحقاً استخدم «شراء جديد».", 12,
                  False, GRAY).pack(fill="x", pady=(0, 4))
        hdr = ctk.CTkFrame(self.scroll, fg_color="transparent"); hdr.pack(fill="x")
        for t, w in (("اللون", 150), ("المقاس", 110), ("الكمية", 90), ("تكلفة القطعة", 110)):
            label(hdr, t, 12, True, GRAY, width=w).pack(side="right", padx=4)
        self.rows_frame = ctk.CTkFrame(self.scroll, fg_color="transparent"); self.rows_frame.pack(fill="x")
        for _ in range(1 if p else 3):
            self.add_row()
        button(self, "+ إضافة سطر لون/مقاس", self.add_row, "light", 200).pack(pady=4)
        row = ctk.CTkFrame(self, fg_color="transparent"); row.pack(pady=8)
        button(row, "حفظ", self.save, width=140).pack(side="right", padx=6)
        button(row, "إلغاء", self.destroy, "light", width=120).pack(side="right", padx=6)

    def add_row(self):
        r = ctk.CTkFrame(self.rows_frame, fg_color="transparent"); r.pack(fill="x", pady=2)
        cost = entry(r, 110); qty = entry(r, 90)
        size = combo(r, SIZES, 110, editable=True); color = combo(r, merged(COLORS, self.store.distinct_values("color")),
                                                                  150, editable=True)
        size.set(""); color.set("")
        for w in (color, size, qty, cost):
            w.pack(side="right", padx=4)
        self.rows.append((color, size, qty, cost))

    def pick_image(self):
        f = filedialog.askopenfilename(filetypes=[("صور", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if f:
            dest = self.page.app.paths.images / f"{uuid.uuid4().hex[:10]}{Path(f).suffix.lower()}"
            shutil.copyfile(f, dest)
            self.image_path = str(dest)
            self.img_lbl.configure(text=f"الصورة: {Path(f).name}")

    def drop_variant(self, vid, text=""):
        if not confirm(self, f"حذف الصنف ({text}) من هذا المنتج؟\nكميته صفر، ولن يتأثر أي فاتورة سابقة.",
                       "نعم، احذف", danger=True):
            return
        guarded(self, lambda: (self.store.hide_variant(vid), self.page.app.refresh_all(), self.destroy()))

    def collect_variants(self):
        out = []
        for color, size, qty, cost in self.rows:
            c, s = color.get().strip(), size.get().strip()
            if not c and not s and not qty.get().strip() and not cost.get().strip():
                continue
            q = parse_int(qty.get(), "الكمية", True, 0)
            k = parse_number(cost.get(), "تكلفة القطعة", True, 0.0)
            if q > 0 and not cost.get().strip():
                raise ValueError(f"أدخل تكلفة القطعة للصنف ({c} / {s})")
            out.append({"color": c, "size": s, "qty": q, "cost": k})
        return out

    def save(self):
        def go():
            data = {"name": self.name.get(), "category": self.cat.get(), "fabric": self.fab.get(),
                    "retail_price": parse_number(self.price.get(), "سعر البيع"),
                    "low_stock": parse_int(self.low.get(), "حد التنبيه"), "notes": self.notes.get(),
                    "image_path": self.image_path}
            variants = self.collect_variants()
            if self.pid:
                self.store.update_product(self.pid, data)
                if variants:
                    self.store.add_variants(self.pid, variants)
                pid = self.pid
            else:
                pid = self.store.add_product(data, variants)
            self.destroy()
            self.page.app.refresh_all()
            self.page.app.sync_excel_async()
            if self.on_done:
                self.on_done(pid)
        guarded(self, go)


class ProductsPage(Page):
    title = "المنتجات"
    subtitle = "إضافة وتعديل المنتجات وألوانها ومقاساتها"

    def build(self):
        bar = ctk.CTkFrame(self.body, fg_color="transparent"); bar.pack(fill="x", pady=(0, 8))
        self.search = entry(bar, 260, "بحث بالاسم أو الكود أو الفئة"); self.search.pack(side="right", padx=4)
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        button(bar, "+ منتج جديد", self.add, width=140).pack(side="left", padx=4)
        button(bar, "تعديل", self.edit, "light", 110).pack(side="left", padx=4)
        button(bar, "حذف", self.delete, "danger", 110).pack(side="left", padx=4)
        self.table = Table(self.body, [
            ("name", "المنتج", 220, "e"), ("sku", "الكود", 90, "center"), ("cat", "الفئة", 100, "center"),
            ("fab", "الخامة", 100, "center"), ("price", "سعر البيع", 110, "center"),
            ("nv", "عدد الأصناف", 100, "center"), ("qty", "إجمالي الكمية", 110, "center")], 16)
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<Double-1>", lambda e: self.edit())

    def refresh(self):
        self.table.set_rows([(p["id"], [p["name"], p["sku"], p["category"], p["fabric"],
                                        self.money(p["retail_price"]), p["n_variants"], p["total_qty"]], None)
                             for p in self.store.list_products(self.search.get())])

    def add(self):
        ProductDialog(self)

    def edit(self):
        pid = self.table.selected()
        if not pid:
            return notify(self, "اختر منتجاً من الجدول أولاً")
        ProductDialog(self, int(pid))

    def delete(self):
        pid = self.table.selected()
        if not pid:
            return notify(self, "اختر منتجاً من الجدول أولاً")
        p = self.store.get_product(int(pid))
        if confirm(self, f"هل تريد حذف «{p['name']}»؟\nسيختفي من المخزون والبيع، لكن تبقى كل مبيعاته "
                         f"ومشترياته السابقة محفوظة في التقارير.", "نعم، احذف", danger=True):
            self.store.archive_product(p["id"])
            self.app.refresh_all(); self.app.sync_excel_async()


# ====================================================================== purchase
class PurchasePage(Page):
    title = "شراء جديد"
    subtitle = "تسجيل بضاعة جديدة وزيادة المخزون بتكلفتها"

    def build(self):
        self.lines = []
        self.pmap = {}
        card = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        card.pack(fill="x")
        self.date = entry(card, 170); self.date.insert(0, today_str())
        self.supplier = entry(card, 220, "اختياري")
        self.product = combo(card, [""], 300, command=lambda _: self.on_product())
        self.color = combo(card, COLORS, 170, editable=True, command=lambda _: self.hint())
        self.size = combo(card, SIZES, 130, editable=True, command=lambda _: self.hint())
        self.qty = entry(card, 130); self.cost = entry(card, 150)
        self.color.set(""); self.size.set("")
        form_row(card, "تاريخ الشراء", self.date, 0, 0); form_row(card, "المورد", self.supplier, 0, 1)
        form_row(card, "المنتج", self.product, 1, 0)
        button(card, "+ منتج جديد", lambda: ProductDialog(self, on_done=self.after_new), "light", 130
               ).grid(row=1, column=2, padx=6)
        form_row(card, "اللون", self.color, 2, 0); form_row(card, "المقاس", self.size, 2, 1)
        form_row(card, "الكمية المشتراة", self.qty, 3, 0); form_row(card, "تكلفة القطعة (جملة)", self.cost, 3, 1)
        self.source = combo(card, list(SOURCES.values()), 220, command=lambda _: self.on_source())
        self.fund = combo(card, ["إضافة جديدة بقيمة الفاتورة"], 300)
        self.source.set(SOURCES["cash"]); self.fmap = {}
        form_row(card, "مصدر الدفع", self.source, 6, 0); form_row(card, "أموال المالك", self.fund, 6, 1)
        self.info = label(card, "", 12, False, GRAY)
        self.info.grid(row=4, column=0, columnspan=4, sticky="e", padx=10)
        button(card, "إضافة مقاس محدد للقائمة", self.add_line, "light", 210).grid(row=5, column=0, padx=8, pady=8)
        button(card, "ثري كامل (كل مقاسات اللون)", self.full_set, width=230).grid(row=5, column=1, padx=8, pady=8)
        self.cart = Table(self.body, [("name", "المنتج", 220, "e"), ("color", "اللون", 90, "center"),
                                      ("size", "المقاس", 80, "center"), ("qty", "الكمية", 80, "center"),
                                      ("cost", "تكلفة القطعة", 110, "center"), ("tot", "الإجمالي", 120, "center")], 4)
        self.cart.pack(fill="x", pady=8)
        row = ctk.CTkFrame(self.body, fg_color="transparent"); row.pack(fill="x")
        button(row, "حفظ المشتريات وزيادة المخزون", self.save, width=250).pack(side="right")
        button(row, "حذف السطر المحدد", self.del_line, "light", 160).pack(side="right", padx=8)
        button(row, "تعديل السطر المحدد", self.edit_line, "light", 170).pack(side="right", padx=8)
        self.total = label(row, "", 14, True); self.total.pack(side="left")
        label(self.body, "سجل المشتريات السابقة", 15, True).pack(fill="x", pady=(10, 4))
        button(self.body, "فتح فواتير الشراء وتعديل مصدر الدفع", lambda: self.app.show("invoices"), "light", 290
               ).pack(anchor="e", pady=(0, 6))
        self.hist = Table(self.body, [("date", "التاريخ", 110, "center"), ("sup", "المورد", 120, "center"),
                                      ("name", "المنتج", 200, "e"), ("color", "اللون", 80, "center"),
                                      ("size", "المقاس", 70, "center"), ("qty", "الكمية", 70, "center"),
                                      ("cost", "تكلفة القطعة", 110, "center"), ("tot", "الإجمالي", 120, "center")], 7)
        self.hist.pack(fill="both", expand=True)

    def on_source(self):
        self.fund.configure(state="readonly" if self.source.get() == SOURCES["owner"] else "disabled")

    def after_new(self, pid):
        self.refresh()
        for k, v in self.pmap.items():
            if v == pid:
                self.product.set(k)
        self.on_product()

    def on_product(self):
        pid = self.pmap.get(self.product.get())
        if pid:
            vs = self.store.product_variants(pid)
            set_combo(self.color, merged(COLORS, [v["color"] for v in vs]), False, "")
        self.hint()

    def hint(self):
        pid = self.pmap.get(self.product.get())
        if not pid:
            return
        v = self.store.q1("SELECT qty,avg_cost FROM variants WHERE product_id=? AND color=? AND size=? AND active=1",
                          (pid, self.color.get().strip(), self.size.get().strip()))
        self.info.configure(text=(f"المخزون الحالي لهذا الصنف: {v['qty']} — متوسط التكلفة الحالي: "
                                  f"{self.money(v['avg_cost'])}") if v else "صنف جديد (سيُنشأ عند الحفظ)")

    def add_line(self):
        def go():
            pid = self.pmap.get(self.product.get())
            if not pid:
                raise ValueError("اختر المنتج أو أنشئ منتجاً جديداً")
            color, size = self.color.get().strip(), self.size.get().strip()
            if not color or not size:
                raise ValueError("اختر اللون والمقاس")
            qty = parse_int(self.qty.get(), "الكمية")
            if qty <= 0:
                raise ValueError("الكمية يجب أن تكون أكبر من صفر")
            cost = parse_number(self.cost.get(), "تكلفة القطعة")
            if cost < 0:
                raise ValueError("التكلفة لا يمكن أن تكون سالبة")
            self.lines.append({"product_id": pid, "name": self.product.get().split(" — ")[0], "color": color,
                               "size": size, "qty": qty, "cost": cost})
            self.qty.delete(0, "end"); self.redraw()
        guarded(self, go)

    def del_line(self):
        i = self.cart.selected()
        if i is not None:
            self.lines.pop(int(i)); self.redraw()

    def full_set(self):
        pid = self.pmap.get(self.product.get())
        color = self.color.get().strip()
        if not pid:
            return notify(self, "اختر المنتج أولاً", "error")
        if not color:
            return notify(self, "اختر اللون أولاً", "error")
        FullSetDialog(self, pid, self.product.get().split(" — ")[0], color)

    def edit_line(self):
        i = self.cart.selected()
        if i is None:
            return notify(self, "اختر سطراً من القائمة أولاً")
        ln = self.lines[int(i)]
        d = Dialog(self, "تعديل سطر المشتريات", 420, 280)
        label(d, f"{ln['name']} — {ln['color']} / {ln['size']}", 14, True).pack(fill="x", padx=20, pady=(18, 6))
        f = ctk.CTkFrame(d, fg_color="transparent"); f.pack(pady=6)
        q = entry(f, 150); q.insert(0, str(ln["qty"]))
        k = entry(f, 150); k.insert(0, fnum(ln['cost']))
        form_row(f, "الكمية", q, 0); form_row(f, "تكلفة القطعة", k, 1)

        def save():
            def go():
                nq, nk = parse_int(q.get(), "الكمية"), parse_number(k.get(), "تكلفة القطعة")
                if nq <= 0:
                    raise ValueError("الكمية يجب أن تكون أكبر من صفر")
                if nk < 0:
                    raise ValueError("التكلفة لا يمكن أن تكون سالبة")
                ln["qty"], ln["cost"] = nq, nk
                d.destroy(); self.redraw()
            guarded(d, go)
        button(d, "حفظ", save).pack(pady=10)

    def redraw(self):
        self.cart.set_rows([(i, [l["name"], l["color"], l["size"], l["qty"], self.money(l["cost"]),
                                 self.money(l["qty"] * l["cost"])], None) for i, l in enumerate(self.lines)])
        self.total.configure(text=f"إجمالي المشتريات: {self.money(sum(l['qty'] * l['cost'] for l in self.lines))}")

    def save(self):
        def go():
            if not self.lines:
                raise ValueError("أضف صنفاً واحداً على الأقل للقائمة")
            total = sum(l['qty'] * l['cost'] for l in self.lines)
            source = "owner" if self.source.get() == SOURCES["owner"] else "cash"
            cash = self.store.cash_summary()
            warn = (["تنبيه: الإجمالي أكبر من السيولة المسجلة"]
                    if source == "cash" and cash["active"] and total > cash["balance"] + 0.005 else [])
            if not confirm(self, "تأكيد حفظ المشتريات وزيادة المخزون؟", "نعم، احفظ", details=warn + [
                    f"مصدر الدفع: {SOURCES[source]}",
                    f"عدد الأصناف: {len(self.lines)}",
                    f"إجمالي القطع: {sum(l['qty'] for l in self.lines):,}",
                    f"إجمالي التكلفة: {self.money(sum(l['qty'] * l['cost'] for l in self.lines))}"]):
                return
            self.store.add_purchase(self.lines, parse_date(self.date.get(), "تاريخ الشراء"), self.supplier.get(),
                                    source, self.fmap.get(self.fund.get()) if source == "owner" else None)
            self.lines = []; self.redraw()
            self.app.refresh_all(); self.app.sync_excel_async()
            notify(self, "تم حفظ المشتريات وزيادة المخزون", "ok")
        guarded(self, go)

    def refresh(self):
        prods = self.store.list_products()
        self.pmap = {f"{p['name']} — {p['sku']}": p["id"] for p in prods}
        set_combo(self.product, list(self.pmap), True, "")
        new = "إضافة جديدة بقيمة الفاتورة"
        self.fmap = {f"#{f['id']} — {f['fund_date']} — {self.money(f['amount'])}": f["id"]
                     for f in self.store.unlinked_funds()}
        set_combo(self.fund, [new] + list(self.fmap), False, new)
        self.on_source()
        self.hist.set_rows([(r["id"], [r["purchase_date"], r["supplier"], r["product_name"], r["color"], r["size"],
                                       r["qty"], self.money(r["unit_cost"]), self.money(r["qty"] * r["unit_cost"])],
                             None) for r in self.store.purchase_history(limit=300)])


class FullSetDialog(Dialog):
    """'ثري كامل': one row per size for the chosen colour; each row has its own qty/cost and can be removed."""

    def __init__(self, page, pid, product_name, color):
        taken = {l["size"] for l in page.lines if l["product_id"] == pid and l["color"] == color}
        sizes = [s for s in page.store.full_set_sizes(pid) if s not in taken]
        super().__init__(page, "ثري كامل", 660, 640)
        self.page, self.pid, self.pname, self.color, self.sizes = page, pid, product_name, color, sizes
        label(self, f"{product_name} — اللون: {color}", 16, True).pack(fill="x", padx=20, pady=(14, 2))
        label(self, "اكتب كمية وتكلفة كل مقاس. المقاس اللي مش هتشتريه اضغط ✕ بجانبه أو اترك كميته فارغة، "
                    "ولن يتأثر مخزونه.", 12, False, GRAY, wraplength=600).pack(fill="x", padx=20)
        if taken:
            label(self, "مقاسات موجودة بالفعل في القائمة لنفس اللون (لم تُكرَّر): " + "، ".join(sorted(taken)), 12,
                  False, GRAY, wraplength=600).pack(fill="x", padx=20)
        bulk = ctk.CTkFrame(self, fg_color=WHITE, corner_radius=8)
        bulk.pack(fill="x", padx=16, pady=8)
        self.all_qty, self.all_cost = entry(bulk, 90), entry(bulk, 90)
        button(bulk, "تطبيق الكمية على الكل", lambda: self.fill_all(0), "light", 170, 32).pack(side="left", padx=6, pady=8)
        button(bulk, "تطبيق التكلفة على الكل", lambda: self.fill_all(1), "light", 180, 32).pack(side="left", padx=6)
        self.all_cost.pack(side="right", padx=4); label(bulk, "تكلفة موحدة", 12).pack(side="right")
        self.all_qty.pack(side="right", padx=4); label(bulk, "كمية موحدة", 12).pack(side="right")
        hdr = ctk.CTkFrame(self, fg_color="transparent"); hdr.pack(fill="x", padx=24)
        for txt, w in (("المقاس", 90), ("الكمية", 110), ("تكلفة القطعة", 130)):
            label(hdr, txt, 12, True, GRAY, width=w).pack(side="right", padx=4)
        self.scroll = ctk.CTkScrollableFrame(self, fg_color=WHITE, height=250)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=4)
        self.rows = []                                   # [(size, frame, qty_entry, cost_entry)]
        for s in self.sizes:
            self.add_row(s)
        extra = ctk.CTkFrame(self, fg_color="transparent"); extra.pack(pady=2)
        self.new_size = combo(extra, SIZES, 110, editable=True); self.new_size.set("")
        button(extra, "+ إضافة مقاس", self.add_extra, "light", 130, 32).pack(side="right", padx=6)
        self.new_size.pack(side="right")
        row = ctk.CTkFrame(self, fg_color="transparent"); row.pack(pady=8)
        button(row, "إضافة للقائمة", self.confirm_set, width=160).pack(side="right", padx=6)
        button(row, "إلغاء", self.destroy, "light", width=110).pack(side="right", padx=6)

    def add_row(self, size):
        if any(r[0] == size for r in self.rows):
            return
        fr = ctk.CTkFrame(self.scroll, fg_color="transparent"); fr.pack(fill="x", pady=2)
        q, k = entry(fr, 110), entry(fr, 130)
        if self.page.qty.get().strip():
            q.insert(0, self.page.qty.get().strip())
        if self.page.cost.get().strip():
            k.insert(0, self.page.cost.get().strip())
        item = (size, fr, q, k)
        label(fr, size, 14, True, width=90).pack(side="right", padx=4)
        q.pack(side="right", padx=4); k.pack(side="right", padx=4)
        button(fr, "✕", lambda it=item: self.remove(it), "ghost", 36, 30).pack(side="left", padx=6)
        self.rows.append(item)

    def remove(self, item):
        if item in self.rows:
            self.rows.remove(item)
            item[1].destroy()

    def add_extra(self):
        s = self.new_size.get().strip()
        if s:
            self.add_row(s)
            self.new_size.set("")

    def fill_all(self, which):
        def go():
            src = self.all_qty if which == 0 else self.all_cost
            v = parse_int(src.get(), "الكمية") if which == 0 else parse_number(src.get(), "التكلفة")
            if v < 0:
                raise ValueError("القيمة لا يمكن أن تكون سالبة")
            for _, _, q, k in self.rows:
                tgt = q if which == 0 else k
                tgt.delete(0, "end"); tgt.insert(0, fnum(v))
        guarded(self, go)

    def confirm_set(self):
        def go():
            new, skipped = [], 0
            for size, _, q, k in self.rows:
                qty = parse_int(q.get(), f"كمية المقاس {size}", True, 0)
                if qty < 0:
                    raise ValueError(f"كمية المقاس {size} لا يمكن أن تكون سالبة")
                if qty == 0:
                    skipped += 1
                    continue
                if not k.get().strip():
                    raise ValueError(f"أدخل تكلفة القطعة للمقاس {size}")
                cost = parse_number(k.get(), f"تكلفة المقاس {size}")
                if cost < 0:
                    raise ValueError(f"تكلفة المقاس {size} لا يمكن أن تكون سالبة")
                new.append({"product_id": self.pid, "name": self.pname, "color": self.color, "size": size,
                            "qty": qty, "cost": cost})
            if not new:
                raise ValueError("اكتب كمية لمقاس واحد على الأقل (المقاسات بدون كمية لا تُضاف)")
            self.page.lines.extend(new)
            self.page.redraw()
            self.destroy()
            if skipped:
                notify(self.page, f"تمت إضافة {len(new)} مقاس. تم تجاهل {skipped} مقاس بدون كمية.", "ok")
        guarded(self, go)


# ====================================================================== sale (POS)
class SalePage(Page):
    title = "بيع جديد"
    subtitle = "أضف الأصناف للسلة ثم أتمم البيع"

    def build(self):
        self.cart = []
        self.pmap = {}
        self.cmap = {}                  # customer label -> id
        self.customer_id = None
        self._paid_touched = False      # False: the "paid" box follows the total (paid in full)
        wrap = ctk.CTkFrame(self.body, fg_color="transparent"); wrap.pack(fill="both", expand=True)
        wrap.grid_columnconfigure(0, weight=3); wrap.grid_columnconfigure(1, weight=2)
        wrap.grid_rowconfigure(0, weight=1)
        # right: picker
        pick = ctk.CTkFrame(wrap, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        pick.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        label(pick, "اختيار الصنف", 16, True).grid(row=0, column=0, columnspan=2, sticky="e", padx=14, pady=10)
        self.search = entry(pick, 250, "ابحث بالاسم أو الكود")
        self.search.bind("<KeyRelease>", lambda e: self.fill_products())
        self.product = combo(pick, [""], 250, command=lambda _: self.on_product())
        self.color = combo(pick, [""], 250, command=lambda _: self.on_color())
        self.size = combo(pick, [""], 250, command=lambda _: self.on_size())
        self.qty = entry(pick, 250); self.qty.insert(0, "1")
        self.price = entry(pick, 250)
        for t in (self.qty, self.price):
            t.bind("<KeyRelease>", lambda e: self.calc())
        form_row(pick, "بحث", self.search, 1); form_row(pick, "المنتج", self.product, 2)
        form_row(pick, "اللون", self.color, 3); form_row(pick, "المقاس", self.size, 4)
        form_row(pick, "الكمية", self.qty, 5); form_row(pick, "سعر القطعة", self.price, 6)
        self.avail = label(pick, "", 13, True, GREEN)
        self.avail.grid(row=7, column=0, columnspan=2, sticky="e", padx=14)
        self.line_total = label(pick, "", 15, True)
        self.line_total.grid(row=8, column=0, columnspan=2, sticky="e", padx=14, pady=4)
        button(pick, "إضافة للسلة", self.add_to_cart, width=250).grid(row=9, column=0, columnspan=2, pady=12, padx=14,
                                                                       sticky="e")
        # left: cart
        cartf = ctk.CTkFrame(wrap, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        cartf.grid(row=0, column=0, sticky="nsew")
        label(cartf, "سلة البيع", 16, True).pack(fill="x", padx=14, pady=10)
        self.table = Table(cartf, [("name", "المنتج", 180, "e"), ("color", "اللون", 70, "center"),
                                   ("size", "المقاس", 60, "center"), ("qty", "الكمية", 60, "center"),
                                   ("price", "السعر", 90, "center"), ("tot", "الإجمالي", 100, "center")], 8)
        self.table.pack(fill="both", expand=True, padx=10)
        extra = ctk.CTkFrame(cartf, fg_color="transparent"); extra.pack(fill="x", padx=10, pady=6)
        self.discount = entry(extra, 120); self.discount.insert(0, "0")
        self.expense = entry(extra, 120); self.expense.insert(0, "0")
        for t_ in (self.discount, self.expense):
            t_.bind("<KeyRelease>", lambda e: self.totals())
        form_row(extra, "الخصم", self.discount, 0, 0, 3); form_row(extra, "مصروفات إضافية", self.expense, 0, 1, 3)
        cb = ctk.CTkFrame(cartf, fg_color=LIGHT, corner_radius=10)
        cb.pack(fill="x", padx=10, pady=(2, 6))
        label(cb, "العميل (اختياري — اتركه «بدون عميل» للبيع السريع)", 13, True).grid(
            row=0, column=0, columnspan=4, sticky="e", padx=10, pady=(8, 2))
        self.cust_search = entry(cb, 170, "بحث بالاسم أو الهاتف")
        self.cust_search.bind("<KeyRelease>", lambda e: self.fill_customers())
        self.cust_combo = combo(cb, [NO_CUSTOMER], 250, command=lambda _: self.on_customer())
        button(cb, "+ عميل جديد", self.new_customer, "light", 120, 34).grid(row=1, column=0, padx=6, pady=4)
        self.cust_combo.grid(row=1, column=1, padx=6, pady=4)
        self.cust_search.grid(row=1, column=2, padx=6, pady=4)
        self.cust_info = label(cb, "بيع سريع بدون تسجيل عميل", 12, False, MUTED)
        self.cust_info.grid(row=2, column=0, columnspan=3, sticky="e", padx=10)
        self.paid = entry(cb, 120)
        self.paid.bind("<KeyRelease>", lambda e: self.paid_edited())
        self.method = combo(cb, PAYMENT_METHODS, 150)
        self.method.set("نقدي")
        form_row(cb, "المدفوع", self.paid, 3, 0, 4); form_row(cb, "طريقة الدفع", self.method, 3, 1, 4)
        self.remaining = label(cb, "", 14, True)
        self.remaining.grid(row=4, column=1, columnspan=2, sticky="e", padx=10, pady=(0, 8))
        button(cb, "دفع كامل", self.pay_full, "ghost", 100, 30).grid(row=4, column=0, padx=6, pady=(0, 8))
        self.sum_lbl = label(cartf, "", 13, False, MUTED); self.sum_lbl.pack(fill="x", padx=14)
        self.net_lbl = label(cartf, "", 28, True); self.net_lbl.pack(fill="x", padx=14, pady=(0, 4))
        row = ctk.CTkFrame(cartf, fg_color="transparent"); row.pack(fill="x", padx=10, pady=10)
        button(row, "إتمام البيع", self.checkout, width=180, height=44).pack(side="right")
        button(row, "حذف السطر", self.del_line, "light", 110).pack(side="right", padx=6)
        button(row, "تفريغ السلة", self.clear, "ghost", 110).pack(side="right")

    # picker logic ------------------------------------------------------------
    def fill_products(self):
        prods = self.store.list_products(self.search.get())
        self.pmap = {f"{p['name']} — {p['sku']}": p for p in prods}
        set_combo(self.product, list(self.pmap), False, next(iter(self.pmap), ""))
        self.on_product()

    def variants_of(self):
        p = self.pmap.get(self.product.get())
        return (p, [v for v in self.store.product_variants(p["id"])]) if p else (None, [])

    def in_cart(self, vid):
        return sum(c["qty"] for c in self.cart if c["variant_id"] == vid)

    def on_product(self):
        p, vs = self.variants_of()
        colors = []
        for v in vs:
            if v["qty"] - self.in_cart(v["id"]) > 0 and v["color"] not in colors:
                colors.append(v["color"])
        set_combo(self.color, colors, False, colors[0] if colors else "")
        if p:
            self.price.delete(0, "end"); self.price.insert(0, fnum(p['retail_price']))
        self.on_color()

    def on_color(self):
        p, vs = self.variants_of()
        sizes = [v["size"] for v in vs if v["color"] == self.color.get() and v["qty"] - self.in_cart(v["id"]) > 0]
        set_combo(self.size, sizes, False, sizes[0] if sizes else "")
        self.on_size()

    def current_variant(self):
        p, vs = self.variants_of()
        for v in vs:
            if v["color"] == self.color.get() and v["size"] == self.size.get():
                return p, v
        return p, None

    def on_size(self):
        p, v = self.current_variant()
        if v:
            left = v["qty"] - self.in_cart(v["id"])
            self.avail.configure(text=f"المتاح في المخزون: {left} قطعة", text_color=GREEN if left > 2 else RED)
        else:
            self.avail.configure(text="لا يوجد مخزون متاح لهذا الاختيار" if p else "", text_color=RED)
        self.calc()

    def calc(self):
        try:
            self.line_total.configure(text="الإجمالي: " + self.money(parse_int(self.qty.get()) *
                                                                       parse_number(self.price.get())))
        except ValueError:
            self.line_total.configure(text="")

    def add_to_cart(self):
        def go():
            p, v = self.current_variant()
            if not v:
                raise ValueError("اختر المنتج واللون والمقاس")
            qty = parse_int(self.qty.get(), "الكمية")
            price = parse_number(self.price.get(), "سعر القطعة")
            if qty <= 0:
                raise ValueError("الكمية يجب أن تكون أكبر من صفر")
            if price < 0:
                raise ValueError("السعر لا يمكن أن يكون سالباً")
            left = v["qty"] - self.in_cart(v["id"])
            if qty > left:
                raise ValueError(f"المتاح من هذا الصنف {left} قطعة فقط")
            for c in self.cart:
                if c["variant_id"] == v["id"] and abs(c["price"] - price) > 1e-9:
                    raise ValueError("هذا الصنف في السلة بسعر مختلف. احذف السطر القديم أولاً")
            for c in self.cart:
                if c["variant_id"] == v["id"]:
                    c["qty"] += qty
                    break
            else:
                self.cart.append({"variant_id": v["id"], "name": p["name"], "color": v["color"], "size": v["size"],
                                  "qty": qty, "price": price})
            self.qty.delete(0, "end"); self.qty.insert(0, "1")
            self.redraw(); self.on_size()
        guarded(self, go)

    def redraw(self):
        self.table.set_rows([(i, [c["name"], c["color"], c["size"], c["qty"], self.money(c["price"]),
                                  self.money(c["qty"] * c["price"])], None) for i, c in enumerate(self.cart)])
        self.totals()

    def totals(self):
        sub = sum(c["qty"] * c["price"] for c in self.cart)
        try:
            disc = parse_number(self.discount.get(), "الخصم", True, 0)
        except ValueError:
            disc = 0
        net = sub - disc
        self.sum_lbl.configure(text=f"المجموع: {self.money(sub)}   |   الخصم: {self.money(disc)}")
        self.net_lbl.configure(text=f"المطلوب: {self.money(net)}")
        if not self._paid_touched:                      # default: the customer pays everything
            self.paid.delete(0, "end"); self.paid.insert(0, fnum(max(net, 0)))
        self.update_remaining(net)

    def update_remaining(self, net):
        try:
            paid = parse_number(self.paid.get(), "المدفوع", True, 0)
        except ValueError:
            paid = 0
        rem = net - paid
        if rem > 0.004:
            self.remaining.configure(text=f"المتبقي على العميل: {self.money(rem)}", text_color=RED)
        elif rem < -0.004:
            self.remaining.configure(text="المدفوع أكبر من المطلوب", text_color=RED)
        else:
            self.remaining.configure(text="مسدد بالكامل", text_color=GREEN)

    def paid_edited(self):
        self._paid_touched = True
        self.totals()

    def pay_full(self):
        self._paid_touched = False
        self.totals()

    # ---- customer -------------------------------------------------------------------
    def fill_customers(self):
        q = self.cust_search.get().strip()
        rows = self.store.list_customers(q)[:60]
        self.cmap = {f"{r['name']} — {r['phone']}": r["id"] for r in rows}
        if not q and self.customer_id and self.customer_id not in self.cmap.values():
            c = self.store.get_customer(self.customer_id)
            if c:
                self.cmap = {f"{c['name']} — {c['phone']}": c["id"], **self.cmap}
        cur = next((k for k, v in self.cmap.items() if v == self.customer_id), None)
        pick = cur or (next(iter(self.cmap)) if q and self.cmap else NO_CUSTOMER)
        set_combo(self.cust_combo, [NO_CUSTOMER] + list(self.cmap), False, pick)
        self.on_customer()

    def on_customer(self):
        self.customer_id = self.cmap.get(self.cust_combo.get())
        if self.customer_id:
            s = self.store.customer_summary(self.customer_id)
            txt = f"{CUSTOMER_KINDS[s['kind']]} • {s['n_invoices']} فاتورة"
            if s["total_due"] > 0.004:
                txt += f" • مستحق عليه {self.money(s['total_due'])}"
        else:
            txt = "بيع سريع بدون تسجيل عميل"
        self.cust_info.configure(text=txt)
        self.totals()

    def select_customer(self, cid):
        self.cust_search.delete(0, "end")
        self.customer_id = cid
        self.fill_customers()

    def new_customer(self):
        from .customers_ui import CustomerDialog
        q = self.cust_search.get().strip()
        CustomerDialog(self, on_done=self.select_customer, phone=q if sum(ch.isdigit() for ch in q) >= 3 else "")

    def del_line(self):
        i = self.table.selected()
        if i is not None:
            self.cart.pop(int(i)); self.redraw(); self.on_size()

    def clear(self):
        self.cart = []; self.redraw(); self.on_size()

    def checkout(self):
        def go():
            if not self.cart:
                raise ValueError("السلة فارغة")
            disc = parse_number(self.discount.get(), "الخصم", True, 0)
            net = sum(c["qty"] * c["price"] for c in self.cart) - disc
            paid = parse_number(self.paid.get(), "المبلغ المدفوع", True, 0)
            if net - paid > 0.004 and not self.customer_id:
                raise ValueError("المتبقي لا يُسجَّل إلا على عميل مسجل. اختر عميلاً أو ادفع كامل المبلغ")
            sid = self.store.create_sale(
                [{"variant_id": c["variant_id"], "qty": c["qty"], "price": c["price"]} for c in self.cart],
                discount=disc, extra_expense=parse_number(self.expense.get(), "المصروفات", True, 0),
                customer_id=self.customer_id, paid=paid, payment_method=self.method.get())
            self.cart = []
            for t_, v in ((self.discount, "0"), (self.expense, "0"), (self.cust_search, "")):
                t_.delete(0, "end"); t_.insert(0, v)
            self.customer_id, self._paid_touched = None, False
            self.method.set("نقدي")
            self.fill_customers(); self.redraw()
            self.app.refresh_all(); self.app.sync_excel_async()
            self.sale_done(sid)
        guarded(self, go)

    def sale_done(self, sid):
        """The sale is already saved. Printing is optional and can also be done later from the sales history."""
        d = Dialog(self, "تم البيع", 700, 310)
        label(d, f"تم تسجيل الفاتورة رقم {fmt_sale_id(sid)}", 16, True, GREEN).pack(fill="x", padx=22, pady=(26, 14))
        row = ctk.CTkFrame(d, fg_color="transparent"); row.pack(pady=6)
        button(row, "طباعة الإيصال", lambda: print_sale(d, self.app, sid), width=130).pack(side="right", padx=4)
        button(row, "معاينة", lambda: ReceiptPreview(d, self.app, sid), "light", 100).pack(side="right", padx=4)
        button(row, "حفظ PDF", lambda: save_pdf_sale(d, self.app, sid), "light", 110).pack(side="right", padx=4)
        button(row, "حفظ PNG", lambda: save_png_sale(d, self.app, sid), "light", 110).pack(side="right", padx=4)
        button(row, "إغلاق", d.destroy, "ghost", 90).pack(side="right", padx=4)
        row2 = ctk.CTkFrame(d, fg_color="transparent"); row2.pack(pady=(10, 4))
        button(row2, "إرسال الفاتورة واتساب", lambda: send_whatsapp(d, self.app, sid), width=260).pack()

    def refresh(self):
        self.fill_products(); self.fill_customers(); self.redraw()


# ====================================================================== sales history
class ReturnDialog(Dialog):
    def __init__(self, page, sale_id):
        lines = [l for l in page.store.sale_lines(sale_id) if l["eff_qty"] > 0]
        super().__init__(page, f"إرجاع من فاتورة {fmt_sale_id(sale_id)}", 640, 120 + 46 * len(lines) + 120)
        self.page, self.lines, self.ents = page, lines, []
        if not lines:
            label(self, "لا توجد قطع قابلة للإرجاع في هذه الفاتورة", 14, True).pack(pady=40)
            return
        label(self, "اكتب عدد القطع المرتجعة لكل صنف (اتركه 0 لما لا يُرجع)", 13, True).pack(fill="x", padx=20, pady=12)
        for l in lines:
            r = ctk.CTkFrame(self, fg_color=WHITE); r.pack(fill="x", padx=20, pady=3)
            label(r, f"{l['product_name']} ({l['color']} / {l['size']}) — المتاح للإرجاع: {l['eff_qty']}", 13
                  ).pack(side="right", padx=8, pady=6)
            e = entry(r, 70); e.insert(0, "0"); e.pack(side="left", padx=8)
            self.ents.append(e)
        self.reason = entry(self, 300, "سبب الإرجاع"); self.reason.pack(pady=10)
        button(self, "تأكيد الإرجاع", self.go, "danger", 160).pack(pady=6)

    def go(self):
        def run():
            todo = []
            for l, e in zip(self.lines, self.ents):
                q = parse_int(e.get(), "الكمية المرتجعة", True, 0)
                if q < 0 or q > l["eff_qty"]:
                    raise ValueError(f"الكمية المرتجعة لـ {l['product_name']} يجب أن تكون بين 0 و {l['eff_qty']}")
                if q:
                    todo.append((l["line_id"], q))
            if not todo:
                raise ValueError("لم تحدد أي كمية للإرجاع")
            if not confirm(self, "تأكيد إرجاع الأصناف؟", "نعم، أرجِع", danger=True, details=[
                    f"عدد القطع المرتجعة: {sum(q for _, q in todo)}",
                    "ستعود القطع للمخزون ويُخصم مبلغها من المبيعات والأرباح"]):
                return
            total, when = 0, now_str()
            for lid, q in todo:
                total += self.page.store.return_item(lid, q, self.reason.get(), when)
            self.destroy()
            self.page.app.refresh_all(); self.page.app.sync_excel_async()
            notify(self.page, f"تم الإرجاع وإعادة القطع للمخزون. المبلغ المسترد: {self.page.money(total)}", "ok")
        guarded(self, run)


class SalesHistoryPage(Page):
    title = "سجل المبيعات"
    subtitle = "ابحث في الفواتير، اطبع الإيصال، أو أرجِع أصناف"

    def build(self):
        bar = ctk.CTkFrame(self.body, fg_color="transparent"); bar.pack(fill="x", pady=(0, 8))
        self.search = entry(bar, 230, "بحث: رقم، عميل، منتج، كود"); self.d1 = entry(bar, 120, "من 2026-01-01")
        self.d2 = entry(bar, 120, "إلى 2026-12-31")
        for w in (self.search, self.d1, self.d2):
            w.pack(side="right", padx=4)
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        button(bar, "بحث", self.refresh, "light", 80).pack(side="right", padx=4)
        bar2 = ctk.CTkFrame(self.body, fg_color="transparent"); bar2.pack(fill="x", pady=(0, 8))
        button(bar2, "معاينة / طباعة / حفظ", self.receipt, "light", 190).pack(side="right", padx=4)
        button(bar2, "بيانات العميل (ربط بعميل)", self.link_customer, width=210).pack(side="right", padx=4)
        button(bar2, "تسجيل دفعة", self.pay, "light", 130).pack(side="right", padx=4)
        button(bar2, "إرجاع أصناف", self.do_return, "danger", 140).pack(side="right", padx=4)
        label(bar2, "اختر فاتورة أو أكثر (Ctrl / Shift للاختيار المتعدد) ثم «بيانات العميل»", 12, False, MUTED).pack(side="left")
        self.table = Table(self.body, [("id", "رقم", 80, "center"), ("date", "التاريخ والوقت", 190, "center"),
                                       ("cust", "العميل", 120, "center"), ("qty", "القطع", 55, "center"),
                                       ("total", "الإجمالي", 100, "center"), ("paid", "المدفوع", 95, "center"),
                                       ("due", "المتبقي", 95, "center"), ("net", "صافي الربح", 100, "center"),
                                       ("st", "الحالة", 90, "center")], 9, multi=True)
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self.detail())
        self.det = Table(self.body, [("name", "المنتج", 200, "e"), ("color", "اللون", 80, "center"),
                                     ("size", "المقاس", 70, "center"), ("qty", "الكمية", 60, "center"),
                                     ("ret", "مرتجع", 60, "center"), ("price", "السعر", 90, "center"),
                                     ("cost", "التكلفة", 90, "center"), ("net", "الربح", 100, "center")], 5)
        self.det.pack(fill="x", pady=(8, 0))

    def refresh(self):
        def dt_or_none(e):
            t = e.get().strip()
            return parse_date(t) if t else None
        try:
            rows = self.store.sales_history(self.search.get(), dt_or_none(self.d1), dt_or_none(self.d2))
        except ValueError as ex:
            return notify(self, str(ex), "error")
        self.table.set_rows([(r["id"], [fmt_sale_id(r["id"]), fmt_datetime(r["sale_date"]), r["customer_name"],
                                        r["eff_qty"], self.money(r["payable"]), self.money(r["paid"]),
                                        self.money(r["due"]), self.money(r["net"]),
                                        "مرتجع كلي" if r["eff_qty"] == 0 else ("مرتجع جزئي" if r["returned"] else "مكتمل")],
                              "low" if (r["eff_qty"] == 0 or r["due"] > 0.004) else None) for r in rows])
        self.det.set_rows([])

    def detail(self):
        sid = self.table.selected()
        if sid:
            self.det.set_rows([(l["line_id"], [l["product_name"], l["color"], l["size"], l["qty"], l["returned_qty"],
                                               self.money(l["unit_price"]), self.money(l["unit_cost"]),
                                               self.money(l["net"])], None) for l in self.store.sale_lines(int(sid))])

    def need(self):
        sid = self.table.selected()
        if not sid:
            notify(self, "اختر عملية بيع من الجدول أولاً")
        return int(sid) if sid else None

    def receipt(self):
        sid = self.need()
        if sid:
            ReceiptPreview(self, self.app, sid)

    def pay(self):
        sid = self.need()
        if sid:
            from .customers_ui import PaymentDialog
            PaymentDialog(self, sid)

    def link_customer(self):
        ids = self.table.selected_all()
        if not ids:
            return notify(self, "اختر فاتورة أو أكثر من الجدول أولاً (Ctrl أو Shift للاختيار المتعدد)")
        from .customers_ui import InvoiceCustomerDialog
        InvoiceCustomerDialog(self, [int(i) for i in ids])

    def do_return(self):
        sid = self.need()
        if sid:
            ReturnDialog(self, sid)


# ====================================================================== financial reports
class ReportsPage(Page):
    title = "التقارير المالية"
    subtitle = "الإيرادات والتكلفة والأرباح، وقيمة المخزون الحالية"

    def build(self):
        bar = ctk.CTkFrame(self.body, fg_color="transparent"); bar.pack(fill="x")
        self.d1 = entry(bar, 120); self.d2 = entry(bar, 120)
        self.d1.pack(side="right", padx=4); label(bar, "من", 12).pack(side="right")
        self.d2.pack(side="right", padx=4); label(bar, "إلى", 12).pack(side="right")
        for t in ("اليوم", "الأسبوع", "الشهر", "السنة", "الكل"):
            button(bar, t, lambda t=t: self.quick(t), "light", 80, 34).pack(side="left", padx=3)
        button(bar, "عرض", self.refresh, width=80, height=34).pack(side="right", padx=8)
        self.cards = {}
        g = ctk.CTkFrame(self.body, fg_color="transparent"); g.pack(fill="x", pady=8)
        names = [("net", "صافي الربح"), ("gross", "الربح الإجمالي"), ("revenue", "إجمالي الإيرادات"),
                 ("discount", "الخصومات"), ("cogs", "تكلفة البضاعة المباعة"), ("items", "القطع المباعة"),
                 ("avg", "متوسط ربح القطعة"), ("purchases", "مشتريات الفترة"),
                 ("stock_value", "قيمة المخزون الحالية (بالتكلفة)"),
                 ("general", "المصروفات الإضافية"), ("owner", "أموال أضافها المالك")]
        for i, (k, ttl) in enumerate(names):
            c = Card(g, ttl, dark=(i == 0), small=(i > 0)); c.grid(row=i // 4, column=3 - i % 4, padx=5, pady=5, sticky="nsew")
            self.cards[k] = c
        for j in range(4):
            g.grid_columnconfigure(j, weight=1, uniform="r")
        self.tabs = ctk.CTkSegmentedButton(self.body, values=["حسب المنتج", "حسب الفئة", "حسب الشهر", "حسب اليوم"],
                                           font=F(13, True), command=lambda _: self.fill(), selected_color=BLACK,
                                           selected_hover_color=DARK, unselected_color=WHITE, text_color=DARK)
        self.tabs.set("حسب المنتج"); self.tabs.pack(anchor="e", pady=4)
        self.table = Table(self.body, [("k", "البند", 220, "e"), ("qty", "القطع", 70, "center"),
                                       ("rev", "الإيراد", 120, "center"), ("cogs", "التكلفة", 120, "center"),
                                       ("disc", "الخصم", 100, "center"), ("exp", "مصروفات", 100, "center"),
                                       ("net", "صافي الربح", 120, "center")], 8)
        self.table.pack(fill="both", expand=True)
        self.chart = BarChart(self.body, 170); self.chart.pack(fill="x", pady=(8, 0))
        self.quick("الشهر", False)

    def quick(self, name, go=True):
        a, b = period_range(name)
        for e, v in ((self.d1, a if a > "0001" else "2000-01-01"), (self.d2, b if b < "9999" else today_str())):
            e.delete(0, "end"); e.insert(0, v)
        if go:
            self.refresh()

    def rng(self):
        return parse_date(self.d1.get(), "تاريخ البداية"), parse_date(self.d2.get(), "تاريخ النهاية")

    def refresh(self):
        try:
            a, b = self.rng()
        except ValueError as ex:
            return notify(self, str(ex), "error")
        s = self.store.summary(a, b)
        c = self.cards
        c["revenue"].set(self.money(s["revenue"])); c["discount"].set(self.money(s["discount"]))
        c["cogs"].set(self.money(s["cogs"])); c["gross"].set(self.money(s["gross"]))
        c["net"].set(self.money(s["net_final"]), "بعد الخصم وكل المصروفات", "bad" if s["net_final"] < 0 else "good")
        c["general"].set(self.money(s["general_expenses"]), "الجدول بالأسفل لا يوزعها على المنتجات")
        c["owner"].set(self.money(s["owner_funds"]), "ليست إيراداً ولا ربحاً")
        c["purchases"].set(self.money(s["paid_purchases"]), "بدون الرصيد الافتتاحي")
        c["stock_value"].set(self.money(self.store.stock_value()), "المخزون الحالي (لا يتأثر بالفترة)")
        c["items"].set(f"{s['items']:,}", f"{s['n_sales']} عملية بيع"); c["avg"].set(self.money(s["avg_profit_per_item"]))
        self.fill()

    def fill(self):
        try:
            a, b = self.rng()
        except ValueError:
            return
        fn = {"حسب المنتج": self.store.profit_by_product, "حسب الفئة": self.store.profit_by_category,
              "حسب الشهر": self.store.profit_by_month, "حسب اليوم": self.store.profit_by_date}[self.tabs.get()]
        rows = fn(a, b)
        self.table.set_rows([(i, [r["k"], r["qty"], self.money(r["revenue"]), self.money(r["cogs"]),
                                  self.money(r["discount"]), self.money(r["expense"]), self.money(r["net"])],
                              "bad" if r["net"] < 0 else None) for i, r in enumerate(rows)])
        daily = list(reversed(self.store.profit_by_date(a, b)))[-20:]
        self.chart.set([(r["k"][5:], r["net"]) for r in daily], "صافي الربح اليومي")


# ====================================================================== excel
class ExcelPage(Page):
    title = "تقارير Excel"
    subtitle = "ملف التقرير الرئيسي وتصدير تقرير لفترة محددة"

    def build(self):
        card = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        card.pack(fill="x")
        label(card, "ملف التقرير الرئيسي (يتحدث تلقائياً بعد كل عملية بيع أو شراء)", 14, True).pack(fill="x", padx=18, pady=(16, 4))
        self.path_lbl = label(card, "", 12, False, GRAY); self.path_lbl.pack(fill="x", padx=18)
        self.status = label(card, "", 13, True); self.status.pack(fill="x", padx=18, pady=8)
        row = ctk.CTkFrame(card, fg_color="transparent"); row.pack(fill="x", padx=14, pady=(0, 16))
        button(row, "تحديث ملف Excel الآن", lambda: self.app.sync_excel_async(True), width=190).pack(side="right", padx=4)
        button(row, "فتح الملف", self.open_file, "light", 120).pack(side="right", padx=4)
        button(row, "فتح المجلد", lambda: open_path(self.app.paths.reports), "light", 120).pack(side="right", padx=4)
        card2 = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        card2.pack(fill="x", pady=14)
        label(card2, "تصدير تقرير لفترة محددة", 14, True).pack(fill="x", padx=18, pady=(16, 4))
        r = ctk.CTkFrame(card2, fg_color="transparent"); r.pack(fill="x", padx=14, pady=(4, 16))
        self.d1 = entry(r, 130); self.d2 = entry(r, 130)
        self.d1.insert(0, today_str()[:8] + "01"); self.d2.insert(0, today_str())
        label(r, "من", 13).pack(side="right", padx=4); self.d1.pack(side="right", padx=4)
        label(r, "إلى", 13).pack(side="right", padx=4); self.d2.pack(side="right", padx=4)
        button(r, "تصدير إلى ملف جديد", self.export_range, width=180).pack(side="right", padx=14)
        label(self.body, "ملاحظة: يُعاد إنشاء الملف من قاعدة البيانات في كل مرة، لذلك لا تضيع أي عملية بيع سابقة. "
                         "لا تكتب بياناتك داخل الملف الرئيسي لأنه يُحدَّث تلقائياً؛ انسخ منه لملف آخر إن أردت.",
              12, False, GRAY, wraplength=900).pack(fill="x", pady=6)

    def refresh(self):
        self.path_lbl.configure(text=str(self.app.paths.excel))
        self.status.configure(text=self.app.excel_status[0], text_color=GREEN if self.app.excel_status[1] else RED)

    def open_file(self):
        if not self.app.paths.excel.exists():
            return notify(self, "الملف غير موجود بعد. اضغط «تحديث ملف Excel الآن»")
        open_path(self.app.paths.excel)

    def export_range(self):
        def go():
            a, b = parse_date(self.d1.get(), "من"), parse_date(self.d2.get(), "إلى")
            dest = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                                initialdir=str(self.app.paths.reports),
                                                initialfile=f"VALOR_Report_{a}_{b}.xlsx")
            if dest:
                from ..excel_report import sync_report
                ok, msg = sync_report(self.app.paths.db, dest, a, b)
                notify(self, msg, "ok" if ok else "error")
        guarded(self, go)


# ====================================================================== settings
class SettingsPage(Page):
    title = "الإعدادات"
    subtitle = "بيانات المتجر والنسخ الاحتياطي"

    def build(self):
        card = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        card.pack(fill="x")
        self.name = entry(card, 260); self.cur = entry(card, 200); self.sym_e = entry(card, 120)
        self.low = entry(card, 120)
        form_row(card, "اسم المتجر", self.name, 0, 0, 10); form_row(card, "اسم العملة", self.cur, 0, 1, 10)
        form_row(card, "رمز العملة", self.sym_e, 1, 0, 10); form_row(card, "حد تنبيه النفاد للمنتجات الجديدة", self.low, 1, 1, 10)
        button(card, "حفظ الإعدادات", self.save, width=160).grid(row=2, column=0, columnspan=4, pady=14)
        rc = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        rc.pack(fill="x", pady=(14, 0))
        label(rc, "إعدادات الإيصال (الطابعة الحرارية)", 15, True).grid(row=0, column=0, columnspan=4, sticky="e",
                                                                         padx=14, pady=(12, 0))
        self.r_width = ctk.CTkSegmentedButton(rc, values=["58 مم", "80 مم"], font=F(13, True), selected_color=BLACK,
                                              unselected_color=WHITE, text_color=INK)
        self.r_phone, self.r_addr, self.r_footer = entry(rc, 220), entry(rc, 300), entry(rc, 300)
        self.r_logo = ctk.CTkCheckBox(rc, text="طباعة شعار VALOR أعلى الإيصال", font=F(13), fg_color=BLACK,
                                      hover_color=DARK)
        form_row(rc, "عرض الورق", self.r_width, 1, 0, 8); form_row(rc, "هاتف المحل", self.r_phone, 1, 1, 8)
        form_row(rc, "عنوان المحل", self.r_addr, 2, 0, 8); form_row(rc, "رسالة الشكر", self.r_footer, 2, 1, 8)
        self.r_logo.grid(row=3, column=0, columnspan=4, sticky="e", padx=14)
        rr = ctk.CTkFrame(rc, fg_color="transparent"); rr.grid(row=4, column=0, columnspan=4, pady=10)
        button(rr, "حفظ إعدادات الإيصال", self.save_receipt, width=190).pack(side="right", padx=4)
        button(rr, "معاينة إيصال تجريبي", self.preview_sample, "light", 190).pack(side="right", padx=4)
        b = ctk.CTkFrame(self.body, fg_color=WHITE, corner_radius=12, border_width=1, border_color=LINE)
        b.pack(fill="x", pady=14)
        label(b, "النسخ الاحتياطي واستعادة البيانات", 15, True).pack(fill="x", padx=18, pady=(14, 2))
        label(b, "يحفظ البرنامج نسخة تلقائية كل يوم (آخر 30 يوماً) في مجلد النسخ الاحتياطية.", 12, False, GRAY
              ).pack(fill="x", padx=18)
        r = ctk.CTkFrame(b, fg_color="transparent"); r.pack(fill="x", padx=14, pady=14)
        button(r, "إنشاء نسخة احتياطية الآن", self.backup, width=210).pack(side="right", padx=4)
        button(r, "استعادة من نسخة", self.restore, "danger", 160).pack(side="right", padx=4)
        button(r, "فتح مجلد البيانات", lambda: open_path(self.app.paths.root), "light", 160).pack(side="right", padx=4)
        self.where = label(self.body, "", 12, False, GRAY); self.where.pack(fill="x")

    def refresh(self):
        s = self.store
        for e, k, d in ((self.name, "store_name", "VALOR"), (self.cur, "currency_name", "جنيه مصري"),
                        (self.sym_e, "currency_symbol", "ج.م"), (self.low, "low_stock_default", "3")):
            e.delete(0, "end"); e.insert(0, s.get_setting(k, d))
        self.r_width.set(f"{s.get_setting('receipt_width', '80')} مم")
        for e, k in ((self.r_phone, "store_phone"), (self.r_addr, "store_address"), (self.r_footer, "receipt_footer")):
            e.delete(0, "end"); e.insert(0, s.get_setting(k, ""))
        (self.r_logo.select if s.get_setting("receipt_logo", "1") == "1" else self.r_logo.deselect)()
        self.where.configure(text=f"مكان بياناتك: {self.app.paths.root}")

    def save(self):
        def go():
            n = self.name.get().strip()
            if not n:
                raise ValueError("اسم المتجر مطلوب")
            parse_int(self.low.get(), "حد التنبيه")
            for k, v in (("store_name", n), ("currency_name", self.cur.get().strip() or "جنيه مصري"),
                         ("currency_symbol", self.sym_e.get().strip() or "ج.م"),
                         ("low_stock_default", str(parse_int(self.low.get())))):
                self.store.set_setting(k, v)
            self.app.refresh_all(); self.app.sync_excel_async()
            notify(self, "تم حفظ الإعدادات", "ok")
        guarded(self, go)

    def save_receipt(self, silent=False):
        s = self.store
        s.set_setting("receipt_width", "58" if self.r_width.get().startswith("58") else "80")
        s.set_setting("store_phone", self.r_phone.get().strip())
        s.set_setting("store_address", self.r_addr.get().strip())
        s.set_setting("receipt_footer", self.r_footer.get().strip())
        s.set_setting("receipt_logo", "1" if self.r_logo.get() else "0")
        if not silent:
            notify(self, "تم حفظ إعدادات الإيصال", "ok")

    def preview_sample(self):
        self.save_receipt(silent=True)
        ReceiptPreview(self, self.app, None)

    def backup(self):
        def go():
            dest = filedialog.asksaveasfilename(defaultextension=".db", filetypes=[("نسخة VALOR", "*.db")],
                                                initialdir=str(self.app.paths.backups),
                                                initialfile=f"VALOR_backup_{dt.datetime.now():%Y%m%d_%H%M}.db")
            if dest:
                self.store.backup_to(dest)
                notify(self, "تم إنشاء النسخة الاحتياطية بنجاح", "ok")
        guarded(self, go)

    def restore(self):
        def go():
            src = filedialog.askopenfilename(filetypes=[("نسخة VALOR", "*.db")], initialdir=str(self.app.paths.backups))
            if not src:
                return
            if not confirm(self, "ستُستبدل كل بيانات البرنامج الحالية بالنسخة المختارة.\nسيُحفظ نسخة أمان من بياناتك "
                                 "الحالية أولاً. هل تريد المتابعة؟", "نعم، استعد", danger=True):
                return
            self.store.restore_from(src, self.app.paths.backups)
            self.app.refresh_all(); self.app.sync_excel_async()
            notify(self, "تمت استعادة البيانات بنجاح", "ok")
        guarded(self, go)
