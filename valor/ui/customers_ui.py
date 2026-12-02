"""Customers: list, add/edit dialog, customer page (all invoices), payments."""
import customtkinter as ctk

from ..arabic import fmt_date, fmt_datetime, fmt_money, fmt_sale_id, fnum, parse_number
from ..db import CUSTOMER_KINDS, PAYMENT_METHODS, ValidationError
from .pages import Page, guarded
from .receipts_ui import ReceiptPreview
from .widgets import (BLACK, DARK, GRAY, INK, LINE, MUTED, RED, WHITE, Card, Dialog, F, Strip, Table, button,
                      combo, confirm, entry, form_row, label, notify, section, set_combo)

GOVERNORATES = ["القاهرة", "الجيزة", "الإسكندرية", "الدقهلية", "البحيرة", "الفيوم", "الغربية", "الإسماعيلية",
                "المنوفية", "المنيا", "القليوبية", "الوادي الجديد", "السويس", "الشرقية", "دمياط", "أسوان", "أسيوط",
                "بني سويف", "بورسعيد", "جنوب سيناء", "كفر الشيخ", "مطروح", "الأقصر", "قنا", "شمال سيناء", "سوهاج",
                "البحر الأحمر"]
KIND_AR = {"local": "محلي", "shipping": "شحن"}
KIND_KEY = {v: k for k, v in KIND_AR.items()}


def seg(parent, values, command=None):
    s = ctk.CTkSegmentedButton(parent, values=values, command=command, font=F(13, True), selected_color=BLACK,
                               selected_hover_color=DARK, unselected_color=WHITE, text_color=INK)
    return s


class CustomerDialog(Dialog):
    """Add (or edit) a customer. If the typed phone already belongs to someone, offers to use that customer."""

    def __init__(self, page, customer_id=None, on_done=None, phone=""):
        super().__init__(page, "تعديل عميل" if customer_id else "عميل جديد", 720, 660)
        self.page, self.store, self.cid, self.on_done, self.found = page, page.store, customer_id, on_done, None
        c = self.store.get_customer(customer_id) if customer_id else None
        f = ctk.CTkFrame(self, fg_color=WHITE, corner_radius=12)
        f.pack(fill="x", padx=16, pady=(14, 6))
        self.name, self.phone = entry(f, 250), entry(f, 220)
        self.kind = seg(f, ["محلي", "شحن"], self.on_kind)
        self.kind.set("محلي")
        form_row(f, "اسم العميل", self.name, 0, 0)
        form_row(f, "رقم الهاتف", self.phone, 0, 1)
        form_row(f, "نوع العميل", self.kind, 1, 0)
        self.hint = label(f, "", 12, True, RED)
        self.hint.grid(row=2, column=0, columnspan=4, sticky="e", padx=10)
        self.use_btn = button(f, "اختيار هذا العميل", self.use_existing, "light", 160, 32)
        self.use_btn.grid(row=2, column=0, padx=10)
        self.use_btn.grid_remove()
        self.ship = ctk.CTkFrame(f, fg_color="transparent")
        self.ship.grid(row=3, column=0, columnspan=4, sticky="e")
        self.phone2, self.city, self.area = entry(self.ship, 220), entry(self.ship, 220), entry(self.ship, 250)
        self.gov = combo(self.ship, GOVERNORATES, 220, editable=True)
        self.gov.set("")
        self.address, self.delivery = entry(self.ship, 250), entry(self.ship, 220)
        form_row(self.ship, "المحافظة", self.gov, 0, 0); form_row(self.ship, "المدينة أو المركز", self.city, 0, 1)
        form_row(self.ship, "المنطقة أو الشارع", self.area, 1, 0); form_row(self.ship, "هاتف إضافي (اختياري)", self.phone2, 1, 1)
        form_row(self.ship, "العنوان بالتفصيل", self.address, 2, 0); form_row(self.ship, "علامة مميزة / ملاحظات التوصيل", self.delivery, 2, 1)
        self.notes = entry(f, 250, "اختياري")
        form_row(f, "ملاحظات", self.notes, 4, 0)
        if c:
            self.name.insert(0, c["name"]); self.phone.insert(0, c["phone"]); self.kind.set(KIND_AR[c["kind"]])
            self.phone2.insert(0, c["phone2"]); self.gov.set(c["governorate"]); self.city.insert(0, c["city"])
            self.area.insert(0, c["area"]); self.address.insert(0, c["address"])
            self.delivery.insert(0, c["delivery_note"]); self.notes.insert(0, c["notes"])
        elif phone:
            self.phone.insert(0, phone)
        self.phone.bind("<KeyRelease>", lambda e: self.check_phone())
        self.on_kind()
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(pady=10)
        button(row, "حفظ", self.save, width=150).pack(side="right", padx=6)
        button(row, "إلغاء", self.destroy, "light", width=120).pack(side="right", padx=6)

    def on_kind(self, _=None):
        if self.kind.get() == "شحن":
            self.ship.grid()
        else:
            self.ship.grid_remove()

    def check_phone(self):
        self.found = None
        found = self.store.find_customer_by_phone(self.phone.get())
        if found and found["id"] != self.cid:
            self.found = found
            self.hint.configure(text=f"هذا الرقم مسجل للعميل «{found['name']}»")
            if not self.cid:
                self.use_btn.grid()
            return
        self.hint.configure(text="")
        self.use_btn.grid_remove()

    def use_existing(self):
        if self.found:
            cid = self.found["id"]
            self.destroy()
            if self.on_done:
                self.on_done(cid)

    def save(self):
        def go():
            data = {"name": self.name.get(), "phone": self.phone.get(), "kind": KIND_KEY[self.kind.get()],
                    "phone2": self.phone2.get(), "governorate": self.gov.get(), "city": self.city.get(),
                    "area": self.area.get(), "address": self.address.get(), "delivery_note": self.delivery.get(),
                    "notes": self.notes.get()}
            if self.cid:
                self.store.update_customer(self.cid, data)
                cid = self.cid
            else:
                cid = self.store.add_customer(data)
            self.destroy()
            self.page.app.refresh_all()
            if self.on_done:
                self.on_done(cid)
        guarded(self, go)


