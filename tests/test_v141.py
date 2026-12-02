"""v1.4.1: link OLD invoices to customers without touching anything else."""
import tempfile
from pathlib import Path

from tests.test_v14 import dump, err, make_v13_database
from valor.db import Store

TABLES = ("sale_items", "purchases", "variants", "returns", "change_log", "payments", "products")


def snapshot(s):
    return ({t: dump(s, (t,)) for t in TABLES},
            [tuple(r) for r in s.q("SELECT id,sale_date,note,discount,extra_expense,paid_amount,payment_method FROM sales ORDER BY id")],
            s.summary("0000-01-01", "9999-12-31"), s.stock_value(), s.total_due(), s.live_stats()["stock_qty"])


def run():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "old.db"
    s1, s2 = make_v13_database(db)                  # real v1.3-shaped database with two legacy invoices
    s = Store(db)
    base = snapshot(s)
    # --- new customer created from the invoice screen and attached to BOTH old invoices (bulk) ---
    cid = s.link_invoices_customer([s1, s2], new_customer={"name": "سلمى", "phone": "01234567890", "kind": "shipping",
                                                           "governorate": "الجيزة", "city": "الدقي", "address": "شارع التحرير 3",
                                                           "delivery_note": "بجوار المسجد"})
    assert snapshot(s) == base, "linking changed something other than customer data"
    assert s.get_customer(cid)["kind"] == "shipping"
    sm = s.customer_summary(cid)
    assert sm["n_invoices"] == 2 and abs(sm["total_purchases"] - (1750 + 600)) < 0.01     # 2nd had 1 of 2 pieces returned
    assert abs(sm["total_paid"] - sm["total_purchases"]) < 0.01 and sm["total_due"] == 0   # legacy = paid in full
    assert sorted(h["id"] for h in s.customer_invoices(cid)) == [s1, s2]
    rc = s.receipt_data(s1)["customer"]
    assert rc["name"] == "سلمى" and rc["governorate"] == "الجيزة" and rc["address"] == "شارع التحرير 3"
    assert s.q1("SELECT customer_name FROM sales WHERE id=?", (s1,))[0] == "سلمى"
    # --- linking to an already registered customer / re-linking one invoice elsewhere ---
    other = s.add_customer({"name": "كريم", "phone": "01099887766", "kind": "local"})
    s.link_invoices_customer([s2], customer_id=other)
    assert [h["id"] for h in s.customer_invoices(other)] == [s2] and [h["id"] for h in s.customer_invoices(cid)] == [s1]
    assert snapshot(s)[:2] == base[:2]
    # --- all-or-nothing and error cases leave no trace ---
    n_cust = s.q1("SELECT COUNT(*) FROM customers")[0]
    before = [tuple(r) for r in s.q("SELECT id,customer_id,customer_name,customer_phone,customer_snapshot FROM sales ORDER BY id")]
    assert "غير موجودة" in err(s.link_invoices_customer, [s1, 9999], customer_id=other)
    assert "مسجل بالفعل" in err(s.link_invoices_customer, [s1], new_customer={"name": "نسخة", "phone": "+20 109 988 7766"})
    assert "اختر" in err(s.link_invoices_customer, [])
    assert "اختر" in err(s.link_invoices_customer, [s1])
    assert "اختر" in err(s.link_invoices_customer, [s1], customer_id=other, new_customer={"name": "x", "phone": "01011112222"})
    assert "العنوان" in err(s.link_invoices_customer, [s1], new_customer={"name": "x", "phone": "01011112222", "kind": "shipping",
                                                                          "governorate": "g", "city": "c"})
    assert "غير موجود" in err(s.link_invoices_customer, [s1], customer_id=4242)
    assert s.q1("SELECT COUNT(*) FROM customers")[0] == n_cust
    assert [tuple(r) for r in s.q("SELECT id,customer_id,customer_name,customer_phone,customer_snapshot FROM sales ORDER BY id")] == before
    # --- a NEW-style invoice with a balance: moving it moves the balance, payments stay ---
    pid = s.add_product({"name": "x", "retail_price": 100}, [{"color": "a", "size": "M", "qty": 9, "cost": 40}])
    v = s.q1("SELECT id FROM variants WHERE product_id=?", (pid,))[0]
    sid = s.create_sale([{"variant_id": v, "qty": 3, "price": 100}], customer_id=cid, paid=100)
    s.record_payment(sid, 50)
    pay = dump(s, ("payments",))
    assert s.customer_summary(cid)["total_due"] == 150
    s.link_invoices_customer([sid], customer_id=other)
    assert s.customer_summary(cid)["total_due"] == 0 and s.customer_summary(other)["total_due"] == 150
    assert dump(s, ("payments",)) == pay and s.total_due() == 150
    print("v1.4.1 invoice-linking tests passed")
    test_ledger()


