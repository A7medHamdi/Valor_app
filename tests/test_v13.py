"""v1.3: inventory-cost valuation. An independent exact model (Fractions) is compared with the program.

Run alone for the full expected-vs-actual table:   python -m tests.test_v13
"""
import random
import tempfile
from fractions import Fraction as Fr
from pathlib import Path

from valor.db import Store, ValidationError


def new_store():
    return Store(Path(tempfile.mkdtemp()) / "c.db")


def rnd2(x):                       # the program's rule: each size rounded to the nearest piastre
    return Fr(round(x * 100)) / 100


class Model:
    """Weighted-average cost, written independently of db.py."""

    def __init__(self):
        self.st = {}               # key -> [qty, avg]
        self.sales = []            # [key, qty, unit_cost, returned]

    def buy(self, k, q, c):
        o = self.st.setdefault(k, [0, Fr(0)])
        o[1] = (o[0] * o[1] + q * Fr(str(c))) / (o[0] + q); o[0] += q

    def sell(self, k, q):
        self.sales.append([k, q, self.st[k][1], 0]); self.st[k][0] -= q; return len(self.sales) - 1

    def give_back(self, i, q):
        k, _, uc, _ = self.sales[i]; o = self.st[k]
        o[1] = (o[0] * o[1] + q * uc) / (o[0] + q); o[0] += q; self.sales[i][3] += q

    def set_qty(self, k, q):
        self.st[k][0] = q

    def set_cost(self, k, c):
        self.st[k][1] = Fr(str(c))

    def value(self, keys=None):
        return sum(rnd2(q * a) for k, (q, a) in self.st.items() if keys is None or k in keys)

    def exact(self):
        return sum(q * a for q, a in self.st.values())