class PaymentDialog(Dialog):
    """Receive (part of) the remaining balance of an invoice."""

    def __init__(self, page, sale_id):
        inv = page.store.q1("SELECT * FROM v_invoices WHERE sale_id=?", (sale_id,))
        super().__init__(page, "تسجيل دفعة", 480, 340)
        self.page, self.sale_id = page, sale_id
        label(self, f"فاتورة {fmt_sale_id(sale_id)}", 16, True).pack(fill="x", padx=22, pady=(18, 2))
        label(self, f"الإجمالي {fmt_money(inv['payable'], page.sym)}   |   المتبقي {fmt_money(inv['due'], page.sym)}", 13,
              False, GRAY).pack(fill="x", padx=22)
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.pack(pady=10)
        self.amount = entry(f, 180); self.amount.insert(0, fnum(inv["due"]))
        self.method = combo(f, PAYMENT_METHODS, 180); self.method.set("نقدي")
        form_row(f, "المبلغ المدفوع", self.amount, 0); form_row(f, "طريقة الدفع", self.method, 1)
        button(self, "حفظ الدفعة", self.save, width=170).pack(pady=10)

    def save(self):
        def go():
            amount = parse_number(self.amount.get(), "المبلغ")
            left = self.page.store.record_payment(self.sale_id, amount, self.method.get())
            self.destroy()
            self.page.app.refresh_all()
            notify(self.page, "تم تسجيل الدفعة" + (f". المتبقي {fmt_money(left, self.page.sym)}" if left > 0 else ". الفاتورة مسددة"), "ok")
        guarded(self, go)


