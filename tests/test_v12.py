"""v1.2: inventory grouped as product+colour rows with sizes inside. Read-only view: data must be untouched."""
import tempfile
from pathlib import Path

from valor.db import Store


def dump(s):
    """Every row of every business table, to prove nothing is modified."""
    out = {}
    for t in ("products", "variants", "purchases", "sales", "sale_items", "returns", "stock_adjustments",
              "change_log"):
        out[t] = [tuple(r) for r in s.q(f"SELECT * FROM {t} ORDER BY id")]
    return out


def run():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "g.db"
    s = Store(db)

    # ---- the user's example: T-Shirt black S5 M8 L12 XL4, white S3 M6 L10 (+ another product) ----
    tee = s.add_product({"name": "تيشيرت", "category": "تيشيرت", "retail_price": 250},
                        [{"color": "أسود", "size": z, "qty": q, "cost": 100} for z, q in
                         (("L", 12), ("S", 5), ("XL", 4), ("M", 8))] +
                        [{"color": "أبيض", "size": z, "qty": q, "cost": 110} for z, q in
                         (("S", 3), ("M", 6), ("L", 10))])
    hood = s.add_product({"name": "هودي", "category": "هودي", "retail_price": 600},
                         [{"color": "أسود", "size": "M", "qty": 2, "cost": 300}])

    g = {(r["pid"], r["color"]): r for r in s.list_color_groups()}
    assert len(s.list_color_groups()) == 3 == len(g)                     # each product+colour exactly once
    assert g[(tee, "أسود")]["qty"] == 29 and g[(tee, "أبيض")]["qty"] == 19 and g[(hood, "أسود")]["qty"] == 2
    assert g[(tee, "أسود")]["n_sizes"] == 4
    assert [r["size"] for r in s.color_sizes(tee, "أسود")] == ["S", "M", "L", "XL"]          # natural size order
    assert [(r["size"], r["qty"]) for r in s.color_sizes(tee, "أبيض")] == [("S", 3), ("M", 6), ("L", 10)]
    approx_cost = g[(tee, "أسود")]["value"] / g[(tee, "أسود")]["qty"]
    assert abs(approx_cost - 100) < 1e-9

    # ---- totals always equal the sum of the sizes ----
    def check_totals():
        for r in s.list_color_groups():
            sizes = s.color_sizes(r["pid"], r["color"])
            assert r["qty"] == sum(x["qty"] for x in sizes), r["name"]
            assert r["n_sizes"] == len(sizes)
        assert sum(r["qty"] for r in s.list_color_groups()) == s.q1("SELECT SUM(qty) FROM variants")[0]
    check_totals()

    # ---- manual edit of one size moves the colour total (and is logged) ----
    vm = [r for r in s.color_sizes(tee, "أسود") if r["size"] == "M"][0]["vid"]
    s.edit_variant(vm, new_qty=10, reason="جرد")
    assert {(r["pid"], r["color"]): r for r in s.list_color_groups()}[(tee, "أسود")]["qty"] == 31
    assert s.change_history("qty")[0]["new_value"] == 10
    check_totals()

    # ---- a sale deducts exactly the chosen size ----
    vl = [r for r in s.color_sizes(tee, "أسود") if r["size"] == "L"][0]["vid"]
    s.create_sale([{"variant_id": vl, "qty": 5, "price": 250}])
    sizes = {r["size"]: r["qty"] for r in s.color_sizes(tee, "أسود")}
    assert sizes == {"S": 5, "M": 10, "L": 7, "XL": 4}
    assert {(r["pid"], r["color"]): r for r in s.list_color_groups()}[(tee, "أبيض")]["qty"] == 19   # other colour untouched
    check_totals()

    # ---- purchase / full-size-run add to the right sizes only ----
    s.add_purchase([{"product_id": tee, "color": "أسود", "size": z, "qty": q, "cost": 120}
                    for z, q in (("M", 2), ("XL", 6))])                  # S and L not bought
    sizes = {r["size"]: r["qty"] for r in s.color_sizes(tee, "أسود")}
    assert sizes == {"S": 5, "M": 12, "L": 7, "XL": 10}
    check_totals()
    s.add_purchase([{"product_id": tee, "color": "بيج", "size": z, "qty": 3, "cost": 90} for z in ("S", "M")])
    assert len(s.list_color_groups()) == 4                               # a new colour becomes a new row

    # ---- filters at product+colour level ----
    assert {(r["pid"], r["color"]) for r in s.list_color_groups(color="أسود")} == {(tee, "أسود"), (hood, "أسود")}
    assert [r["color"] for r in s.list_color_groups(search="أبيض")] == ["أبيض"]          # search matches colour
    assert {r["pid"] for r in s.list_color_groups(search="هودي")} == {hood}
    assert {r["pid"] for r in s.list_color_groups(category="تيشيرت")} == {tee}
    assert {(r["pid"], r["color"]) for r in s.list_color_groups(size="XL")} == {(tee, "أسود")}   # colours that HAVE the size
    low = {(r["pid"], r["color"]): r["n_low"] for r in s.list_color_groups(only_low=True)}   # alert level = 3
    assert low == {(hood, "أسود"): 1, (tee, "أبيض"): 1, (tee, "بيج"): 2}, low    # black tee (5,10,7,10) is fine
    s.edit_variant(vm, new_qty=0)                                        # a zero size flags its colour
    assert (tee, "أسود") in {(r["pid"], r["color"]) for r in s.list_color_groups(only_low=True)}
    s.archive_product(hood)
    assert (hood, "أسود") not in {(r["pid"], r["color"]) for r in s.list_color_groups()}

    # ---- ~90 existing combinations: every one survives, totals match, read-only ----
    s2 = Store(tmp / "big.db")
    for i in range(6):                                                   # 6 products x 5 colours x 3 sizes = 90
        s2.add_product({"name": f"منتج {i}", "category": "تيشيرت", "retail_price": 100 + i},
                       [{"color": c, "size": z, "qty": i + k + 1, "cost": 50 + i}
                        for k, c in enumerate(("أسود", "أبيض", "رمادي", "كحلي", "بيج")) for z in ("S", "M", "L")])
    sid = s2.create_sale([{"variant_id": s2.q1("SELECT id FROM variants LIMIT 1")[0], "qty": 1, "price": 120}])
    s2.edit_variant(s2.q1("SELECT id FROM variants LIMIT 1 OFFSET 4")[0], new_qty=99, reason="x")
    before = dump(s2)
    groups = s2.list_color_groups()
    assert s2.q1("SELECT COUNT(*) FROM variants")[0] == 90 and len(groups) == 30
    assert sum(r["qty"] for r in groups) == s2.q1("SELECT SUM(qty) FROM variants")[0]
    assert abs(sum(r["value"] for r in groups) - s2.q1("SELECT SUM(qty*avg_cost) FROM variants")[0]) < 1e-6
    assert sum(len(s2.color_sizes(r["pid"], r["color"])) for r in groups) == 90   # no size lost in the grouping
    s2.close(); s2 = Store(tmp / "big.db")                               # reopening (upgrade path) changes nothing
    s2.list_color_groups(); s2.list_color_groups(only_low=True)
    assert dump(s2) == before
    assert s2.sale_lines(sid)[0]["unit_price"] == 120
    print("v1.2 tests passed")
