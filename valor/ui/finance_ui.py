"""Purchase invoices, cash balance and extra expenses screens."""
import customtkinter as ctk

from ..arabic import fmt_money, fnum, parse_date, parse_int, parse_number
from ..db import today_str
from ..finance import EXPENSE_CATEGORIES, OPENING, SOURCES
from .pages import Page, guarded
from .widgets import Card, Dialog, Table, button, combo, confirm, entry, form_row, label, notify


def ask(page, title, fields, save):
    """fields: [(label, initial, choices or None)]; save(values)."""
    d = Dialog(page, title, 500, 130 + 55 * len(fields))
    f = ctk.CTkFrame(d, fg_color="transparent"); f.pack(pady=12)
    boxes = []
    for i, (text, value, choices) in enumerate(fields):
        if choices:
            w = combo(f, choices, 240, editable=True); w.set(value)
        else:
            w = entry(f, 240); w.insert(0, value)
        form_row(f, text, w, i)
        boxes.append(w)

    def ok():
        def go():
            save([b.get().strip() for b in boxes])
            d.destroy()
            page.changed()
        guarded(d, go)
    button(d, "حفظ", ok).pack(pady=8)


class FinancePage(Page):
    def period(self):
        bar = ctk.CTkFrame(self.body, fg_color="transparent"); bar.pack(fill="x")
        self.d1, self.d2 = entry(bar, 130, "من 2026-01-01"), entry(bar, 130, "إلى 2026-12-31")
        self.d1.pack(side="right", padx=4); self.d2.pack(side="right", padx=4)
        button(bar, "عرض الفترة", self.refresh, "light", 100, 34).pack(side="right", padx=4)
        return bar

    def rng(self):
        def one(e, default):
            try:
                return parse_date(e.get(), "التاريخ") if e.get().strip() else default
            except ValueError as ex:
                notify(self, str(ex), "error")
                return default
        return one(self.d1, "0000-01-01"), one(self.d2, "9999-12-31")

    def picked(self, table):
        i = table.selected()
        if i is None:
            notify(self, "اختر سطراً من القائمة أولاً")
        return None if i is None else int(i)

    def changed(self):
        self.app.refresh_all()
        self.app.sync_excel_async()


