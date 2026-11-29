"""v1.1: audited edits of qty/price/cost, migration of an old database, 'ثري كامل' purchases."""
import shutil
import sqlite3
import tempfile
from pathlib import Path

from valor.db import SCHEMA, Store, ValidationError, pre_upgrade_backup


def err(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValidationError as e:
        return str(e)
    raise AssertionError("expected ValidationError")


def approx(a, b, tol=0.011):
    assert abs(a - b) <= tol, f"{a} != {b}"


def run():
    tmp = Path(tempfile.mkdtemp())

    # ================= 1) migration of an OLD database keeps every record =================
    db = tmp / "old.db"
    s = Store(db)
    pid = s.add_product({"name": "قديم", "category": "هودي", "retail_price": 500},
                        [{"color": "أسود", "size": "M", "qty": 6, "cost": 200}])
    vid = s.list_variants()[0]["vid"]
    sid = s.create_sale([{"variant_id": vid, "qty": 2, "price": 500}], discount=20)
    s.conn.execute("INSERT INTO stock_adjustments(variant_id,adj_date,old_qty,new_qty,reason) "
                   "VALUES(?,?,?,?,?)", (vid, "2026-10-01 10:00:00", 5, 4, "جرد قديم"))
    before = ([tuple(r) for r in s.q("SELECT * FROM variants")], [tuple(r) for r in s.q("SELECT * FROM sale_items")],
              [tuple(r) for r in s.q("SELECT * FROM purchases")], s.summary())
    s.conn.execute("DROP TABLE change_log")                                   # simulate pre-1.1 file
    s.conn.execute("DELETE FROM settings WHERE key='adj_migrated'")
    s.close()
    bk = tmp / "bk"
    safety = pre_upgrade_backup(db, bk)
    assert safety and safety.exists()
    assert pre_upgrade_backup(tmp / "nope.db", bk) is None
    s = Store(db)                                                              # upgrade happens here
    after = ([tuple(r) for r in s.q("SELECT * FROM variants")], [tuple(r) for r in s.q("SELECT * FROM sale_items")],
             [tuple(r) for r in s.q("SELECT * FROM purchases")], s.summary())
    assert before == after, "old data changed by migration"
    hist = s.change_history()
    assert len(hist) == 1 and hist[0]["reason"] == "جرد قديم" and hist[0]["old_value"] == 5
    s.close(); s = Store(db)                                                   # reopening is idempotent
    assert len(s.change_history()) == 1
    assert pre_upgrade_backup(db, bk) is None                                  # already upgraded
    old_copy = sqlite3.connect(safety)
    assert old_copy.execute("SELECT COUNT(*) FROM sale_items").fetchone()[0] == 1
    old_copy.close()

    # ================= 2) audited editing: qty / cost / price =================
    s2 = Store(tmp / "e.db")
    pid = s2.add_product({"name": "هودي", "category": "هودي", "retail_price": 600},
                         [{"color": "أسود", "size": "M", "qty": 10, "cost": 300},
                          {"color": "أسود", "size": "L", "qty": 5, "cost": 300}])
    vm = s2.q1("SELECT id FROM variants WHERE size='M'")[0]
    vl = s2.q1("SELECT id FROM variants WHERE size='L'")[0]
    sale1 = s2.create_sale([{"variant_id": vm, "qty": 4, "price": 600}], discount=40)
    summary_before = s2.summary()
    lines_before = [tuple(r) for r in s2.sale_lines(sale1)]
    n_purchases = s2.q1("SELECT COUNT(*) FROM purchases")[0]

    assert s2.edit_variant(vm, new_qty=9, new_cost=350, new_price=700, reason="تصحيح") == ["qty", "cost", "price"]
    assert s2.q1("SELECT qty, avg_cost FROM variants WHERE id=?", (vm,))["qty"] == 9
    assert s2.get_product(pid)["retail_price"] == 700
    # NOT a purchase, and old sales/profits are untouched
    assert s2.q1("SELECT COUNT(*) FROM purchases")[0] == n_purchases
    assert s2.summary() == summary_before
    assert [tuple(r) for r in s2.sale_lines(sale1)] == lines_before
    h = s2.change_history()
    assert [(x["kind"], x["old_value"], x["new_value"], x["reason"]) for x in reversed(h)] == [
        ("qty", 6, 9, "تصحيح"), ("cost", 300, 350, "تصحيح"), ("price", 600, 700, "تصحيح")]
    assert h[0]["change_date"] and h[0]["product_name"] == "هودي"
    # new sale uses the NEW cost/price; old stays
    sale2 = s2.create_sale([{"variant_id": vm, "qty": 1, "price": 700}])
    assert s2.sale_lines(sale2)[0]["unit_cost"] == 350 and s2.sale_lines(sale1)[0]["unit_cost"] == 300
    # no-op / invalid edits write nothing
    n = len(s2.change_history())
    err(s2.edit_variant, vm, new_qty=8, new_cost=350, new_price=700)          # qty is now 8 -> unchanged? (9-1)
    assert len(s2.change_history()) == n
    err(s2.edit_variant, vm, new_qty=-1)
    err(s2.edit_variant, vm, new_cost=-5)
    err(s2.edit_variant, vm, new_price=-5)
    err(s2.edit_variant, 99999, new_qty=1)
    assert len(s2.change_history()) == n
    # atomic: a bad value never leaves a half-applied edit
    err(s2.edit_variant, vm, new_qty=3, new_cost=-1)
    assert s2.q1("SELECT qty FROM variants WHERE id=?", (vm,))["qty"] == 8
    # update_product logs price changes too
    s2.update_product(pid, {"name": "هودي", "category": "هودي", "retail_price": 650})
    assert s2.change_history("price")[0]["new_value"] == 650
    s2.update_product(pid, {"name": "هودي 2", "category": "هودي", "retail_price": 650})
    assert len(s2.change_history("price")) == 2                                 # name change only: no log
    # weighted average still behaves after a manual cost edit
    s2.add_purchase([{"product_id": pid, "color": "أسود", "size": "M", "qty": 8, "cost": 450}])
    approx(s2.q1("SELECT avg_cost FROM variants WHERE id=?", (vm,))["avg_cost"], (8 * 350 + 8 * 450) / 16, 0.001)
    # manual quantity edit with empty reason is allowed (reason optional)
    s2.adjust_stock(vl, 7)
    assert s2.change_history("qty")[0]["reason"] == ""

    # ================= 3) 'ثري كامل' purchase: remove a size, edit qty/cost per size =================
    s3 = Store(tmp / "f.db")
    tid = s3.add_product({"name": "T-Shirt", "category": "تيشيرت", "retail_price": 250},
                         [{"color": c, "size": z, "qty": 0, "cost": 0} for c in ("أسود", "أبيض")
                          for z in ("S", "M", "L", "XL", "XXL")])
    assert s3.full_set_sizes(tid) == ["S", "M", "L", "XL", "XXL"]
    assert s3.full_set_sizes(s3.add_product({"name": "جديد", "retail_price": 1}, [])) == ["S", "M", "L", "XL", "XXL"]
    # black: S removed, others with their own qty/cost; white added in the SAME invoice
    lines = [{"product_id": tid, "color": "أسود", "size": z, "qty": q, "cost": k}
             for z, q, k in (("M", 5, 100), ("L", 8, 110), ("XL", 4, 120), ("XXL", 2, 130))]
    lines += [{"product_id": tid, "color": "أبيض", "size": "M", "qty": 3, "cost": 105}]
    batch = s3.add_purchase(lines, "2026-11-20", "مورد")

    def qty(color, size):
        return s3.q1("SELECT qty FROM variants WHERE product_id=? AND color=? AND size=?", (tid, color, size))["qty"]
    assert [qty("أسود", z) for z in ("S", "M", "L", "XL", "XXL")] == [0, 5, 8, 4, 2]   # S untouched
    assert qty("أبيض", "M") == 3 and qty("أبيض", "S") == 0
    rows = s3.q("SELECT * FROM purchases WHERE batch_id=? ORDER BY id", (batch,))
    assert len(rows) == 5 and all(r["size"] != "S" for r in rows) and {r["batch_id"] for r in rows} == {batch}
    approx(s3.q1("SELECT avg_cost FROM variants WHERE product_id=? AND color='أسود' AND size='L'", (tid,))[0], 110)
    approx(sum(r["qty"] * r["unit_cost"] for r in rows), 5 * 100 + 8 * 110 + 4 * 120 + 2 * 130 + 3 * 105)
    # a failing line anywhere cancels the whole invoice (no half-saved full set)
    stock = s3.q1("SELECT SUM(qty) FROM variants")[0]
    err(s3.add_purchase, [{"product_id": tid, "color": "أسود", "size": "S", "qty": 5, "cost": 90},
                          {"product_id": tid, "color": "أسود", "size": "M", "qty": 0, "cost": 90}])
    assert s3.q1("SELECT SUM(qty) FROM variants")[0] == stock
    # purchases never touch the audit log of manual edits
    assert s3.change_history() == []
    # a full set for a colour that has no variants yet creates exactly the chosen sizes
    s3.add_purchase([{"product_id": tid, "color": "بيج", "size": z, "qty": 2, "cost": 80} for z in ("M", "XL")])
    assert sorted(r["size"] for r in s3.q("SELECT size FROM variants WHERE color='بيج'")) == ["M", "XL"]
    print("v1.1 tests passed")