def run(verbose=False):
    rows = []

    def check(name, expected, actual, tol=0.005):
        rows.append((name, float(expected), float(actual)))
        assert abs(float(expected) - float(actual)) <= tol, f"{name}: expected {float(expected):.2f} got {float(actual):.2f}"

    # ======================= the user's scenarios, step by step =======================
    s = new_store()
    pid = s.add_product({"name": "تيشيرت", "category": "تيشيرت", "retail_price": 250},
                        [{"color": "أسود", "size": "M", "qty": 10, "cost": 100}])
    vm = s.list_variants()[0]["vid"]
    check("1) 10 قطع × 100", 1000, s.stock_value())
    s.add_purchase([{"product_id": pid, "color": "أسود", "size": "M", "qty": 5, "cost": 120}])
    check("2) شراء 5 × 120  (متوسط 106.6667)", 10 * 100 + 5 * 120, s.stock_value())
    spent = s.summary()["purchases"]
    s.edit_variant(vm, new_qty=12, reason="تقليل 3 قطع")
    check("3) تقليل 3 قطع  (12 × 106.6667)", Fr(12) * Fr(1600, 15), s.stock_value())
    check("   'المشتريات' تفضل 1600 (تراكمي، ماينزلش)", 1600, s.summary()["purchases"])
    assert s.summary()["purchases"] == spent
    s.edit_variant(vm, new_cost=90, reason="تصحيح تكلفة")
    check("4) تعديل التكلفة 106.67 ← 90  (12 × 90)", 12 * 90, s.stock_value())
    sid = s.create_sale([{"variant_id": vm, "qty": 2, "price": 250}])
    check("5) بيع قطعتين  (10 × 90)", 10 * 90, s.stock_value())
    check("   تكلفة البضاعة المباعة (2 × 90)", 180, s.summary()["cogs"])
    s.return_item(s.sale_lines(sid)[0]["line_id"], 1)
    check("6) مرتجع قطعة بتكلفة بيعها  (11 × 90)", 11 * 90, s.stock_value())
    check("   COGS بعد المرتجع (1 × 90)", 90, s.summary()["cogs"])
    s.add_variants(pid, [{"color": "أسود", "size": "L", "qty": 8, "cost": 100}])
    check("7) مقاس L: 8 × 100 → اللون = M + L", 11 * 90 + 8 * 100, s.stock_value(pid, "أسود"))
    s.add_purchase([{"product_id": pid, "color": "أسود", "size": "L", "qty": 4, "cost": 110}])
    check("8) شراء L: 4 × 110 (متوسط L=103.3333)", 11 * 90 + 12 * Fr(1240, 12), s.stock_value(pid, "أسود"))
    vl = [r for r in s.color_sizes(pid, "أسود") if r["size"] == "L"][0]["vid"]
    s.edit_variant(vl, new_cost=80)
    check("9) تكلفة L من 103.33 إلى 80 (12 × 80)", 11 * 90 + 12 * 80, s.stock_value(pid, "أسود"))
    s.add_variants(pid, [{"color": "أبيض", "size": "M", "qty": 5, "cost": 50}])
    check("10) لون جديد: أبيض 5 × 50 (الإجمالي)", 11 * 90 + 12 * 80 + 250, s.stock_value())
    check("    قيمة الأبيض لوحده", 250, s.stock_value(pid, "أبيض"))
    check("    قيمة الأسود لوحده", 11 * 90 + 12 * 80, s.stock_value(pid, "أسود"))
    s.edit_variant(vl, new_qty=0); s.hide_variant(vl)
    check("11) حذف مقاس L بعد تصفيره", 11 * 90 + 250, s.stock_value())
    pid2 = s.add_product({"name": "هودي", "category": "هودي", "retail_price": 600},
                         [{"color": "أسود", "size": z, "qty": 4, "cost": 300} for z in ("M", "L", "XL")])
    check("12) منتج جديد: 3 مقاسات × 4 × 300", 11 * 90 + 250 + 3600, s.stock_value())
    s.archive_product(pid2)
    check("13) حذف المنتج بالكامل (هودي)", 11 * 90 + 250, s.stock_value())
    vw = s.q1("SELECT id FROM variants WHERE product_id=? AND color='أبيض'", (pid,))[0]
    s.edit_variant(vw, new_qty=0); s.hide_variant(vw)
    check("14) حذف لون كامل (الأبيض)", 11 * 90, s.stock_value())
    assert {g["color"] for g in s.list_color_groups()} == {"أسود"}
    # history that must never change
    assert s.summary()["cogs"] == 90 and len(s.sale_lines(sid)) == 1 and s.sale_lines(sid)[0]["unit_cost"] == 90
    # 8 purchase rows were created above (opening M, +M, opening L, +L, white, hoodie x3): edits/deletes removed none
    assert s.q1("SELECT COUNT(*) FROM purchases")[0] == 8

    # ===== one rule everywhere: size -> colour -> total must add up on every screen =====
    t = new_store()
    p3 = t.add_product({"name": "جاكيت", "retail_price": 999}, [])
    for c in ("أسود", "كحلي"):
        t.add_purchase([{"product_id": p3, "color": c, "size": z, "qty": q, "cost": co}
                        for z, q, co in (("S", 7, 33.33), ("M", 11, 41.17), ("L", 13, 58.59))])
    t.add_purchase([{"product_id": p3, "color": "أسود", "size": "M", "qty": 9, "cost": 47.31}])
    groups = t.list_color_groups()
    assert abs(sum(g["value"] for g in groups) - t.stock_value()) < 1e-9
    for g in groups:
        assert abs(g["value"] - sum(r["value"] for r in t.color_sizes(g["pid"], g["color"]))) < 1e-9
        assert abs(g["value"] - t.stock_value(g["pid"], g["color"])) < 1e-9
    assert abs(sum(r["value"] for r in t.list_variants()) - t.stock_value()) < 1e-9
    assert abs(t.dashboard("0", "9")["stock_value"] - t.stock_value()) < 1e-9
    check("15) مجموع اللونين = إجمالي المخزون = الداشبورد", t.stock_value(), sum(g["value"] for g in groups))

    # ===== the cent-drift bug: big quantities used to be off by up to 0.04 =====
    u = new_store()
    p4 = u.add_product({"name": "x", "retail_price": 1}, [{"color": "a", "size": "M", "qty": 381, "cost": 191.96}])
    u.add_purchase([{"product_id": p4, "color": "a", "size": "M", "qty": 382, "cost": 99.26}])
    check("16) 381×191.96 + 382×99.26 (كان بيطلع فرق 0.04)", Fr(381) * Fr("191.96") + Fr(382) * Fr("99.26"),
          u.stock_value(), 0.0051)

    # ===== random operation sequences vs the independent model =====
    rng = random.Random(2026)
    r = new_store(); m = Model()
    pr = r.add_product({"name": "عشوائي", "retail_price": 100}, [])
    keys = [(c, z) for c in ("أسود", "أبيض", "بيج") for z in ("S", "M", "L", "XL")]
    vids = {}
    for step in range(400):
        op = rng.choice(["buy", "buy", "sell", "sell", "return", "qty", "cost"])
        k = rng.choice(keys)
        if op == "buy":
            q, c = rng.randint(1, 40), round(rng.uniform(20, 300), 2)
            r.add_purchase([{"product_id": pr, "color": k[0], "size": k[1], "qty": q, "cost": c}]); m.buy(k, q, c)
            vids[k] = r.q1("SELECT id FROM variants WHERE product_id=? AND color=? AND size=?", (pr, *k))[0]
        elif k in m.st and op == "sell" and m.st[k][0] > 0:
            q = rng.randint(1, m.st[k][0])
            sid = r.create_sale([{"variant_id": vids[k], "qty": q, "price": 500}])
            m.sell(k, q)
            line = r.sale_lines(sid)[0]["line_id"]
            if rng.random() < .3:
                rq = rng.randint(1, q); r.return_item(line, rq); m.give_back(len(m.sales) - 1, rq)
        elif k in m.st and op == "qty":
            q = rng.randint(0, 60)
            if q != m.st[k][0]:
                r.edit_variant(vids[k], new_qty=q); m.set_qty(k, q)
        elif k in m.st and op == "cost":
            c = round(rng.uniform(20, 300), 2)
            if abs(float(m.st[k][1]) - c) > 5e-5:
                r.edit_variant(vids[k], new_cost=c); m.set_cost(k, c)
        if step % 20 == 0 or step == 399:
            for kk, (q, a) in m.st.items():
                row = r.q1("SELECT qty, ROUND(qty*avg_cost,2) v FROM variants WHERE id=?", (vids[kk],))
                assert row["qty"] == q, (step, kk, row["qty"], q)
                assert abs(row["v"] - float(rnd2(q * a))) <= 0.0101, (step, kk, row["v"], float(rnd2(q * a)))
            assert abs(r.stock_value() - float(m.exact())) <= 0.005 * len(m.st) + 1e-6, (step, r.stock_value(), float(m.exact()))
    check("17) 400 عملية عشوائية: القيمة النهائية (برنامج / نموذج مستقل)", m.exact(), r.stock_value(), 0.005 * len(m.st))
    assert r.integrity_ok()

    # roll-forward: opening + purchases + returns - COGS +/- manual edits == closing (no double counting)
    w = new_store(); wp = w.add_product({"name": "ت", "retail_price": 1}, [])
    w.add_purchase([{"product_id": wp, "color": "a", "size": "M", "qty": 10, "cost": 100}])
    wv = w.list_variants()[0]["vid"]
    w.add_purchase([{"product_id": wp, "color": "a", "size": "M", "qty": 5, "cost": 120}])
    sid = w.create_sale([{"variant_id": wv, "qty": 4, "price": 300}])
    w.return_item(w.sale_lines(sid)[0]["line_id"], 1)
    avg = 1600 / 15
    expected = 1600 - 4 * avg + 1 * avg                      # purchases - COGS + returned stock
    check("18) فواتير + مرتجع: مشتريات − COGS + مرتجع = المخزون", expected, w.stock_value())
    assert w.summary()["purchases"] == 1600                  # purchases never double-counted by sales/returns

    if verbose:
        print(f"{'السيناريو':<62}{'المتوقع':>14}{'المعروض':>14}")
        for n, e, a in rows:
            print(f"{n:<62}{e:>14,.2f}{a:>14,.2f}")
    print("v1.3 cost-valuation tests passed")


if __name__ == "__main__":
    run(verbose=True)
