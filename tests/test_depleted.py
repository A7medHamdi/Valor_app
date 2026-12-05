"""Sold-out sizes: what they had before running out, replayed from the whole history."""
import tempfile
from pathlib import Path

from tests.test_v14 import dump
from valor.db import Store


def run():
    s = Store(Path(tempfile.mkdtemp()) / "d.db")
    n = [0]

    def tick():                                   # history in strict time order (the real app has real timestamps)
        n[0] += 1
        return f"2026-02-01 {10 + n[0] // 60:02d}:{n[0] % 60:02d}:00"

    pid = s.add_product({"name": "تيشيرت", "retail_price": 100}, [])
    sizes = ["M", "L", "XL", "S", "2XL", "R", "A", "A2", "N"]
    s.add_variants(pid, [{"color": "أسود", "size": z, "qty": 0, "cost": 0} for z in sizes])
    v = {r["size"]: r["vid"] for r in s.list_variants()}

    def buy(z, q):
        s.add_purchase([{"product_id": pid, "color": "أسود", "size": z, "qty": q, "cost": 20}])
        s.conn.execute("UPDATE purchases SET created_at=? WHERE id=(SELECT MAX(id) FROM purchases)", (tick(),))

    def sell(z, q):
        return s.create_sale([{"variant_id": v[z], "qty": q, "price": 100}], when=tick())

    def ret(sid, q):
        s.return_item(s.sale_lines(sid)[0]["line_id"], q, when=tick())

    def adj(z, new):
        s.edit_variant(v[z], new_qty=new, reason="x")
        s.conn.execute("UPDATE change_log SET change_date=? WHERE id=(SELECT MAX(id) FROM change_log)", (tick(),))

    buy("M", 10); sell("M", 6)                                    # M: 4 left            -> not depleted
    buy("L", 6); sell("L", 6)                                     # L: sold out, had 6
    buy("XL", 2); buy("XL", 1); sell("XL", 3)                     # two purchases before the sell-out -> 3
    buy("S", 10); sell("S", 10); buy("S", 5); sell("S", 5)        # two cycles: last had 5, 15 came in overall
    buy("2XL", 6); sell("2XL", 6); buy("2XL", 4)                  # restocked -> no longer depleted
    buy("R", 6); r = sell("R", 6); ret(r, 1); sell("R", 1)        # a return is NOT new stock -> had 6
    buy("A", 10); adj("A", 7); sell("A", 7)                       # 3 damaged by hand, then sold -> had 10
    buy("A2", 5); adj("A2", 8); sell("A2", 8)                     # 3 found by hand -> had 8
    # N: never stocked
    assert not s.stock_mismatches()                               # the history explains every balance
    frozen = {t: dump(s, (t,)) for t in ("purchases", "sale_items", "returns", "change_log", "variants")}
    got = {d["size"]: (d["was"], d["total_in"]) for d in s.depleted_sizes()}
    assert got == {"L": (6, 6), "XL": (3, 3), "S": (5, 15), "R": (6, 6), "A": (10, 10), "A2": (8, 8), "N": (None, 0)}, got
    assert "M" not in got and "2XL" not in got                    # still in stock / restocked: status follows automatically
    assert {t: dump(s, (t,)) for t in frozen} == frozen           # nothing in the history was touched
    assert [d["size"] for d in s.depleted_sizes(pid, "أسود")] == sorted(got, key=lambda z: z)[:0] or len(s.depleted_sizes(pid, "أسود")) == 7
    assert s.depleted_sizes(pid, "أبيض") == []
    # a sold-out size that is restocked leaves the list; one that sells out again comes back with the new cycle
    buy("L", 3)
    assert "L" not in {d["size"] for d in s.depleted_sizes()}
    sell("L", 3)
    assert {d["size"]: d["was"] for d in s.depleted_sizes()}["L"] == 3
    assert {d["size"]: d["total_in"] for d in s.depleted_sizes()}["L"] == 9
    # hidden products are not listed
    s.archive_product(pid)
    assert s.depleted_sizes() == []
    print("depleted-sizes tests passed")


if __name__ == "__main__":
    run()