def test_ledger():
    """Stock rebuilt from the whole history; each colour/size independent; a correction is never counted twice."""
    s = Store(Path(tempfile.mkdtemp()) / "l.db")
    pid = s.add_product({"name": "ت", "retail_price": 100},
                        [{"color": c, "size": z, "qty": 10, "cost": 50} for c in ("أسود", "أبيض") for z in ("M", "L")])
    v = {(r["color"], r["size"]): r["vid"] for r in s.list_variants()}
    s.add_purchase([{"product_id": pid, "color": "أسود", "size": "M", "qty": 5, "cost": 60}])         # +5
    sid = s.create_sale([{"variant_id": v[("أسود", "M")], "qty": 4, "price": 100},
                         {"variant_id": v[("أبيض", "L")], "qty": 3, "price": 100}])                    # -4 / -3
    s.return_item(s.sale_lines(sid)[0]["line_id"], 1)                                                  # +1
    s.edit_variant(v[("أبيض", "M")], new_qty=7, reason="جرد")                                          # -3 (manual)
    expect = {("أسود", "M"): 12, ("أسود", "L"): 10, ("أبيض", "M"): 7, ("أبيض", "L"): 7}
    led = {(r["color"], r["size"]): (r["stored"], r["ledger"]) for r in s.stock_ledger()}
    assert {k: x[1] for k, x in led.items()} == expect and all(a == b for a, b in led.values()) and not s.stock_mismatches()
    frozen = (dump(s, ("purchases", "sale_items", "returns")), s.summary("0000-01-01", "9999-12-31"))
    # a legacy inconsistency (stored balance that no movement explains), in two different variants
    s.conn.execute("UPDATE variants SET qty=qty+9 WHERE id=?", (v[("أسود", "L")],))
    s.conn.execute("UPDATE variants SET qty=qty-2 WHERE id=?", (v[("أبيض", "M")],))
    bad = {(r["color"], r["size"]): (r["stored"], r["ledger"]) for r in s.stock_mismatches()}
    assert bad == {("أسود", "L"): (19, 10), ("أبيض", "M"): (5, 7)}
    fixed, skipped = s.apply_ledger()
    assert (fixed, skipped) == (2, []) and not s.stock_mismatches()
    assert {(r["color"], r["size"]): r["qty"] for r in s.list_variants()} == expect
    assert (dump(s, ("purchases", "sale_items", "returns")), s.summary("0000-01-01", "9999-12-31")) == frozen   # history untouched
    assert s.apply_ledger() == (0, []) and not s.stock_mismatches()          # running it again changes nothing (no double count)
    s.create_sale([{"variant_id": v[("أسود", "L")], "qty": 2, "price": 100}])  # later sales keep the ledger balanced
    s.add_purchase([{"product_id": pid, "color": "أبيض", "size": "L", "qty": 4, "cost": 55}])
    s.edit_variant(v[("أسود", "M")], new_qty=1, reason="تالف")
    assert not s.stock_mismatches() and s.live_stats()["stock_qty"] == sum(r["ledger"] for r in s.stock_ledger())
    # a database built by the previous version: stored balances agree with the rebuilt ones
    dbp = Path(tempfile.mkdtemp()) / "o.db"
    make_v13_database(dbp)
    assert not Store(dbp).stock_mismatches()
    print("v1.4.1 stock-ledger tests passed")


if __name__ == "__main__":
    run()
