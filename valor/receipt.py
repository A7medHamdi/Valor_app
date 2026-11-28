"""Printable receipt: an RTL HTML page opened in the browser (Ctrl+P to print)."""
import html
from pathlib import Path

from .arabic import fmt_datetime, fmt_money


def receipt_html(data) -> str:
    sale, lines, sym = data["sale"], data["lines"], data["symbol"]
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(l['product_name'])}<br><small>{e(l['color'])} / {e(l['size'])}</small></td>"
        f"<td>{l['eff_qty']}</td><td>{l['unit_price']:,.2f}</td><td>{l['revenue']:,.2f}</td></tr>"
        for l in lines if l["eff_qty"] > 0)
    subtotal = sum(l["revenue"] for l in lines)
    discount = sum(l["eff_discount"] for l in lines)
    customer = f"<p>العميل: {e(sale['customer_name'])}</p>" if sale["customer_name"] else ""
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>إيصال {e(data['sale_no'])}</title>
<style>
body{{font-family:Tajawal,Cairo,'Segoe UI',Tahoma,sans-serif;max-width:340px;margin:20px auto;color:#111}}
h1{{text-align:center;letter-spacing:6px;margin:0}} .c{{text-align:center;color:#555;font-size:13px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}}
th{{background:#111;color:#fff;padding:6px}} td{{padding:6px;border-bottom:1px solid #ddd;text-align:center}}
.t{{display:flex;justify-content:space-between;margin-top:6px;font-size:14px}}
.g{{font-weight:bold;font-size:17px;border-top:2px solid #111;padding-top:8px;margin-top:10px}}
@media print{{body{{margin:0}}}}
</style></head><body>
<h1>{e(data['store'])}</h1><p class="c">إيصال بيع رقم {e(data['sale_no'])}<br>{fmt_datetime(sale['sale_date'])}</p>
{customer}
<table><tr><th>الصنف</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr>{rows}</table>
<div class="t"><span>المجموع</span><span>{fmt_money(subtotal, sym)}</span></div>
<div class="t"><span>الخصم</span><span>{fmt_money(discount, sym)}</span></div>
<div class="t g"><span>الإجمالي المطلوب</span><span>{fmt_money(subtotal - discount, sym)}</span></div>
<p class="c" style="margin-top:20px">شكراً لتسوقكم معنا</p></body></html>"""


def write_receipt(data, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{data['sale_no']}.html"
    p.write_text(receipt_html(data), encoding="utf-8")
    return p
