"""Purchase invoices, extra expenses, owner money and the cash balance (mixed into Store).

Additive tables only. The cash balance is never stored: it is recomputed from the real records, counting from the
moment the user activates it with the money actually on hand, so no movement can be written twice."""
import datetime as dt
import json

FINANCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS purchase_invoices (
    batch_id INTEGER PRIMARY KEY, source TEXT NOT NULL CHECK (source IN ('cash','owner')), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT, exp_date TEXT NOT NULL, category TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0), description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, deleted_at TEXT);
CREATE TABLE IF NOT EXISTS owner_funds (
    id INTEGER PRIMARY KEY AUTOINCREMENT, fund_date TEXT NOT NULL, amount REAL NOT NULL CHECK (amount > 0),
    description TEXT NOT NULL DEFAULT '', batch_id INTEGER, auto INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, deleted_at TEXT);
CREATE TABLE IF NOT EXISTS purchase_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id INTEGER NOT NULL, action TEXT NOT NULL,
    old_row TEXT NOT NULL, at TEXT NOT NULL);
"""
OPENING = "رصيد افتتاحي"
EXPENSE_CATEGORIES = ["الإيجار", "الكهرباء والإنترنت", "الشحن والمواصلات", "الصيانة", "مصروفات متنوعة"]
SOURCES = {"cash": "سيولة المحل", "owner": "أموال أضافها المالك"}
UNSET, MIXED = "غير محدد (قديمة)", "مختلط"


def owner_part(source, owner_amount, total):
    """Owner-funded share of an invoice (the rest is store cash). NULL amount = the whole invoice follows source."""
    if owner_amount is None:
        return _r(total) if source == "owner" else 0.0
    return _r(min(owner_amount, total))


def source_label(source, owner_amount, total):
    if source is None:
        return UNSET
    own = owner_part(source, owner_amount, total)
    if 0.004 < own < total - 0.004:
        return f"{MIXED}: مالك {own:,.2f} + محل {total - own:,.2f}"
    return SOURCES["owner" if own > 0.004 else "cash"]


def _r(x):
    return round(float(x) + 1e-9, 2)


def _now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _err(msg):
    from .db import ValidationError
    return ValidationError(msg)


class Finance:
    def _finance_columns(self):
        """Additive columns only; existing rows keep NULL."""
        for table, col, kind in (("purchase_invoices", "owner_amount", "REAL"), ("purchase_audit", "new_row", "TEXT")):
            if col not in {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")

    # -------------------------------------------------------- expenses / owner money
    def save_expense(self, date, category, amount, description="", eid=None):
        amount = _r(amount)
        if amount <= 0:
            raise _err("المبلغ يجب أن يكون أكبر من صفر")
        args = (date, (category or "").strip() or EXPENSE_CATEGORIES[-1], amount, description.strip())
        with self.tx() as c:
            if eid is None:
                return c.execute("INSERT INTO expenses(exp_date,category,amount,description,created_at) "
                                 "VALUES(?,?,?,?,?)", args + (_now(),)).lastrowid
            c.execute("UPDATE expenses SET exp_date=?,category=?,amount=?,description=? WHERE id=?", args + (eid,))
        return eid

    def delete_expense(self, eid):
        with self.tx() as c:
            c.execute("UPDATE expenses SET deleted_at=? WHERE id=?", (_now(), eid))

    def list_expenses(self, d1="0000-01-01", d2="9999-12-31"):
        return self.q("SELECT * FROM expenses WHERE deleted_at IS NULL AND exp_date BETWEEN ? AND ? "
                      "ORDER BY exp_date DESC, id DESC", (d1, d2))

    def save_fund(self, date, amount, description="", fid=None):
        amount = _r(amount)
        if amount <= 0:
            raise _err("المبلغ يجب أن يكون أكبر من صفر")
        with self.tx() as c:
            if fid is None:
                return c.execute("INSERT INTO owner_funds(fund_date,amount,description,created_at) VALUES(?,?,?,?)",
                                 (date, amount, description.strip(), _now())).lastrowid
            self._free_fund(c, fid)
            c.execute("UPDATE owner_funds SET fund_date=?,amount=?,description=? WHERE id=?",
                      (date, amount, description.strip(), fid))
        return fid

    def delete_fund(self, fid):
        with self.tx() as c:
            self._free_fund(c, fid)
            c.execute("UPDATE owner_funds SET deleted_at=? WHERE id=?", (_now(), fid))

    def _free_fund(self, c, fid):
        r = c.execute("SELECT batch_id FROM owner_funds WHERE id=? AND deleted_at IS NULL", (fid,)).fetchone()
        if r is None:
            raise _err("الحركة غير موجودة")
        if r["batch_id"] is not None:
            raise _err(f"هذه الإضافة مربوطة بفاتورة شراء رقم {r['batch_id']}. عدّلها من فاتورة الشراء")

    def unlinked_funds(self):
        return self.q("SELECT * FROM owner_funds WHERE deleted_at IS NULL AND batch_id IS NULL ORDER BY id DESC")

    # -------------------------------------------------------- purchase invoices
    def _new_batch(self, c):
        """Never reuses a number, even after the latest invoice was cancelled."""
        return c.execute("SELECT MAX(b)+1 FROM (SELECT COALESCE(MAX(batch_id),0) b FROM purchases UNION ALL "
                         "SELECT COALESCE(MAX(batch_id),0) FROM purchase_audit)").fetchone()[0]

    def _fund_purchase(self, c, batch, date, source, fund_id):
        if source not in SOURCES:
            raise _err("اختر مصدر الدفع")
        c.execute("INSERT INTO purchase_invoices(batch_id,source,created_at) VALUES(?,?,?)", (batch, source, _now()))
        if source != "owner":
            return
        total = self._batch_total(c, batch)
        if fund_id is None:
            if total > 0:
                c.execute("INSERT INTO owner_funds(fund_date,amount,description,batch_id,auto,created_at) "
                          "VALUES(?,?,?,?,1,?)", (date, total, f"تمويل فاتورة شراء رقم {batch}", batch, _now()))
            return
        self._free_fund(c, fund_id)
        amount = c.execute("SELECT amount FROM owner_funds WHERE id=?", (fund_id,)).fetchone()[0]
        if amount + 0.005 < total:
            raise _err("الإضافة المختارة أقل من إجمالي الفاتورة")
        c.execute("UPDATE owner_funds SET batch_id=? WHERE id=?", (batch, fund_id))

    def _batch_total(self, c, batch):
        return _r(c.execute("SELECT COALESCE(SUM(qty*unit_cost),0) FROM purchases WHERE batch_id=?",
                            (batch,)).fetchone()[0])

    def purchase_invoices(self, d1="0000-01-01", d2="9999-12-31"):
        return self.q("SELECT p.batch_id, MIN(p.purchase_date) date, MIN(p.supplier) supplier, SUM(p.qty) qty,"
                      " ROUND(SUM(p.qty*p.unit_cost),2) total, i.source, i.owner_amount FROM purchases p"
                      " LEFT JOIN purchase_invoices i ON i.batch_id=p.batch_id"
                      " WHERE p.purchase_date BETWEEN ? AND ? GROUP BY p.batch_id"
                      " ORDER BY date DESC, p.batch_id DESC", (d1, d2))

    def invoice_lines(self, batch):
        return self.q("SELECT * FROM purchases WHERE batch_id=? ORDER BY id", (batch,))

    def _audit(self, c, batch, action, old, new=None):
        dump = lambda x: None if x is None else json.dumps(x, ensure_ascii=False)     # noqa: E731
        c.execute("INSERT INTO purchase_audit(batch_id,action,old_row,new_row,at) VALUES(?,?,?,?,?)",
                  (batch, action, dump(old), dump(new), _now()))

    def purchase_log(self, batch):
        return self.q("SELECT * FROM purchase_audit WHERE batch_id=? ORDER BY id DESC", (batch,))

    def _invoice(self, c, batch):
        head = c.execute("SELECT MIN(purchase_date) date, MIN(supplier) supplier, MIN(created_at) created "
                         "FROM purchases WHERE batch_id=?", (batch,)).fetchone()
        if head["date"] is None:
            raise _err("فاتورة الشراء غير موجودة")
        return head

    def _sync_funding(self, c, batch):
        """Keeps the one automatic owner-money row equal to (owner share - owner money already linked by hand)."""
        inv = c.execute("SELECT * FROM purchase_invoices WHERE batch_id=?", (batch,)).fetchone()
        total = self._batch_total(c, batch)
        if total <= 0:
            c.execute("UPDATE owner_funds SET batch_id=NULL WHERE batch_id=? AND auto=0", (batch,))
        own = owner_part(inv["source"], inv["owner_amount"], total) if inv and total > 0 else 0.0
        manual = c.execute("SELECT COALESCE(SUM(amount),0) FROM owner_funds WHERE batch_id=? AND auto=0 "
                           "AND deleted_at IS NULL", (batch,)).fetchone()[0]
        need = _r(max(own - manual, 0))
        auto = c.execute("SELECT id FROM owner_funds WHERE batch_id=? AND auto=1 AND deleted_at IS NULL",
                         (batch,)).fetchone()
        if need <= 0:
            if auto:
                c.execute("UPDATE owner_funds SET deleted_at=? WHERE id=?", (_now(), auto["id"]))
            return
        head = self._invoice(c, batch)
        if auto:
            c.execute("UPDATE owner_funds SET amount=?, fund_date=? WHERE id=?", (need, head["date"], auto["id"]))
        else:                  # dated like the invoice, so money and purchase are both in or both out of the cash
            c.execute("INSERT INTO owner_funds(fund_date,amount,description,batch_id,auto,created_at) "
                      "VALUES(?,?,?,?,1,?)", (head["date"], need, f"تمويل فاتورة شراء رقم {batch}", batch,
                                              head["created"]))

    def set_funding(self, batch, kind, owner=0.0, cash=0.0, fund_id=None):
        """kind: None (unspecified) / 'cash' / 'owner' / 'mixed' (owner + cash must equal the invoice total)."""
        with self.tx() as c:
            head, total = self._invoice(c, batch), self._batch_total(c, batch)
            if kind == "mixed":
                owner, cash = _r(owner), _r(cash)
                if owner <= 0 or cash <= 0 or abs(owner + cash - total) > 0.005:
                    raise _err(f"مجموع المبلغين يجب أن يساوي إجمالي الفاتورة {total:,.2f}")
            elif kind not in (None, "cash", "owner"):
                raise _err("اختر مصدر الدفع")
            old = c.execute("SELECT source, owner_amount FROM purchase_invoices WHERE batch_id=?",
                            (batch,)).fetchone()
            if kind in (None, "cash"):
                c.execute("UPDATE owner_funds SET batch_id=NULL WHERE batch_id=? AND auto=0", (batch,))
            if kind is None:
                c.execute("DELETE FROM purchase_invoices WHERE batch_id=?", (batch,))
            else:
                source = "owner" if kind == "owner" else "cash"
                amount = owner if kind == "mixed" else None
                # created_at = when the purchase was really entered: a purchase made before the cash balance
                # was activated is already reflected in the opening amount and must not be deducted again
                c.execute("INSERT OR IGNORE INTO purchase_invoices(batch_id,source,created_at) VALUES(?,?,?)",
                          (batch, source, head["created"]))
                c.execute("UPDATE purchase_invoices SET source=?, owner_amount=? WHERE batch_id=?",
                          (source, amount, batch))
                if fund_id is not None and kind != "cash":
                    self._free_fund(c, fund_id)
                    c.execute("UPDATE owner_funds SET batch_id=? WHERE id=?", (batch, fund_id))
            self._sync_funding(c, batch)
            self._audit(c, batch, "funding", dict(old) if old else {"source": None},
                        {"source": kind, "owner": owner if kind == "mixed" else None})

    def update_invoice(self, batch, date, supplier):
        with self.tx() as c:
            head = self._invoice(c, batch)
            old, new = {"date": head["date"], "supplier": head["supplier"]}, {"date": date,
                                                                             "supplier": supplier.strip()}
            if old == new:
                return
            c.execute("UPDATE purchases SET purchase_date=?, supplier=? WHERE batch_id=?",
                      (date, new["supplier"], batch))
            self._sync_funding(c, batch)
            self._audit(c, batch, "header", old, new)

    def edit_purchase_line(self, line_id, qty, cost, product_id=None, color=None, size=None):
        qty, cost = int(qty), round(float(cost), 8)
        if qty <= 0 or cost < 0:
            raise _err("الكمية أو التكلفة غير صحيحة")
        with self.tx() as c:
            self._change_line(c, line_id, qty, cost, product_id, color, size)

    def cancel_purchase_line(self, line_id):
        with self.tx() as c:
            self._change_line(c, line_id, 0, 0.0)

    def cancel_invoice(self, batch):
        with self.tx() as c:                       # all lines or nothing
            for r in c.execute("SELECT id FROM purchases WHERE batch_id=?", (batch,)).fetchall():
                self._change_line(c, r["id"], 0, 0.0)

    def _change_line(self, c, line_id, qty, cost, pid=None, color=None, size=None):
        """qty=0 cancels. A changed product/colour/size moves the pieces. Old sales keep their own cost."""
        ln = c.execute("SELECT * FROM purchases WHERE id=?", (line_id,)).fetchone()
        if ln is None:
            raise _err("سطر الشراء غير موجود")
        pid = pid or ln["product_id"]
        color, size = (color or ln["color"]).strip(), (size or ln["size"]).strip()
        moved = (pid, color, size) != (ln["product_id"], ln["color"], ln["size"])
        if not moved and qty == ln["qty"] and abs(cost - ln["unit_cost"]) < 1e-7:
            return
        p = c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if moved and (p is None or not p["active"]):
            raise _err("المنتج غير موجود")
        v = c.execute("SELECT * FROM variants WHERE id=?", (ln["variant_id"],)).fetchone()
        what = f"«{ln['product_name']}» ({ln['color']} / {ln['size']})"
        new_qty = v["qty"] - ln["qty"] + (0 if moved else qty)
        if new_qty < 0:
            raise _err(f"لا يمكن: جزء من قطع {what} خرج من المخزون")
        if c.execute("SELECT 1 FROM change_log WHERE variant_id=? AND kind='cost' AND change_date>=?",
                     (v["id"], ln["created_at"])).fetchone():
            raise _err(f"لا يمكن: تكلفة {what} عُدّلت يدوياً بعد هذا الشراء")
        value = v["qty"] * v["avg_cost"] - ln["qty"] * ln["unit_cost"] + (0 if moved else qty * cost)
        if new_qty and value < -0.01:
            raise _err(f"لا يمكن تعديل {what} دون إفساد متوسط التكلفة")
        avg = round(max(value, 0) / new_qty, 8) if new_qty else v["avg_cost"]
        c.execute("UPDATE variants SET qty=?, avg_cost=? WHERE id=?", (new_qty, avg, v["id"]))
        batch = ln["batch_id"]
        if not qty:
            c.execute("DELETE FROM purchases WHERE id=?", (line_id,))
            self._audit(c, batch, "cancel", dict(ln))
        else:
            vid, name, sku, cat, fabric = ln["variant_id"], ln["product_name"], ln["sku"], ln["category"], ln["fabric"]
            if moved:
                vid = self._variant_id(c, pid, color, size)
                t = c.execute("SELECT * FROM variants WHERE id=?", (vid,)).fetchone()
                c.execute("UPDATE variants SET qty=?, avg_cost=? WHERE id=?",
                          (t["qty"] + qty, round((t["qty"] * t["avg_cost"] + qty * cost) / (t["qty"] + qty), 8), vid))
                name, sku, cat, fabric = p["name"], p["sku"], p["category"], p["fabric"]
            c.execute("UPDATE purchases SET product_id=?, variant_id=?, product_name=?, sku=?, category=?, fabric=?,"
                      " color=?, size=?, qty=?, unit_cost=? WHERE id=?",
                      (pid, vid, name, sku, cat, fabric, color, size, qty, cost, line_id))
            self._audit(c, batch, "edit", dict(ln),
                        dict(c.execute("SELECT * FROM purchases WHERE id=?", (line_id,)).fetchone()))
        self._sync_funding(c, batch)

    # -------------------------------------------------------- cash
    def set_cash_opening(self, amount):
        """First call activates the cash balance; later calls only correct the opening amount."""
        if float(amount) < 0:
            raise _err("المبلغ لا يمكن أن يكون سالباً")
        if not self.get_setting("cash_start"):
            self.set_setting("cash_start", _now())
        self.set_setting("cash_opening", str(_r(amount)))

    def cash_movements(self):
        """[(date, kind, description, signed amount)] since activation, oldest first."""
        start = self.get_setting("cash_start")
        if not start:
            return []
        day, out = start[:10], []

        def add(date, kind, text, amount):
            if abs(amount) > 0.004:
                out.append((date, kind, text, _r(amount)))

        for r in self.q("SELECT s.id, s.sale_date d, COALESCE(s.paid_amount, t.total) paid FROM sales s JOIN "
                        "(SELECT sale_id, SUM(qty*unit_price)-SUM(discount) total FROM sale_items GROUP BY sale_id) t"
                        " ON t.sale_id=s.id WHERE s.sale_date>=?", (start,)):
            add(r["d"], "تحصيل بيع", f"فاتورة بيع {r['id']}", r["paid"])
        for r in self.q("SELECT s.id, s.sale_date d, SUM(i.expense) e FROM sales s JOIN sale_items i ON i.sale_id=s.id"
                        " WHERE s.sale_date>=? GROUP BY s.id", (start,)):
            add(r["d"], "مصروف على فاتورة بيع", f"فاتورة بيع {r['id']}", -r["e"])
        for r in self.q("SELECT * FROM payments WHERE pay_date>=?", (start,)):
            add(r["pay_date"], "دفعة من عميل", f"فاتورة بيع {r['sale_id']}", r["amount"])
        # a return costs cash only for the part the customer had already paid beyond the new invoice value
        payable = {}
        for r in self.q("SELECT r.*, i.sale_id, s.paid_amount, t.total FROM returns r "
                        "JOIN sale_items i ON i.id=r.sale_item_id JOIN sales s ON s.id=i.sale_id JOIN "
                        "(SELECT sale_id, SUM(qty*unit_price)-SUM(discount) total FROM sale_items GROUP BY sale_id) t "
                        "ON t.sale_id=s.id ORDER BY r.return_date, r.id"):
            sid = r["sale_id"]
            before = payable.get(sid, r["total"])
            after = payable[sid] = before - r["refund_amount"]
            if r["return_date"] < start:
                continue
            paid = r["total"] if r["paid_amount"] is None else r["paid_amount"] + self.q1(
                "SELECT COALESCE(SUM(amount),0) FROM payments WHERE sale_id=? AND pay_date<=?",
                (sid, r["return_date"]))[0]
            add(r["return_date"], "رد مرتجع", f"فاتورة بيع {sid}", -(max(paid - after, 0) - max(paid - before, 0)))
        for r in self.q("SELECT p.batch_id, MIN(p.purchase_date) d, SUM(p.qty*p.unit_cost) t, i.source, i.owner_amount FROM "
                        "purchases p JOIN purchase_invoices i ON i.batch_id=p.batch_id WHERE i.created_at>=? "
                        "AND p.purchase_date>=? GROUP BY p.batch_id", (start, day)):
            add(r["d"], "شراء بضاعة", f"فاتورة شراء {r['batch_id']} — {source_label(r['source'], r['owner_amount'], _r(r['t']))}", -r["t"])
        for r in self.q("SELECT * FROM expenses WHERE deleted_at IS NULL AND created_at>=? AND exp_date>=?",
                        (start, day)):
            add(r["exp_date"], "مصروف", f"{r['category']} {r['description']}".strip(), -r["amount"])
        for r in self.q("SELECT * FROM owner_funds WHERE deleted_at IS NULL AND created_at>=? AND fund_date>=?",
                        (start, day)):
            add(r["fund_date"], "أموال المالك", r["description"], r["amount"])
        return sorted(out, key=lambda m: m[0])

    def cash_summary(self):
        moves = self.cash_movements()
        opening = float(self.get_setting("cash_opening", "0") or 0)
        money_in = sum(m[3] for m in moves if m[3] > 0)
        money_out = -sum(m[3] for m in moves if m[3] < 0)
        return {"active": bool(self.get_setting("cash_start")), "start": self.get_setting("cash_start"),
                "opening": _r(opening), "in": _r(money_in), "out": _r(money_out),
                "owner": _r(sum(m[3] for m in moves if m[1] == "أموال المالك")),
                "balance": _r(opening + money_in - money_out), "moves": moves}