class LiquidityPage(FinancePage):
    title = "السيولة"
    subtitle = "الرصيد محسوب من الحركات الفعلية منذ تاريخ التفعيل"

    def build(self):
        g = ctk.CTkFrame(self.body, fg_color="transparent"); g.pack(fill="x")
        self.cards = {}
        for i, (k, t) in enumerate([("balance", "الرصيد الحالي"), ("in", "إجمالي الداخل"),
                                    ("out", "إجمالي الخارج"), ("owner", "أضافها المالك")]):
            c = Card(g, t, dark=i == 0, small=i > 0); c.grid(row=0, column=3 - i, padx=5, pady=5, sticky="nsew")
            g.grid_columnconfigure(i, weight=1, uniform="l")
            self.cards[k] = c
        bar = self.period()
        button(bar, "الفلوس الموجودة عند التفعيل", self.opening, width=220, height=34).pack(side="left", padx=4)
        button(bar, "+ إضافة أموال من المالك", lambda: self.fund(None), width=200, height=34).pack(side="left", padx=4)
        label(self.body, "حركة السيولة", 15, True).pack(fill="x", pady=(8, 2))
        self.moves = Table(self.body, [("date", "التاريخ", 110, "center"), ("kind", "النوع", 160, "center"),
                                       ("text", "الوصف", 300, "e"), ("amount", "المبلغ", 130, "center")], 10)
        self.moves.pack(fill="both", expand=True)
        label(self.body, "إضافات المالك", 15, True).pack(fill="x", pady=(10, 2))
        row = ctk.CTkFrame(self.body, fg_color="transparent"); row.pack(fill="x")
        button(row, "تعديل المحدد", self.edit_fund, "light", 130, 34).pack(side="right")
        button(row, "حذف المحدد", self.del_fund, "light", 130, 34).pack(side="right", padx=8)
        self.funds = Table(self.body, [("date", "التاريخ", 110, "center"), ("text", "الوصف", 340, "e"),
                                       ("amount", "المبلغ", 130, "center")], 5)
        self.funds.pack(fill="x", pady=4)

    def opening(self):
        cur = self.store.cash_summary()
        ask(self, "الفلوس الموجودة فعلياً وقت التفعيل", [("المبلغ", fnum(cur["opening"]), None)],
            lambda v: self.store.set_cash_opening(parse_number(v[0], "المبلغ")))

    def fund(self, fid):
        old = next((f for f in self.store.unlinked_funds() if f["id"] == fid), None)
        ask(self, "أموال من المالك", [("المبلغ", fnum(old["amount"]) if old else "", None),
                                      ("التاريخ", old["fund_date"] if old else today_str(), None),
                                      ("الوصف", old["description"] if old else "", None)],
            lambda v: self.store.save_fund(parse_date(v[1], "التاريخ"), parse_number(v[0], "المبلغ"), v[2], fid))

    def edit_fund(self):
        i = self.picked(self.funds)
        if i is None:
            return
        if i not in [f["id"] for f in self.store.unlinked_funds()]:
            return notify(self, "هذه الإضافة مربوطة بفاتورة شراء، عدّلها من الفاتورة")
        self.fund(i)

    def del_fund(self):
        i = self.picked(self.funds)
        if i is not None and confirm(self, "حذف هذه الإضافة؟", "نعم، احذف", danger=True):
            guarded(self, lambda: (self.store.delete_fund(i), self.changed()))

    def refresh(self):
        s = self.store.cash_summary()
        sub = f"مبلغ البداية {self.money(s['opening'])} • من {s['start'][:10]}" if s["active"] \
            else "غير مفعلة: اكتب الفلوس الموجودة عند التفعيل"
        self.cards["balance"].set(self.money(s["balance"]) if s["active"] else "—", sub,
                                  "bad" if s["balance"] < 0 else None)
        for k in ("in", "out", "owner"):
            self.cards[k].set(self.money(s[k]))
        a, b = self.rng()
        rows = [m for m in s["moves"] if a <= m[0][:10] <= b]
        self.moves.set_rows([(i, [m[0][:10], m[1], m[2], self.money(m[3])], None)
                             for i, m in enumerate(reversed(rows))])
        self.funds.set_rows([(f["id"], [f["fund_date"], f["description"], self.money(f["amount"])], None)
                             for f in self.store.q("SELECT * FROM owner_funds WHERE deleted_at IS NULL "
                                                   "AND fund_date BETWEEN ? AND ? ORDER BY id DESC", (a, b))])


class ExpensesPage(FinancePage):
    title = "المصروفات الإضافية"
    subtitle = "أي أموال خرجت من المحل غير شراء البضاعة"

    def build(self):
        bar = self.period()
        button(bar, "+ مصروف جديد", lambda: self.form(None), width=140, height=34).pack(side="left", padx=4)
        button(bar, "تعديل المحدد", self.edit, "light", 120, 34).pack(side="left", padx=4)
        button(bar, "حذف المحدد", self.delete, "light", 120, 34).pack(side="left", padx=4)
        self.total = label(self.body, "", 14, True); self.total.pack(fill="x", pady=6)
        self.table = Table(self.body, [("date", "التاريخ", 110, "center"), ("cat", "التصنيف", 160, "center"),
                                       ("text", "الوصف", 320, "e"), ("amount", "المبلغ", 130, "center")], 14)
        self.table.pack(fill="both", expand=True)

    def form(self, eid):
        o = self.store.q1("SELECT * FROM expenses WHERE id=?", (eid,)) if eid else None
        ask(self, "مصروف", [("المبلغ", fnum(o["amount"]) if o else "", None),
                            ("التاريخ", o["exp_date"] if o else today_str(), None),
                            ("التصنيف", o["category"] if o else EXPENSE_CATEGORIES[0], EXPENSE_CATEGORIES),
                            ("الوصف", o["description"] if o else "", None)],
            lambda v: self.store.save_expense(parse_date(v[1], "التاريخ"), v[2],
                                              parse_number(v[0], "المبلغ"), v[3], eid))

    def edit(self):
        i = self.picked(self.table)
        if i is not None:
            self.form(i)

    def delete(self):
        i = self.picked(self.table)
        if i is not None and confirm(self, "حذف هذا المصروف؟", "نعم، احذف", danger=True):
            guarded(self, lambda: (self.store.delete_expense(i), self.changed()))

    def refresh(self):
        rows = self.store.list_expenses(*self.rng())
        self.total.configure(text=f"الإجمالي: {fmt_money(sum(r['amount'] for r in rows), self.sym)}")
        self.table.set_rows([(r["id"], [r["exp_date"], r["category"], r["description"], self.money(r["amount"])], None)
                             for r in rows])


