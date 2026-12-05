"""Run:  python -m tests.test_core   (no extra libraries needed except openpyxl)"""
import os
import tempfile
from pathlib import Path

from openpyxl import load_workbook

from valor import excel_report
from valor.arabic import parse_int, parse_number, parse_date, fmt_date
from valor.db import Store, ValidationError


def approx(a, b, tol=0.011):
    assert abs(a - b) <= tol, f"{a} != {b}"


def expect_error(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValidationError as e:
        return str(e)
    raise AssertionError("expected ValidationError")


def run():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "v.db"
    s = Store(db)

    # --- products & variants -------------------------------------------------
    pid = s.add_product({"name": "هودي VALOR", "category": "هودي", "fabric": "فليس", "retail_price": 600},
                        [{"color": "أسود", "size": "M", "qty": 5, "cost": 300},
                         {"color": "أسود", "size": "L", "qty": 8, "cost": 300},
                         {"color": "أبيض", "size": "M", "qty": 3, "cost": 320},
                         {"color": "أبيض", "size": "XL", "qty": 4, "cost": 320}])
    assert s.get_product(pid)["sku"] == "VLR-0001"
    pid2 = s.add_product({"name": "تيشيرت", "category": "تيشيرت", "fabric": "قطن", "retail_price": 250}, [])
    assert s.get_product(pid2)["sku"] == "VLR-0002"
    expect_error(s.add_product, {"name": ""}, [])
    expect_error(s.add_product, {"name": "x"}, [{"color": "a", "size": "M", "qty": 1, "cost": 1},
                                                   {"color": "a", "size": "M", "qty": 1, "cost": 1}])
    assert len(s.list_variants()) == 4
    assert len(s.list_variants(color="أبيض")) == 2 and len(s.list_variants(size="M")) == 2
    d = s.dashboard("0000-01-01", "9999-12-31")
    assert d["n_products"] == 2 and d["stock_qty"] == 20

    cur = [s]

    def var(color, size):
        return cur[0].q1("SELECT * FROM variants WHERE product_id=? AND color=? AND size=?", (pid, color, size))

    # --- purchase at a different price -> weighted average -------------------
    s.add_purchase([{"product_id": pid, "color": "أسود", "size": "M", "qty": 5, "cost": 360}],
                   "2026-11-01", "مورد 1")
    bm = var("أسود", "M")
    assert bm["qty"] == 10 and abs(bm["avg_cost"] - 330) < 1e-9
    assert len(s.purchase_history()) == 5  # 4 opening + 1
    # new variant created through a purchase
    s.add_purchase([{"product_id": pid, "color": "رمادي", "size": "S", "qty": 2, "cost": 310}])
    assert var("رمادي", "S")["qty"] == 2

    # --- sale ---------------------------------------------------------------
    sid = s.create_sale([{"variant_id": bm["id"], "qty": 4, "price": 600},
                         {"variant_id": var("أبيض", "M")["id"], "qty": 2, "price": 650}],
                        discount=100, extra_expense=20, customer_name="أحمد")
    assert var("أسود", "M")["qty"] == 6 and var("أبيض", "M")["qty"] == 1
    sm = s.summary()
    approx(sm["revenue"], 3700); approx(sm["cogs"], 4 * 330 + 2 * 320)
    approx(sm["discount"], 100); approx(sm["expense"], 20)
    approx(sm["gross"], 3700 - 1960); approx(sm["net"], 3700 - 1960 - 100 - 20)
    assert sm["items"] == 6 and sm["n_sales"] == 1
    approx(sm["avg_profit_per_item"], 1620 / 6)
    lines = s.sale_lines(sid)
    approx(sum(l["eff_discount"] for l in lines), 100)
    approx(sum(l["expense"] for l in lines), 20)

    # later cost change must NOT alter the old sale's cost
    s.add_purchase([{"product_id": pid, "color": "أسود", "size": "M", "qty": 10, "cost": 500}])
    approx(var("أسود", "M")["avg_cost"], (6 * 330 + 10 * 500) / 16, 0.001)
    approx(s.summary()["cogs"], 1960)
    s.update_product(pid, {"name": "هودي VALOR جديد", "retail_price": 999, "category": "هودي", "fabric": "فليس"})
    assert s.sale_lines(sid)[0]["product_name"] == "هودي VALOR"

    # --- overselling & atomicity ---------------------------------------------
    stock_before = [(r["vid"], r["qty"]) for r in s.list_variants()]
    expect_error(s.create_sale, [{"variant_id": bm["id"], "qty": 1, "price": 600},
                                 {"variant_id": var("أبيض", "M")["id"], "qty": 5, "price": 650}])
    assert stock_before == [(r["vid"], r["qty"]) for r in s.list_variants()], "partial sale leaked"
    assert s.q1("SELECT COUNT(*) FROM sales")[0] == 1
    expect_error(s.create_sale, [{"variant_id": bm["id"], "qty": 0, "price": 1}])
    expect_error(s.create_sale, [{"variant_id": bm["id"], "qty": 1, "price": 100}], discount=500)
    expect_error(s.create_sale, [])

    # --- return ---------------------------------------------------------------
    net_before = s.summary()["net"]
    line_bm = [l for l in lines if l["color"] == "أسود"][0]
    refund = s.return_item(line_bm["line_id"], 1, "مقاس غير مناسب")
    assert var("أسود", "M")["qty"] == 17
    approx(refund, 600 - line_bm["eff_discount"] / 4, 0.02)
    sm = s.summary()
    approx(sm["revenue"], 3700 - 600); approx(sm["cogs"], 1960 - 330)
    approx(sm["net"], sm["revenue"] - sm["cogs"] - sm["discount"] - sm["expense"])
    expect_error(s.return_item, line_bm["line_id"], 4)
    s.return_item(line_bm["line_id"], 3)  # remaining
    approx(s.sale_lines(sid)[0]["eff_discount"], 0)  # discount fully reversed, no rounding drift

    # --- stock adjustment ----------------------------------------------------
    v = var("أبيض", "XL")
    expect_error(s.adjust_stock, v["id"], -1, "x")
    s.adjust_stock(v["id"], 1, "جرد - قطعة تالفة")
    assert var("أبيض", "XL")["qty"] == 1 and len(s.change_history("qty")) == 1
    assert any(r["vid"] == v["id"] for r in s.low_stock())

    # --- reports --------------------------------------------------------------
    assert s.profit_by_product() and s.profit_by_category() and s.profit_by_date() and s.best_sellers("0", "9")
    assert s.sales_history(search="أحمد") and s.sales_history(search="هودي") and s.sales_history(search="S-00001")
    assert not s.sales_history(search="غير موجود")

    # --- Excel ---------------------------------------------------------------
    xl = tmp / "VALOR_Sales_Report.xlsx"
    s.create_sale([{"variant_id": var("أسود", "L")["id"], "qty": 2, "price": 600}])
    ok, msg = excel_report.sync_report(db, xl)
    assert ok, msg
    wb = load_workbook(xl)
    assert wb.sheetnames == ["سجل المبيعات", "المخزون", "المشتريات", "ملخص الأرباح"]
    ws = wb["سجل المبيعات"]
    assert ws.max_row == 1 + 3 and ws.auto_filter.ref and ws.sheet_view.rightToLeft
    assert wb["المخزون"].max_row == 1 + len(s.list_variants())
    # previous records always survive another sync
    s.create_sale([{"variant_id": var("أسود", "L")["id"], "qty": 1, "price": 600}])
    excel_report.sync_report(db, xl)
    assert load_workbook(xl)["سجل المبيعات"].max_row == 1 + 4
    # date-range export
    rng = tmp / "range.xlsx"
    ok, _ = excel_report.sync_report(db, rng, "2000-01-01", "2000-01-02")
    assert ok and load_workbook(rng)["سجل المبيعات"].max_row <= 2
    # locked Excel file must never affect the sale
    real = os.replace
    def locked(*a, **k): raise PermissionError("locked")
    excel_report.os.replace = locked
    try:
        before = s.q1("SELECT COUNT(*) FROM sales")[0]
        sid3 = s.create_sale([{"variant_id": var("أسود", "L")["id"], "qty": 1, "price": 600}])
        ok, msg = excel_report.sync_report(db, xl)
        assert not ok and "مفتوح" in msg
        assert s.q1("SELECT COUNT(*) FROM sales")[0] == before + 1
        assert s.get_setting("excel_pending") == "1"
    finally:
        excel_report.os.replace = real
    ok, _ = excel_report.sync_report(db, xl)
    assert ok and Store(db).get_setting("excel_pending") == "0"
    assert load_workbook(xl)["سجل المبيعات"].max_row == 1 + 5
    excel_report.write_template(tmp / "template.xlsx")
    assert (tmp / "template.xlsx").exists()

    # --- persistence ---------------------------------------------------------
    snapshot = ([tuple(r) for r in s.list_variants()], s.summary())
    s.close()
    s2 = Store(db)
    cur[0] = s2
    assert snapshot == ([tuple(r) for r in s2.list_variants()], s2.summary())
    assert s2.integrity_ok()

    # --- backup / restore ----------------------------------------------------
    bk = tmp / "backups"
    f = s2.backup_to(bk / "manual.db")
    n_sales = s2.q1("SELECT COUNT(*) FROM sales")[0]
    s2.create_sale([{"variant_id": var("أسود", "L")["id"], "qty": 1, "price": 600}])
    assert s2.q1("SELECT COUNT(*) FROM sales")[0] == n_sales + 1
    safety = s2.restore_from(f, bk)
    assert s2.q1("SELECT COUNT(*) FROM sales")[0] == n_sales and safety.exists()
    expect_error(s2.restore_from, tmp / "v.db.nonexistent", bk)
    junk = tmp / "junk.db"; junk.write_bytes(b"not a database at all")
    expect_error(s2.restore_from, junk, bk)
    assert s2.q1("SELECT COUNT(*) FROM sales")[0] == n_sales  # still intact after bad restore
    s2.auto_backup(bk)
    assert list(bk.glob("auto_*.db"))

    # --- archive -------------------------------------------------------------
    s2.archive_product(pid)
    assert all(p["id"] != pid for p in s2.list_products())
    assert s2.sales_history()  # history stays

    # --- Arabic input --------------------------------------------------------
    assert parse_number("٥٠٫٥") == 50.5 and parse_int("١٢") == 12 and parse_number("1,250") == 1250
    assert parse_date("٢٠٢٦/١١/٢٨") == "2026-11-28"
    assert fmt_date("2026-11-28") == "28 نوفمبر 2026"
    for bad in ("abc", "", "1.5"):
        try:
            parse_int(bad); raise AssertionError(bad)
        except ValueError:
            pass
    from tests.test_v11 import run as run_v11
    run_v11()
    from tests.test_v12 import run as run_v12
    run_v12()
    from tests.test_v13 import run as run_v13
    run_v13()
    from tests.test_concurrency import run as run_conc
    run_conc()
    from tests.test_v14 import run as run_v14
    run_v14()
    from tests.test_receipt import run as run_receipt
    run_receipt()
    from tests.test_v141 import run as run_v141
    run_v141()
    from tests.test_whatsapp import run as run_wa
    run_wa()
    from tests.test_depleted import run as run_dep
    run_dep()
    print("ALL CORE TESTS PASSED")


if __name__ == "__main__":
    run()
