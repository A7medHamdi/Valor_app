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
print("finance OK")