class InvoicesPage(FinancePage):
    title = "فواتير الشراء"
    subtitle = "اختر فاتورة ثم «عرض التفاصيل» لمراجعتها أو تعديلها"

    def build(self):
        self.batch = None
        bar = self.period()
        button(bar, "عرض التفاصيل", self.open, width=140, height=34).pack(side="left", padx=4)
        button(bar, "إلغاء الفاتورة", self.cancel_all, "light", 130, 34).pack(side="left", padx=4)
        self.table = Table(self.body, [("no", "رقم الفاتورة", 90, "center"), ("date", "التاريخ", 110, "center"),
                                       ("sup", "المورد", 150, "center"), ("qty", "القطع", 70, "center"),
                                       ("total", "الإجمالي", 130, "center"), ("src", "مصدر الأموال", 180, "center")], 8)
        self.table.pack(fill="x", pady=6)
        self.head = label(self.body, "", 15, True); self.head.pack(fill="x", pady=(8, 2))
        row = ctk.CTkFrame(self.body, fg_color="transparent"); row.pack(fill="x")
        button(row, "تعديل السطر المحدد", self.edit_line, "light", 170, 34).pack(side="right")
        button(row, "إلغاء السطر المحدد", self.cancel_line, "light", 170, 34).pack(side="right", padx=8)
        self.lines = Table(self.body, [("name", "المنتج", 220, "e"), ("color", "اللون", 90, "center"),
                                       ("size", "المقاس", 80, "center"), ("qty", "الكمية", 80, "center"),
                                       ("cost", "تكلفة القطعة", 120, "center"), ("tot", "الإجمالي", 130, "center")], 8)
        self.lines.pack(fill="both", expand=True, pady=4)

    def open(self):
        i = self.picked(self.table)
        if i is not None:
            self.batch = i
            self.fill()

    def fill(self):
        rows = self.store.invoice_lines(self.batch) if self.batch else []
        total = sum(r["qty"] * r["unit_cost"] for r in rows)
        self.head.configure(text=f"تفاصيل فاتورة {self.batch} — الإجمالي {self.money(total)}" if rows else "")
        self.lines.set_rows([(r["id"], [r["product_name"], r["color"], r["size"], r["qty"],
                                        self.money(r["unit_cost"]), self.money(r["qty"] * r["unit_cost"])], None)
                             for r in rows])

    def refresh(self):
        self.table.set_rows([(r["batch_id"], [r["batch_id"], r["date"], r["supplier"], r["qty"],
                              self.money(r["total"]), SOURCES.get(r["source"],
                              OPENING if r["supplier"] == OPENING else "غير محدد (قديمة)")], None)
                             for r in self.store.purchase_invoices(*self.rng())])
        self.fill()

    def edit_line(self):
        i = self.picked(self.lines)
        if i is None:
            return
        o = self.store.q1("SELECT * FROM purchases WHERE id=?", (i,))
        ask(self, "تعديل سطر الشراء", [("الكمية", str(o["qty"]), None), ("تكلفة القطعة", fnum(o["unit_cost"]), None)],
            lambda v: self.store.edit_purchase_line(i, parse_int(v[0], "الكمية"), parse_number(v[1], "التكلفة")))

    def cancel_line(self):
        i = self.picked(self.lines)
        if i is not None and confirm(self, "إلغاء هذا السطر وسحب قطعه من المخزون؟", "نعم، ألغِ", danger=True):
            guarded(self, lambda: (self.store.cancel_purchase_line(i), self.changed()))

    def cancel_all(self):
        i = self.picked(self.table)
        if i is not None and confirm(self, f"إلغاء فاتورة الشراء {i} وسحب قطعها من المخزون؟", "نعم، ألغِ",
                                     danger=True):
            guarded(self, lambda: (self.store.cancel_invoice(i), self.changed()))