class CustomersPage(Page):
    title = "العملاء"
    subtitle = "سجل العملاء المحليين وعملاء الشحن وفواتير كل عميل"

    def build(self):
        self._cid = None
        self.list_view = ctk.CTkFrame(self.body, fg_color="transparent")
        self.list_view.pack(fill="both", expand=True)
        self.detail_view = ctk.CTkFrame(self.body, fg_color="transparent")
        bar = ctk.CTkFrame(self.list_view, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        self.search = entry(bar, 260, "بحث بالاسم أو رقم الهاتف")
        self.search.pack(side="right", padx=4)
        self.search.bind("<KeyRelease>", lambda e: self.refresh_list())
        self.kind = seg(bar, ["كل العملاء", "العملاء المحليون", "عملاء الشحن"], lambda _: self.refresh_list())
        self.kind.set("كل العملاء")
        self.kind.pack(side="right", padx=8)
        button(bar, "+ عميل جديد", self.add, width=140).pack(side="left", padx=4)
        button(bar, "فتح صفحة العميل", self.open_selected, "light", 160).pack(side="left", padx=4)
        button(bar, "تعديل", self.edit, "light", 100).pack(side="left", padx=4)
        self.table = Table(self.list_view, [("name", "العميل", 200, "e"), ("phone", "الهاتف", 130, "center"),
                                            ("kind", "النوع", 80, "center"), ("n", "الفواتير", 80, "center"),
                                            ("total", "إجمالي المشتريات", 140, "center"),
                                            ("due", "المستحق عليه", 130, "center")], 12)
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<Double-1>", lambda e: self.open_selected())
        self.strip = Strip(self.list_view)
        self.strip.pack(fill="x", pady=(10, 0))
        self.build_detail()

    # ------------------------------------------------------------------ list
    def refresh(self):
        if self._cid:
            self.refresh_detail()
        else:
            self.refresh_list()

    def refresh_list(self):
        kind = {"العملاء المحليون": "local", "عملاء الشحن": "shipping"}.get(self.kind.get())
        rows = self.store.list_customers(self.search.get(), kind)
        self.table.set_rows([(r["id"], [r["name"], r["phone"], KIND_AR[r["kind"]], r["n_invoices"],
                                        self.money(r["total_purchases"]), self.money(r["total_due"])],
                              "low" if r["total_due"] > 0.004 else None) for r in rows])
        self.strip.set([("عدد العملاء المعروضين", str(len(rows))),
                        ("إجمالي المستحق عليهم", self.money(sum(r["total_due"] for r in rows)))])

    def add(self):
        CustomerDialog(self, on_done=lambda cid: self.open_detail(cid))

    def edit(self):
        cid = self.table.selected()
        if not cid:
            return notify(self, "اختر عميلاً من الجدول أولاً")
        CustomerDialog(self, int(cid))

    def open_selected(self):
        cid = self.table.selected()
        if not cid:
            return notify(self, "اختر عميلاً من الجدول أولاً")
        self.open_detail(int(cid))

    # ---------------------------------------------------------------- detail
    def build_detail(self):
        d = self.detail_view
        top = ctk.CTkFrame(d, fg_color="transparent")
        top.pack(fill="x")
        button(top, "رجوع للقائمة", self.back, "light", 140).pack(side="right")
        button(top, "بيع جديد لهذا العميل", self.sell, width=190).pack(side="left", padx=4)
        button(top, "تعديل البيانات", self.edit_current, "light", 150).pack(side="left", padx=4)
        self.name_lbl = label(d, "", 22, True)
        self.name_lbl.pack(fill="x", pady=(10, 0))
        self.info = label(d, "", 13, False, GRAY, wraplength=900)
        self.info.pack(fill="x", pady=(2, 8))
        grid = ctk.CTkFrame(d, fg_color="transparent")
        grid.pack(fill="x")
        self.cards = {}
        for i, (k, t) in enumerate((("n", "عدد مرات الشراء"), ("total", "إجمالي المشتريات"),
                                    ("paid", "إجمالي المدفوع"), ("due", "المتبقي عليه"))):
            c = Card(grid, t, dark=(k == "due"), small=True)
            c.grid(row=0, column=3 - i, padx=5, pady=5, sticky="nsew")
            self.cards[k] = c
            grid.grid_columnconfigure(i, weight=1, uniform="cc")
        section(d, "فواتير العميل (كل عملية شراء فاتورة مستقلة)")
        row = ctk.CTkFrame(d, fg_color="transparent")
        row.pack(fill="x", pady=(0, 6))
        button(row, "معاينة / طباعة الفاتورة", self.preview, width=210).pack(side="right", padx=4)
        button(row, "تسجيل دفعة", self.pay, "light", 140).pack(side="right", padx=4)
        self.inv = Table(d, [("id", "رقم الفاتورة", 100, "center"), ("date", "التاريخ", 190, "center"),
                             ("qty", "القطع", 60, "center"), ("total", "الإجمالي", 110, "center"),
                             ("paid", "المدفوع", 110, "center"), ("due", "المتبقي", 110, "center"),
                             ("st", "الحالة", 90, "center")], 10)
        self.inv.pack(fill="x")
        self.inv.tree.bind("<Double-1>", lambda e: self.preview())

    def open_detail(self, cid):
        self._cid = cid
        self.list_view.pack_forget()
        self.detail_view.pack(fill="both", expand=True)
        self.refresh_detail()

    def back(self):
        self._cid = None
        self.detail_view.pack_forget()
        self.list_view.pack(fill="both", expand=True)
        self.refresh_list()

    def refresh_detail(self):
        c = self.store.get_customer(self._cid)
        if c is None:
            return self.back()
        s = self.store.customer_summary(self._cid)
        self.name_lbl.configure(text=f"{c['name']}   ({KIND_AR[c['kind']]})")
        parts = [f"الهاتف: {c['phone']}"]
        if c["phone2"]:
            parts.append(f"هاتف إضافي: {c['phone2']}")
        where = " - ".join(x for x in (c["governorate"], c["city"], c["area"]) if x)
        if where:
            parts.append(f"المنطقة: {where}")
        if c["address"]:
            parts.append(f"العنوان: {c['address']}")
        if c["delivery_note"]:
            parts.append(f"علامة مميزة: {c['delivery_note']}")
        if c["notes"]:
            parts.append(f"ملاحظات: {c['notes']}")
        self.info.configure(text="   |   ".join(parts))
        self.cards["n"].set(str(s["n_invoices"]), "فاتورة")
        self.cards["total"].set(self.money(s["total_purchases"]), "بعد الخصم والمرتجعات")
        self.cards["paid"].set(self.money(s["total_paid"]))
        self.cards["due"].set(self.money(s["total_due"]), "مستحق للمحل", "bad" if s["total_due"] > 0.004 else None)
        rows = []
        for r in self.store.customer_invoices(self._cid):
            st = ("مرتجعة" if r["eff_qty"] == 0 else "مسددة" if r["due"] <= 0.004
                  else "آجلة" if r["paid"] <= 0.004 else "دفع جزئي")
            rows.append((r["id"], [fmt_sale_id(r["id"]), fmt_datetime(r["sale_date"]), r["eff_qty"],
                                   self.money(r["payable"]), self.money(r["paid"]), self.money(r["due"]), st],
                         "low" if r["due"] > 0.004 else None))
        self.inv.set_rows(rows)

    def edit_current(self):
        CustomerDialog(self, self._cid)

    def sell(self):
        sale = self.app.pages["sale"]
        sale.select_customer(self._cid)
        self.app.show("sale")

    def _sale(self):
        sid = self.inv.selected()
        if not sid:
            notify(self, "اختر فاتورة من الجدول أولاً")
        return int(sid) if sid else None

    def preview(self):
        sid = self._sale()
        if sid:
            ReceiptPreview(self, self.app, sid)

    def pay(self):
        sid = self._sale()
        if sid:
            PaymentDialog(self, sid)


class InvoiceCustomerDialog(Dialog):
    """Customer data for EXISTING invoices only. Items, prices, totals, stock, dates and payments are never changed."""

    def __init__(self, page, sale_ids):
        super().__init__(page, "بيانات العميل للفواتير المحددة", 740, 720)
        self.page, self.store, self.ids, self.cmap, self.found = page, page.store, list(sale_ids), {}, None
        label(self, f"عدد الفواتير المحددة: {len(self.ids)}.  التعديل هنا يخص بيانات العميل والربط فقط، ولا يغيّر الأصناف "
                    "ولا الأسعار ولا الإجمالي ولا المخزون ولا المدفوعات ولا تاريخ البيع.", 13, True,
              wraplength=680).pack(fill="x", padx=22, pady=(16, 8))
        self.mode = seg(self, ["عميل مسجل", "عميل جديد"], self.on_mode)
        self.mode.pack(pady=(0, 8))
        self.reg = ctk.CTkFrame(self, fg_color=WHITE, corner_radius=12)
        self.cust_search = entry(self.reg, 230, "بحث بالاسم أو الهاتف")
        self.cust_search.bind("<KeyRelease>", lambda e: self.fill_customers())
        self.cust_combo = combo(self.reg, [""], 340)
        form_row(self.reg, "بحث", self.cust_search, 0)
        form_row(self.reg, "العميل", self.cust_combo, 1)
        self.new = ctk.CTkFrame(self, fg_color=WHITE, corner_radius=12)
        self.name, self.phone = entry(self.new, 250), entry(self.new, 220)
        self.kind = seg(self.new, ["محلي", "شحن"], self.on_kind)
        self.kind.set("محلي")
        form_row(self.new, "اسم العميل", self.name, 0, 0); form_row(self.new, "رقم الهاتف", self.phone, 0, 1)
        form_row(self.new, "نوع العميل", self.kind, 1, 0)
        self.hint = label(self.new, "", 12, True, RED)
        self.hint.grid(row=2, column=0, columnspan=4, sticky="e", padx=10)
        self.use_btn = button(self.new, "ربط بهذا العميل المسجل", self.use_found, "light", 200, 32)
        self.use_btn.grid(row=2, column=0, padx=10)
        self.use_btn.grid_remove()
        self.ship = ctk.CTkFrame(self.new, fg_color="transparent")
        self.ship.grid(row=3, column=0, columnspan=4, sticky="e")
        self.gov = combo(self.ship, GOVERNORATES, 220, editable=True); self.gov.set("")
        self.city, self.area = entry(self.ship, 220), entry(self.ship, 250)
        self.phone2, self.address, self.delivery = entry(self.ship, 220), entry(self.ship, 250), entry(self.ship, 220)
        form_row(self.ship, "المحافظة", self.gov, 0, 0); form_row(self.ship, "المدينة أو المركز", self.city, 0, 1)
        form_row(self.ship, "المنطقة أو الشارع", self.area, 1, 0); form_row(self.ship, "هاتف إضافي (اختياري)", self.phone2, 1, 1)
        form_row(self.ship, "العنوان بالتفصيل", self.address, 2, 0); form_row(self.ship, "علامة مميزة / ملاحظات التوصيل", self.delivery, 2, 1)
        self.phone.bind("<KeyRelease>", lambda e: self.check_phone())
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(side="bottom", pady=14)
        button(row, "حفظ الربط", self.save, width=160).pack(side="right", padx=6)
        button(row, "إلغاء", self.destroy, "light", width=120).pack(side="right", padx=6)
        self.fill_customers()
        self.on_kind()
        start_mode = "عميل مسجل"
        if len(self.ids) == 1:                      # the old invoice may already carry a typed name / phone
            sale = self.store.get_sale(self.ids[0])
            if sale["customer_name"] or sale["customer_phone"]:
                self.name.insert(0, sale["customer_name"]); self.phone.insert(0, sale["customer_phone"])
                found = self.store.find_customer_by_phone(sale["customer_phone"]) if sale["customer_phone"] else None
                if found:
                    self.fill_customers(found["id"])
                else:
                    start_mode = "عميل جديد"
        self.mode.set(start_mode)
        self.on_mode()

    def on_mode(self, _=None):
        if self.mode.get() == "عميل مسجل":
            self.new.pack_forget(); self.reg.pack(fill="x", padx=16, pady=6)
        else:
            self.reg.pack_forget(); self.new.pack(fill="x", padx=16, pady=6)
            self.check_phone()

    def on_kind(self, _=None):
        if self.kind.get() == "شحن":
            self.ship.grid()
        else:
            self.ship.grid_remove()

    def fill_customers(self, select_id=None):
        q = self.cust_search.get().strip()
        rows = self.store.list_customers(q)[:60]
        self.cmap = {f"{r['name']} — {r['phone']}": r["id"] for r in rows}
        pick = next((k for k, v in self.cmap.items() if v == select_id), None) or (next(iter(self.cmap)) if self.cmap else "")
        set_combo(self.cust_combo, list(self.cmap), False, pick)

    def check_phone(self):
        self.found = self.store.find_customer_by_phone(self.phone.get())
        if self.found:
            self.hint.configure(text=f"هذا الرقم مسجل للعميل «{self.found['name']}»")
            self.use_btn.grid()
        else:
            self.hint.configure(text="")
            self.use_btn.grid_remove()

    def use_found(self):
        if self.found:
            self.cust_search.delete(0, "end")
            self.fill_customers(self.found["id"])
            self.mode.set("عميل مسجل")
            self.on_mode()

    def save(self):
        def go():
            if self.mode.get() == "عميل مسجل":
                cid = self.cmap.get(self.cust_combo.get())
                if not cid:
                    raise ValueError("اختر عميلاً من القائمة")
                kw, who = {"customer_id": cid}, self.cust_combo.get().split(" — ")[0]
            else:
                data = {"name": self.name.get(), "phone": self.phone.get(), "kind": KIND_KEY[self.kind.get()],
                        "phone2": self.phone2.get(), "governorate": self.gov.get(), "city": self.city.get(),
                        "area": self.area.get(), "address": self.address.get(), "delivery_note": self.delivery.get()}
                kw, who = {"new_customer": data}, data["name"].strip()
            if not confirm(self, f"ربط {len(self.ids)} فاتورة بالعميل «{who}»؟", "نعم، اربط",
                           details=["لن يتغير أي شيء في الأصناف أو الأسعار أو الإجمالي",
                                    "ولا في المخزون أو المدفوعات أو تاريخ البيع"]):
                return
            self.store.link_invoices_customer(self.ids, **kw)
            self.destroy()
            self.page.app.refresh_all()
            notify(self.page, f"تم ربط {len(self.ids)} فاتورة بالعميل «{who}». تظهر الآن ضمن فواتيره وإجمالياته", "ok")
        guarded(self, go)
