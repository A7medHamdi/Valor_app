import tempfile
from pathlib import Path

from valor.db import Store, ValidationError, today_str
from valor.excel_report import build_workbook

s = Store(Path(tempfile.mkdtemp()) / "v.db")
pid = s.add_product({"name": "p", "retail_price": 100}, [{"color": "c", "size": "M", "qty": 5, "cost": 40}])
assert s.summary()["paid_purchases"] == 0 and s.cash_movements() == []
s.set_cash_opening(1000)
line = [{"product_id": pid, "color": "c", "size": "M", "qty": 5, "cost": 60}]
a = s.add_purchase(line, source="cash")                     # -300
b = s.add_purchase(line, source="owner")                    # +300 -300
assert s.cash_summary()["balance"] == 700
vid = s.q1("SELECT id FROM variants")[0]
sale = s.create_sale([{"variant_id": vid, "qty": 2, "price": 100}], extra_expense=10)   # +200 -10
item = s.sale_lines(sale)[0]["line_id"]
s.return_item(item, 1)                                      # -100
assert s.cash_summary()["balance"] == 790
s.save_expense(today_str(), "الإيجار", 90)
assert s.cash_summary()["balance"] == 700
m = s.summary()
assert m["net_final"] == m["net"] - 90 and m["owner_funds"] == 300 and m["paid_purchases"] == 600
s.edit_purchase_line(s.invoice_lines(b)[0]["id"], 4, 60)
assert s.cash_summary()["balance"] == 700 and s.summary()["owner_funds"] == 240
s.cancel_invoice(a)
assert s.cash_summary()["balance"] == 1000 and not s.stock_mismatches()
assert s.add_purchase(line, source="cash") > b
try:
    s.cancel_invoice(999) or s.save_fund(today_str(), -1)
    raise SystemExit("negative accepted")
except ValidationError:
    pass
build_workbook(s)
# old invoice: unspecified until reviewed, then mixed; moving a line to another product
s2 = Store(Path(tempfile.mkdtemp()) / "v.db")
x = s2.add_product({"name": "x", "retail_price": 1})
y = s2.add_product({"name": "y", "retail_price": 1})
old = s2.add_purchase([{"product_id": x, "color": "c", "size": "M", "qty": 4, "cost": 50}])
s2.conn.execute("UPDATE purchases SET created_at='2020-01-01 00:00:00', purchase_date='2020-01-01'")
s2.set_cash_opening(500)
assert s2.purchase_invoices()[0]["source"] is None
s2.set_funding(old, "mixed", 80, 120)
s2.set_funding(old, "mixed", 80, 120)
assert s2.cash_summary()["balance"] == 500 and s2.summary()["owner_funds"] == 80      # before activation
line_id = s2.invoice_lines(old)[0]["id"]
s2.edit_purchase_line(line_id, 4, 50, y, "c", "L")
assert [(r["qty"], r["avg_cost"]) for r in s2.q("SELECT * FROM variants ORDER BY id")] == [(0, 50), (4, 50)]
assert not s2.stock_mismatches() and s2.stock_value() == 200 and len(s2.purchase_log(old)) == 3
new = s2.add_purchase([{"product_id": x, "color": "c", "size": "M", "qty": 2, "cost": 100}], source="cash")
s2.set_funding(new, "mixed", 50, 150)
assert s2.cash_summary()["balance"] == 350
s2.set_funding(new, "owner")
assert s2.cash_summary()["balance"] == 500
s2.set_funding(new, None)
assert s2.cash_summary()["balance"] == 500 and s2.summary()["owner_funds"] == 80
print("finance OK")
