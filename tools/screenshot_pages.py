"""Design check for WINDOWS (used by the optional 'VALOR design screenshots' workflow; not part of the app).

Opens the real application on a THROWAWAY demo database (a temp folder, never your real data), visits every
page and saves one PNG per page into ./screenshots.  The window is deliberately kept small (1000x700) so that
clipped numbers / overflowing layouts show up; on a normal screen everything has more room.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["VALOR_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import ImageGrab  # noqa: E402

from valor.config import Paths, resource_path  # noqa: E402
from valor.db import Store  # noqa: E402


def seed(s):
    tee = s.add_product({"name": "تيشيرت VALOR", "category": "تيشيرت", "fabric": "قطن", "retail_price": 250},
                        [{"color": c, "size": z, "qty": q, "cost": 100 + i * 5}
                         for i, c in enumerate(("أسود", "أبيض")) for z, q in (("S", 5), ("M", 8), ("L", 12), ("XL", 2))])
    hood = s.add_product({"name": "هودي VALOR", "category": "هودي", "fabric": "فليس", "retail_price": 650},
                         [{"color": "أسود", "size": z, "qty": 6, "cost": 310} for z in ("M", "L", "XL")])
    for vid_color, size, qty in (("أسود", "M", 3), ("أبيض", "L", 2), ("أسود", "S", 1)):
        v = s.q1("SELECT id FROM variants WHERE product_id=? AND color=? AND size=?", (tee, vid_color, size))[0]
        s.create_sale([{"variant_id": v, "qty": qty, "price": 250}], discount=10, customer_name="عميل تجريبي")
    v = s.q1("SELECT id FROM variants WHERE product_id=? AND size='L'", (hood,))[0]
    s.create_sale([{"variant_id": v, "qty": 2, "price": 650}])
    mona = s.add_customer({"name": "منى عبد الرحمن", "phone": "01112223334", "kind": "shipping", "governorate": "الإسكندرية",
                           "city": "سيدي جابر", "area": "شارع البحر", "address": "عمارة 5 شقة 12", "delivery_note": "بجوار الصيدلية"})
    ahmed = s.add_customer({"name": "أحمد محمد", "phone": "01001234567", "kind": "local"})
    s.create_sale([{"variant_id": v, "qty": 1, "price": 650}], customer_id=mona, paid=300, payment_method="إنستاباي")
    s.create_sale([{"variant_id": v, "qty": 1, "price": 650}], customer_id=ahmed)


def main():
    from valor.ui.app import ValorApp
    paths = Paths().ensure()
    store = Store(paths.db)
    seed(store)
    app = ValorApp(paths, store)
    app.minsize(800, 600)
    app.geometry("1000x700+0+0")
    out = Path("screenshots"); out.mkdir(exist_ok=True)
    for i, key in enumerate(app.pages, 1):
        app.show(key)
        if key == "inventory":
            pg = app.pages["inventory"]
            try:
                pg.table.tree.selection_set("0"); pg.show_sizes()
            except Exception as e:
                print("could not preselect:", e)
        for _ in range(6):
            app.update(); time.sleep(0.15)
        x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(out / f"{i:02d}_{key}.png")
        print("saved", key)
    from valor.receipt_render import render_receipt, save_png
    last = store.q1("SELECT MAX(id) FROM sales")[0]
    for w in (58, 80):                                   # the exact bitmap that goes to the printer / PDF
        data = store.receipt_data(last); data["logo"] = True
        save_png(render_receipt(data, w), out / f"receipt_{w}mm.png")
    app.destroy()


if __name__ == "__main__":
    main()
