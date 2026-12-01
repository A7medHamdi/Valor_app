"""v1.4: migration from a v1.3 database, customers, sales<->customers, payments, dashboard figures."""
import datetime as dt
import sqlite3
import tempfile
from pathlib import Path

from valor.db import Store, ValidationError, pre_upgrade_backup
from valor.periods import period_range

TODAY = dt.date.today()


def day(n):                                    # a datetime string n days ago
    return f"{TODAY - dt.timedelta(days=n):%Y-%m-%d} 12:00:00"


def new_store():
    return Store(Path(tempfile.mkdtemp()) / "k.db")


def err(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValidationError as e:
        return str(e)
    raise AssertionError("expected ValidationError")


def approx(a, b, tol=0.005):
    assert abs(float(a) - float(b)) <= tol, f"{a} != {b}"


def dump(s, tables):
    return {t: [tuple(r) for r in s.q(f"SELECT * FROM {t} ORDER BY id")] for t in tables}


def make_v13_database(path):
    """Turn a fresh database into exactly what v1.3.0 had: no customers/payments, old `sales` columns."""
    s = Store(path)
    pid = s.add_product({"name": "هودي", "category": "هودي", "retail_price": 600},
                        [{"color": "أسود", "size": z, "qty": 10, "cost": 300} for z in ("M", "L")])
    vm = s.list_variants()[0]["vid"]
    s1 = s.create_sale([{"variant_id": vm, "qty": 3, "price": 600}], discount=50, customer_name="أحمد قديم",
                       customer_phone="01001234567", when=day(40))
    s2 = s.create_sale([{"variant_id": vm, "qty": 2, "price": 600}], when=day(2))
    s.return_item(s.sale_lines(s2)[0]["line_id"], 1)
    s.edit_variant(vm, new_qty=4, reason="جرد")
    s.conn.close()
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=OFF")
    con.executescript("""
        DROP VIEW v_invoices; DROP VIEW v_lines; DROP TABLE payments; DROP TABLE customers;
        DROP INDEX ix_sales_customer;
        CREATE TABLE sales_bak AS SELECT id,sale_date,customer_name,customer_phone,note,discount,extra_expense FROM sales;
        DROP TABLE sales;
        CREATE TABLE sales (id INTEGER PRIMARY KEY AUTOINCREMENT, sale_date TEXT NOT NULL,
            customer_name TEXT NOT NULL DEFAULT '', customer_phone TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '', discount REAL NOT NULL DEFAULT 0, extra_expense REAL NOT NULL DEFAULT 0);
        INSERT INTO sales SELECT * FROM sales_bak; DROP TABLE sales_bak;
        DELETE FROM settings WHERE key IN ('store_phone','store_address','receipt_width','receipt_footer','receipt_logo');
    """)
    con.commit(); con.close()
    return s1, s2


def test_migration():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "old.db"
    s1, s2 = make_v13_database(db)
    con = sqlite3.connect(db)
    old = {t: con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()
           for t in ("products", "variants", "purchases", "sale_items", "returns", "change_log")}
    old_sales = con.execute("SELECT id,sale_date,customer_name,customer_phone,note,discount,extra_expense "
                            "FROM sales ORDER BY id").fetchall()
    assert "customer_id" not in {r[1] for r in con.execute("PRAGMA table_info(sales)")}
    con.close()
    bk = pre_upgrade_backup(db, tmp / "bk")                                   # what main.py does first
    assert bk and bk.exists()
    s = Store(db)                                                              # <- the upgrade
    assert {r[1] for r in s.q("PRAGMA table_info(sales)")} >= {"customer_id", "paid_amount", "payment_method",
                                                                "customer_snapshot"}
    for t, rows in old.items():
        assert [tuple(r) for r in s.q(f"SELECT * FROM {t} ORDER BY id")] == [tuple(r) for r in rows], t
    assert [tuple(r) for r in s.q("SELECT id,sale_date,customer_name,customer_phone,note,discount,extra_expense "
                                  "FROM sales ORDER BY id")] == [tuple(r) for r in old_sales]
    # legacy invoices: unchanged rows, treated as fully paid, nothing owed
    assert s.q1("SELECT COUNT(*) FROM sales WHERE paid_amount IS NOT NULL")[0] == 0
    assert s.total_due() == 0
    for sid in (s1, s2):
        inv = s.q1("SELECT * FROM v_invoices WHERE sale_id=?", (sid,))
        assert inv["due"] == 0 and inv["paid"] == inv["original_total"] and inv["payable"] <= inv["original_total"]
    inv1 = s.q1("SELECT * FROM v_invoices WHERE sale_id=?", (s1,))
    approx(inv1["original_total"], 3 * 600 - 50)
    approx(s.q1("SELECT payable FROM v_invoices WHERE sale_id=?", (s2,))[0], 600)             # 2 sold, 1 returned
    assert s.receipt_data(s1)["customer"]["name"] == "أحمد قديم"                              # legacy name/phone still shown
    assert s.receipt_data(s2)["customer"] is None
    assert pre_upgrade_backup(db, tmp / "bk") is None                                         # already upgraded
    s.close(); s = Store(db)                                                                  # re-running is harmless
    assert [tuple(r) for r in s.q("SELECT * FROM variants ORDER BY id")] == [tuple(r) for r in old["variants"]]
    assert s.integrity_ok()
    old_copy = sqlite3.connect(bk)
    assert old_copy.execute("SELECT COUNT(*) FROM sale_items").fetchone()[0] == len(old["sale_items"])
    old_copy.close()


def test_customers():
    s = new_store()
    a = s.add_customer({"name": "أحمد", "phone": "٠١٠٠١٢٣٤٥٦٧", "kind": "local"})
    b = s.add_customer({"name": "منى", "phone": "01112223334", "kind": "shipping", "phone2": "01222223334",
                        "governorate": "الإسكندرية", "city": "سيدي جابر", "area": "شارع البحر", "address": "عمارة 5 شقة 3",
                        "delivery_note": "بجوار الصيدلية"})
    assert s.get_customer(a)["kind"] == "local" and s.get_customer(b)["delivery_note"] == "بجوار الصيدلية"
    # shipping customers need a real address; local ones do not
    assert "المحافظة" in err(s.add_customer, {"name": "x", "phone": "01099998888", "kind": "shipping"})
    assert "العنوان" in err(s.add_customer, {"name": "x", "phone": "01099998888", "kind": "shipping",
                                             "governorate": "g", "city": "c"})
    assert "اسم" in err(s.add_customer, {"name": " ", "phone": "01099998888"})
    assert "رقم" in err(s.add_customer, {"name": "x", "phone": "12"})
    assert "رقم" in err(s.add_customer, {"name": "x", "phone": "abc"})
    # the same phone can never be registered twice, however it is written
    for same in ("01001234567", "0100 123 4567", "+20 100 123 4567", "0020 100 123 4567", "٠١٠٠١٢٣٤٥٦٧"):
        assert "أحمد" in err(s.add_customer, {"name": "نسخة", "phone": same})
    assert s.q1("SELECT COUNT(*) FROM customers")[0] == 2
    assert s.find_customer_by_phone("+201001234567")["id"] == a and s.find_customer_by_phone("0111") is None
    # search by name and by phone (any notation)
    assert [r["id"] for r in s.list_customers("أحم")] == [a] and [r["id"] for r in s.list_customers("منى")] == [b]
    assert [r["id"] for r in s.list_customers("1112223")] == [b]
    assert [r["id"] for r in s.list_customers("٠١٠٠١٢٣")] == [a]
    assert [r["id"] for r in s.list_customers("01222223334")] == [b]                 # second phone
    assert [r["id"] for r in s.list_customers(kind="shipping")] == [b]
    assert [r["id"] for r in s.list_customers(kind="local")] == [a]
    assert len(s.list_customers()) == 2
    # editing: own phone is fine, somebody else's is not
    s.update_customer(a, {"name": "أحمد علي", "phone": "01001234567", "kind": "local", "address": "المنصورة"})
    assert s.get_customer(a)["name"] == "أحمد علي" and s.get_customer(a)["address"] == "المنصورة"
    assert "منى" in err(s.update_customer, a, {"name": "أحمد", "phone": "01112223334"})
    s.update_customer(a, {"name": "أحمد علي", "phone": "01055556666", "kind": "local"})
    assert s.find_customer_by_phone("01055556666")["id"] == a and s.find_customer_by_phone("01001234567") is None
    err(s.update_customer, 9999, {"name": "x", "phone": "01077778888"})


def test_sales_and_payments():
    s = new_store()
    pid = s.add_product({"name": "تيشيرت", "category": "تيشيرت", "retail_price": 250},
                        [{"color": "أسود", "size": z, "qty": 20, "cost": 100} for z in ("S", "M")])
    vs = {r["size"]: r["vid"] for r in s.list_variants()}
    ahmed = s.add_customer({"name": "أحمد", "phone": "01001234567", "kind": "local"})
    mona = s.add_customer({"name": "منى", "phone": "01112223334", "kind": "shipping", "governorate": "القاهرة",
                           "city": "مدينة نصر", "address": "شارع 9"})

    # --- quick sale to nobody: unchanged behaviour (paid in full, no customer) ---
    q = s.create_sale([{"variant_id": vs["S"], "qty": 1, "price": 250}])
    r = s.q1("SELECT * FROM v_invoices WHERE sale_id=?", (q,))
    assert r["customer_id"] is None and r["paid"] == 250 and r["due"] == 0
    assert s.receipt_data(q)["customer"] is None
    # --- a balance needs a registered customer ---
    assert "غير مسجل" in err(s.create_sale, [{"variant_id": vs["S"], "qty": 1, "price": 250}], paid=100)
    assert "أكبر" in err(s.create_sale, [{"variant_id": vs["S"], "qty": 1, "price": 250}], paid=300, customer_id=ahmed)
    assert "سالباً" in err(s.create_sale, [{"variant_id": vs["S"], "qty": 1, "price": 250}], paid=-1, customer_id=ahmed)
    assert "غير موجود" in err(s.create_sale, [{"variant_id": vs["S"], "qty": 1, "price": 250}], customer_id=999)
    assert s.q1("SELECT COUNT(*) FROM sales")[0] == 1                       # failed attempts left nothing behind
    assert s.q1("SELECT qty FROM variants WHERE id=?", (vs["S"],))[0] == 19

    # --- the same customer buys three times -> three independent invoices ---
    i1 = s.create_sale([{"variant_id": vs["S"], "qty": 2, "price": 250}], customer_id=ahmed)              # paid in full
    i2 = s.create_sale([{"variant_id": vs["M"], "qty": 4, "price": 250}], discount=100, customer_id=ahmed,
                       paid=400, payment_method="إنستاباي")                                                 # total 900, due 500
    i3 = s.create_sale([{"variant_id": vs["S"], "qty": 1, "price": 250}], customer_id=ahmed, paid=0)         # on account
    assert len({i1, i2, i3}) == 3
    inv = {i: s.q1("SELECT * FROM v_invoices WHERE sale_id=?", (i,)) for i in (i1, i2, i3)}
    assert (inv[i1]["paid"], inv[i1]["due"]) == (500, 0)
    assert (inv[i2]["payable"], inv[i2]["paid"], inv[i2]["due"]) == (900, 400, 500)
    assert (inv[i3]["payable"], inv[i3]["paid"], inv[i3]["due"]) == (250, 0, 250)
    assert s.q1("SELECT payment_method FROM sales WHERE id=?", (i1,))[0] == "نقدي"
    assert s.q1("SELECT payment_method FROM sales WHERE id=?", (i2,))[0] == "إنستاباي"
    hist = s.customer_invoices(ahmed)
    assert sorted(h["id"] for h in hist) == sorted([i1, i2, i3]) and all(h["customer_id"] == ahmed for h in hist)
    assert s.customer_invoices(mona) == []
    sm = s.customer_summary(ahmed)
    assert sm["n_invoices"] == 3
    approx(sm["total_purchases"], 500 + 900 + 250); approx(sm["total_paid"], 500 + 400 + 0); approx(sm["total_due"], 750)
    assert s.total_due() == 750
    # stock followed every sale
    assert s.q1("SELECT qty FROM variants WHERE id=?", (vs["S"],))[0] == 20 - 1 - 2 - 1
    assert s.q1("SELECT qty FROM variants WHERE id=?", (vs["M"],))[0] == 16

    # --- the invoice keeps the customer's data of that day ---
    snap = s.receipt_data(i2)["customer"]
    assert snap["name"] == "أحمد" and snap["phone"] == "01001234567" and snap["kind"] == "local"
    before = dump(s, ("sale_items", "sales"))
    s.update_customer(ahmed, {"name": "أحمد علي", "phone": "01055556666", "kind": "shipping", "governorate": "الجيزة",
                              "city": "الدقي", "address": "شارع التحرير"})
    assert dump(s, ("sale_items", "sales")) == before                        # editing the card rewrites no invoice
    assert s.receipt_data(i2)["customer"]["name"] == "أحمد" and s.receipt_data(i2)["customer"]["kind"] == "local"
    i4 = s.create_sale([{"variant_id": vs["M"], "qty": 1, "price": 250}], customer_id=ahmed)
    assert s.receipt_data(i4)["customer"]["governorate"] == "الجيزة"        # new invoices use the new data
    assert dump(s, ("sale_items",))["sale_items"][:len(before["sale_items"])] == before["sale_items"]
    s.create_sale([{"variant_id": vs["M"], "qty": 1, "price": 250}], customer_id=mona)
    for sid in (i1, i2, i3):                                                  # later sales never touch old invoices
        assert [tuple(r) for r in s.sale_lines(sid)] == [tuple(r) for r in s.sale_lines(sid)]
    assert dump(s, ("sale_items",))["sale_items"][:len(before["sale_items"])] == before["sale_items"]

    # --- later payments ---
    approx(s.record_payment(i2, 200, "نقدي"), 300); approx(s.q1("SELECT due FROM v_invoices WHERE sale_id=?", (i2,))[0], 300)
    assert "أكبر" in err(s.record_payment, i2, 301)
    assert "أكبر من صفر" in err(s.record_payment, i2, 0)
    assert "مسددة" in err(s.record_payment, i1, 10)                           # fully paid
    assert "غير موجودة" in err(s.record_payment, 9999, 10)
    assert s.record_payment(i2, 300, "محفظة إلكترونية") == 0
    assert [p["amount"] for p in s.invoice_payments(i2)] == [200, 300]
    assert s.q1("SELECT due FROM v_invoices WHERE sale_id=?", (i2,))[0] == 0 and s.total_due() == 250

    # --- a return lowers what the customer owes (and never makes the due negative) ---
    ln = s.sale_lines(i3)[0]["line_id"]
    s.return_item(ln, 1)
    r3 = s.q1("SELECT * FROM v_invoices WHERE sale_id=?", (i3,))
    assert (r3["payable"], r3["due"], r3["returned_value"]) == (0, 0, 250) and s.total_due() == 0
    ln2 = s.sale_lines(i1)[0]["line_id"]
    s.return_item(ln2, 2)                                                     # fully paid invoice fully returned
    assert s.q1("SELECT due FROM v_invoices WHERE sale_id=?", (i1,))[0] == 0
    assert s.customer_summary(ahmed)["total_due"] == 0
    # receipts carry the money picture
    d = s.receipt_data(i2)
    assert d["invoice"]["paid"] == 900 and d["invoice"]["due"] == 0 and len(d["payments"]) == 2


def test_dashboard_audit():
    """Every figure on the dashboard against an independent bookkeeping model, after every operation."""
    s = new_store()
    pid = s.add_product({"name": "تيشيرت", "retail_price": 250},
                        [{"color": "أسود", "size": z, "qty": q, "cost": 100} for z, q in (("S", 50), ("M", 50))])
    nope = s.add_product({"name": "بنطلون", "retail_price": 400}, [{"color": "أزرق", "size": "L", "qty": 0, "cost": 0}])
    vm = [r["vid"] for r in s.list_variants() if r["size"] == "M"][0]
    vs_ = [r["vid"] for r in s.list_variants() if r["size"] == "S"][0]
    cust = s.add_customer({"name": "عميل", "phone": "01099990000", "kind": "local"})
    log = []

    def check(label, qty, products_av, colors_av, sizes_av, low, out, due, value):
        L = s.live_stats()
        got = (L["stock_qty"], L["products_available"], L["colors_available"], L["sizes_available"], L["low_count"],
               L["out_count"], round(L["customers_due"], 2), round(L["stock_value"], 2))
        exp = (qty, products_av, colors_av, sizes_av, low, out, due, value)
        log.append((label, exp, got))
        assert got == exp, f"{label}: expected {exp} got {got}"
        # the dashboard dict carries the very same numbers
        assert s.dashboard("0000-01-01", "9999-12-31")["live"] == L

    check("البداية", 100, 1, 1, 2, 0, 1, 0, 10000)                          # بنطلون: مقاس نافد واحد
    i1 = s.create_sale([{"variant_id": vm, "qty": 10, "price": 250}], discount=100, customer_id=cust, paid=1000)
    check("بيع 10 قطع (دفع 1000 من 2400)", 90, 1, 1, 2, 0, 1, 1400, 9000)
    s.return_item(s.sale_lines(i1)[0]["line_id"], 2)
    check("إرجاع قطعتين (المتبقي ينزل)", 92, 1, 1, 2, 0, 1, 920, 9200)
    s.edit_variant(vm, new_qty=3)
    check("تقليل مخزون M إلى 3 (منخفض)", 53, 1, 1, 2, 1, 1, 920, 5300)
    s.edit_variant(vm, new_cost=50)
    check("تعديل تكلفة M إلى 50", 53, 1, 1, 2, 1, 1, 920, 5150)
    s.edit_variant(vm, new_qty=0)
    check("تصفير M (نافد)", 50, 1, 1, 1, 0, 2, 920, 5000)
    s.add_purchase([{"product_id": pid, "color": "أبيض", "size": "M", "qty": 5, "cost": 80}])
    check("شراء لون جديد 5×80", 55, 1, 2, 2, 0, 2, 920, 5400)
    s.record_payment(i1, 920, "نقدي")
    check("تحصيل المتبقي", 55, 1, 2, 2, 0, 2, 0, 5400)
    s.archive_product(pid)
    check("حذف المنتج كله", 0, 0, 0, 0, 0, 1, 0, 0)
    assert s.live_stats()["products_total"] == 1                              # بنطلون فقط

    # ---------- period figures: custom ranges, backdated sales ----------
    t = new_store()
    p = t.add_product({"name": "x", "retail_price": 100}, [{"color": "a", "size": "M", "qty": 0, "cost": 0}])
    t.add_purchase([{"product_id": p, "color": "a", "size": "M", "qty": 100, "cost": 60}], day(60)[:10])
    v = t.list_variants()[0]["vid"]
    sales = {}
    for n, qty in ((0, 5), (3, 4), (10, 3), (40, 2), (400, 1)):
        sales[n] = t.create_sale([{"variant_id": v, "qty": qty, "price": 100}], when=day(n))
    t.return_item(t.sale_lines(sales[3])[0]["line_id"], 1)
    t.add_purchase([{"product_id": p, "color": "a", "size": "M", "qty": 7, "cost": 70}], day(1)[:10])
    ranges = ["اليوم", "آخر 7 أيام", "الكل"]
    got = {}
    for name in ranges:
        a, b = period_range(name)
        sm = t.summary(a, b)
        got[name] = (sm["net_sales"], sm["n_invoices"], sm["purchases"], sm["returns_count"])
    assert got["اليوم"][:2] == (500, 1) and got["آخر 7 أيام"][:2] == (800, 2) and got["الكل"][:2] == (1400, 5)
    assert got["آخر 7 أيام"][2] == 490 and got["اليوم"][2] == 0 and got["الكل"][2] == 6000 + 490
    # the return of the 3-day-old invoice was EXECUTED today: counted by return date, while its money effect stays on the invoice date
    assert got["اليوم"][3] == 1 and got["آخر 7 أيام"][3] == 1 == got["الكل"][3]
    a, b = period_range("مخصص", (day(12)[:10], day(5)[:10]))                  # custom: the 10-day-old sale only
    cs = t.summary(a, b)
    assert (cs["net_sales"], cs["n_invoices"], cs["orig_sales"]) == (300, 1, 300)
    assert t.summary(*period_range("مخصص", (day(2)[:10], day(2)[:10])))["n_invoices"] == 0
    err_msg = None
    try:
        period_range("مخصص", (day(1)[:10], day(5)[:10]))
    except ValueError as e:
        err_msg = str(e)
    assert err_msg and "بعد" in err_msg
    # month / year follow the calendar; windows are always the same three
    m1, m2 = period_range("هذا الشهر"); y1, y2 = period_range("هذا العام")
    assert m1 == TODAY.replace(day=1).isoformat() and y1 == TODAY.replace(month=1, day=1).isoformat() and m2 == y2 == TODAY.isoformat()
    w = t.sales_windows()
    assert w["today"] == 500 and w["week"] == 800
    approx(w["month"], t.summary(m1, m2)["net_sales"])
    # separation of the concepts: sales / returns / discounts / net, and purchases of the period vs. all time
    a, b = period_range("الكل"); full = t.summary(a, b)
    assert full["orig_sales"] == 1500 and full["returns_value"] == 100 and full["orig_discount"] == 0
    assert full["net_sales"] == full["orig_sales"] - full["orig_discount"] - full["returns_value"]
    approx(full["gross"], full["revenue"] - full["cogs"])
    approx(full["net"], full["gross"] - full["discount"] - full["expense"])
    approx(t.summary(a, b)["purchases"], 6000 + 490)                         # history
    assert t.summary(*period_range("اليوم"))["purchases"] == 0               # period only
    # a sale returned completely stops counting as an invoice but is counted as a return
    t.return_item(t.sale_lines(sales[0])[0]["line_id"], 5)
    d0 = t.summary(*period_range("اليوم"))
    assert (d0["n_invoices"], d0["net_sales"], d0["returns_count"]) == (0, 0, 2)
    assert t.dashboard(*period_range("اليوم"))["sales_today"] == 0
    # several lines returned together = ONE return operation (same invoice + same moment)
    u = new_store(); up = u.add_product({"name": "y", "retail_price": 10}, [{"color": "a", "size": z, "qty": 5, "cost": 1} for z in ("S", "M")])
    sid = u.create_sale([{"variant_id": r["vid"], "qty": 2, "price": 10} for r in u.list_variants()])
    stamp = "2026-01-01 10:00:00"
    for ln in u.sale_lines(sid):
        u.return_item(ln["line_id"], 1, when=stamp)
    assert u.summary("0000-01-01", "9999-12-31")["returns_count"] == 1
    return log


def run(verbose=False):
    test_migration(); test_customers(); test_sales_and_payments()
    log = test_dashboard_audit()
    if verbose:
        print(f"{'العملية':<36}{'المتوقع (قطع, منتجات, ألوان, مقاسات, منخفض, نافد, مستحق, قيمة)':<70}المعروض")
        for label, exp, got in log:
            print(f"{label:<36}{str(exp):<70}{got}")
    print("v1.4 database tests passed")


if __name__ == "__main__":
    run(verbose=True)
