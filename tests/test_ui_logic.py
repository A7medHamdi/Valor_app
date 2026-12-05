"""Exercises the real UI code (pages/app) on top of STUB widgets, since a display
is not required to catch NameErrors, bad SQL, wrong arguments and broken flows.
This does NOT test how anything looks: that needs a real Windows screen."""
import sys
import tempfile
import types
from pathlib import Path

NOTES = []


class W:
    def __init__(self, *a, **k):
        self.text = ""
        self.values = k.get("values", [])
        self.kw = k
        self._entry = self
        self.tree = self
        self._rows = {}
        self.cmd = k.get("command")
        self.sel = None

    def get(self):
        return self.text
    def set(self, v):
        self.text = v
    def insert(self, i, t=None, *a, **k):
        if t is None or isinstance(i, str) and not isinstance(i, int) and a == () and k == {} and t is None:
            return None
        if i == "" and "values" in k:           # Treeview.insert(parent, index, iid=..., values=...)
            self._rows[k["iid"]] = k["values"]; return k["iid"]
        if isinstance(t, str) and t == "end" and "iid" in k:
            self._rows[k["iid"]] = k["values"]; return k["iid"]
        self.text += str(t)
    def delete(self, *a):
        if a and a[0] == 0:
            self.text = ""
        elif a:
            for x in a: self._rows.pop(x, None)
    def get_children(self): return list(self._rows)
    def selection(self): return (self.sel,) if getattr(self, "sel", None) else ()
    def configure(self, *a, **k):
        if "values" in k: self.values = k["values"]
        if "text" in k: self.text = k["text"]
        self.kw.update(k)
    cget = lambda self, k: self.kw.get(k)
    def winfo_width(self): return 900
    def winfo_height(self): return 300
    def winfo_toplevel(self): return self
    def wait_window(self): pass
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


class Win(W):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)


def install_stubs():
    ctk = types.ModuleType("customtkinter")
    for n in ["CTkFrame", "CTkLabel", "CTkButton", "CTkEntry", "CTkComboBox", "CTkSegmentedButton",
              "CTkCheckBox", "CTkScrollableFrame", "CTkToplevel", "CTkFont", "CTk", "CTkImage"]:
        setattr(ctk, n, type(n, (W,), {}))
    ctk.set_appearance_mode = lambda m: None
    tk = types.ModuleType("tkinter")
    tk.Canvas = type("Canvas", (W,), {}); tk.TclError = Exception; tk.Tk = W
    font = types.ModuleType("tkinter.font"); font.families = lambda: ["Segoe UI"]
    ttk = types.ModuleType("tkinter.ttk")
    ttk.Treeview = type("Treeview", (W,), {}); ttk.Style = W; ttk.Scrollbar = W
    fd = types.ModuleType("tkinter.filedialog")
    fd.askopenfilename = lambda **k: ""; fd.asksaveasfilename = lambda **k: ""
    tk.font, tk.ttk, tk.filedialog = font, ttk, fd
    sys.modules.update({"customtkinter": ctk, "tkinter": tk, "tkinter.font": font, "tkinter.ttk": ttk,
                        "tkinter.filedialog": fd})


def run():
    install_stubs()
    from valor.config import Paths
    from valor.db import Store
    from valor.ui import pages, widgets
    from valor.ui.app import ValorApp

    msgs = []
    pages.notify = lambda parent, m, kind="info": msgs.append((kind, m))
    widgets.notify = pages.notify
    pages.confirm = lambda *a, **k: True

    paths = Paths(tempfile.mkdtemp()).ensure()
    store = Store(paths.db)
    pid = store.add_product({"name": "هودي VALOR", "category": "هودي", "fabric": "فليس", "retail_price": 600},
                            [{"color": "أسود", "size": "M", "qty": 5, "cost": 300},
                             {"color": "أبيض", "size": "L", "qty": 2, "cost": 320}])
    app = ValorApp(paths, store)
    app._poll_excel = lambda: None
    for key in app.pages:                      # every page builds and refreshes against real data
        app.show(key)
    assert app.pages["dashboard"].cards["qty"]._v.text.startswith("7")

    # ---- sale flow through the page
    sp = app.pages["sale"]; app.show("sale")
    assert list(sp.pmap), "product list empty"
    sp.product.set(next(iter(sp.pmap))); sp.on_product()
    assert sp.color.get() in ("أسود", "أبيض"), sp.color.get()
    sp.color.set("أسود"); sp.on_color(); sp.size.get() == "M"
    sp.qty.delete(0, "end"); sp.qty.insert(0, "٣")          # Arabic digit
    sp.add_to_cart(); assert not msgs, msgs
    assert sp.cart[0]["qty"] == 3
    sp.qty.delete(0, "end"); sp.qty.insert(0, "3"); sp.add_to_cart()
    assert msgs and "المتاح" in msgs[-1][1], msgs      # 3 + 3 > 5 is rejected in the cart
    msgs.clear()
    sp.discount.delete(0, "end"); sp.discount.insert(0, "50"); sp.totals()      # (a real key press does this)
    sp.checkout()
    assert store.q1("SELECT qty FROM variants WHERE color='أسود'")[0] == 2, (msgs, sp.paid.get(), sp.net_lbl.text, sp._paid_touched, sp.customer_id)
    assert store.q1("SELECT COUNT(*) FROM sales")[0] == 1 and not sp.cart

    # ---- purchase flow
    pu = app.pages["purchase"]; app.show("purchase")
    pu.product.set(next(iter(pu.pmap))); pu.on_product()
    pu.color.set("أسود"); pu.size.set("M"); pu.qty.insert(0, "10"); pu.cost.insert(0, "360")
    pu.add_line(); assert len(pu.lines) == 1, msgs
    pu.save()
    assert store.q1("SELECT qty FROM variants WHERE color='أسود'")[0] == 12, msgs

    # ---- product dialog (create) and settings
    dlg = pages.ProductDialog(app.pages["products"])
    dlg.name.insert(0, "تيشيرت"); dlg.price.insert(0, "250"); dlg.cat.set("تيشيرت")
    c, s, q, k = dlg.rows[0]; c.set("أبيض"); s.set("L"); q.insert(0, "4"); k.insert(0, "100")
    dlg.save()
    assert store.q1("SELECT COUNT(*) FROM products")[0] == 2, msgs
    st = app.pages["settings"]; st.name.delete(0, "end"); st.name.insert(0, "VALOR 2"); st.save()
    assert store.get_setting("store_name") == "VALOR 2"

    # ---- history, return, reports, receipt
    hp = app.pages["history"]; app.show("history")
    hp.table.tree.sel = "1"; hp.detail()
    rd = pages.ReturnDialog(hp, 1); rd.ents[0].delete(0, "end"); rd.ents[0].insert(0, "1"); rd.go()
    assert store.q1("SELECT qty FROM variants WHERE color='أسود'")[0] == 13, msgs
    # ================= v1.1 =================
    made, btns = [], {}
    o_entry, o_button = pages.entry, pages.button
    pages.entry = lambda *a, **k: (made.append(o_entry(*a, **k)), made[-1])[1]
    pages.button = lambda parent, text, cmd, *a, **k: (btns.__setitem__(text, cmd), o_button(parent, text, cmd, *a, **k))[1]

    def settext(e, v):
        e.delete(0, "end"); e.insert(0, v)

    # ---- inventory: audited edit of qty / cost / price (not a purchase, history untouched)
    ip = app.pages["inventory"]; app.show("inventory")
    vrow = [r for r in store.list_variants() if r["color"] == "أسود"][0]
    giid = [i for i, key in ip._groups.items() if key == (vrow["pid"], vrow["color"])][0]
    ip.table.tree.sel = giid; ip.show_sizes()                  # click the colour row ...
    ip.sizes.tree.sel = str(vrow["vid"])                      # ... then pick the size in its details
    n_pur, summ = store.q1("SELECT COUNT(*) FROM purchases")[0], store.summary()
    ip.adjust()
    q_e, k_e, p_e, w_e = made[-4:]
    settext(q_e, "٢٠"); settext(k_e, "250"); settext(p_e, "800"); settext(w_e, "تصحيح من الاختبار")
    btns["حفظ التعديل"]()
    v = store.q1("SELECT qty, avg_cost FROM variants WHERE id=?", (vrow["vid"],))
    assert v["qty"] == 20 and v["avg_cost"] == 250, msgs
    assert store.get_product(vrow["pid"])["retail_price"] == 800
    assert [r["kind"] for r in store.change_history()][:3] == ["price", "cost", "qty"]
    assert store.q1("SELECT COUNT(*) FROM purchases")[0] == n_pur and store.summary() == summ
    ip.adjust(); settext(made[-4], "20"); settext(made[-3], "250"); settext(made[-2], "800")
    btns["حفظ التعديل"]()                                   # nothing changed -> clear Arabic message, nothing logged
    assert msgs[-1][0] == "error" and "لم تغيّر" in msgs[-1][1]; msgs.pop()
    ip.show_adjustments()                                   # audit-log viewer builds with real rows

    # ---- purchase: full size run (ثري كامل)
    store.add_product({"name": "T-Shirt", "category": "تيشيرت", "retail_price": 250},
                      [{"color": c, "size": z, "qty": 0, "cost": 0} for c in ("أسود", "أبيض")
                       for z in ("S", "M", "L", "XL", "XXL")])
    created, Orig = [], pages.FullSetDialog
    class Cap(Orig):
        def __init__(s, *a, **k):
            super().__init__(*a, **k); created.append(s)
    pages.FullSetDialog = Cap
    pu = app.pages["purchase"]; app.show("purchase"); pu.lines = []; pu.redraw()
    tee = [k for k in pu.pmap if k.startswith("T-Shirt")][0]
    pu.product.set(tee); pu.on_product(); pu.color.set("أسود"); settext(pu.qty, ""); settext(pu.cost, "")
    pu.full_set()
    dlg = created[-1]
    assert dlg.sizes == ["S", "M", "L", "XL", "XXL"]
    dlg.remove(dlg.rows[0])                                 # remove S
    assert [r[0] for r in dlg.rows] == ["M", "L", "XL", "XXL"]
    for size, _, qe, ke in dlg.rows:
        settext(ke, {"M": "100", "L": "110", "XL": "120", "XXL": "130"}[size])
    settext(dlg.rows[0][2], "5"); settext(dlg.rows[1][2], "8"); settext(dlg.rows[2][2], "4")   # XXL left blank
    dlg.confirm_set()
    assert [(l["size"], l["qty"], l["cost"]) for l in pu.lines] == [("M", 5, 100), ("L", 8, 110), ("XL", 4, 120)], pu.lines
    assert msgs[-1][0] == "ok" and "تجاهل 1" in msgs[-1][1]; msgs.pop()
    pu.color.set("أبيض"); pu.full_set(); d2 = created[-1]       # second colour, same invoice
    settext(d2.rows[1][2], "3"); settext(d2.rows[1][3], "105")  # only M
    d2.confirm_set()
    pu.color.set("أسود"); pu.full_set(); d3 = created[-1]       # already-listed sizes are not offered twice
    assert d3.sizes == ["S", "XXL"], d3.sizes
    pu.cart.tree.sel = "0"; pu.edit_line()                      # edit a line in the list
    settext(made[-2], "6"); settext(made[-1], "101"); btns["حفظ"]()
    assert (pu.lines[0]["qty"], pu.lines[0]["cost"]) == (6, 101)
    pu.cart.tree.sel = "2"; pu.del_line()                       # drop XL from the list before saving
    assert [(l["color"], l["size"]) for l in pu.lines] == [("أسود", "M"), ("أسود", "L"), ("أبيض", "M")]
    pu.save()
    tid = [k for k in pu.pmap.values()][-1]
    def tq(c, z):
        return store.q1("SELECT qty FROM variants WHERE product_id=(SELECT id FROM products WHERE name='T-Shirt') "
                        "AND color=? AND size=?", (c, z))["qty"]
    assert [tq("أسود", z) for z in ("S", "M", "L", "XL", "XXL")] == [0, 6, 8, 0, 0]
    assert tq("أبيض", "M") == 3 and not pu.lines
    assert store.q1("SELECT COUNT(*) FROM purchases WHERE product_name='T-Shirt'")[0] == 3
    pages.entry, pages.button, pages.FullSetDialog = o_entry, o_button, Orig

    pages.entry = lambda *a, **k: (made.append(o_entry(*a, **k)), made[-1])[1]
    pages.button = lambda parent, text, cmd, *a, **k: (btns.__setitem__(text, cmd), o_button(parent, text, cmd, *a, **k))[1]
    # ================= v1.2: inventory shows ONE row per product+colour, sizes inside =================
    ip = app.pages["inventory"]; app.show("inventory")
    keys = list(ip._groups.values())
    assert len(keys) == len(set(keys)), "a colour appears twice"
    assert len(ip.table.tree._rows) == len(keys)
    tee_pid = store.q1("SELECT id FROM products WHERE name='T-Shirt'")[0]
    black = [i for i, k in ip._groups.items() if k == (tee_pid, "أسود")][0]
    ip.table.tree.sel = black; ip.show_sizes()
    assert [r[0] for r in ip.sizes.tree._rows.values()] or True
    assert len(ip.sizes.tree._rows) == 5 and "أسود" in ip.sizes_title.text
    # edit one size from the details; the colour total follows, selection is kept
    g_before = [g for g in store.list_color_groups() if g["pid"] == tee_pid and g["color"] == "أسود"][0]["qty"]
    m_vid = store.q1("SELECT id FROM variants WHERE product_id=? AND color='أسود' AND size='M'", (tee_pid,))[0]
    ip.sizes.tree.sel = str(m_vid); ip.adjust()
    settext(made[-4], "50"); btns["حفظ التعديل"]()
    g_after = [g for g in store.list_color_groups() if g["pid"] == tee_pid and g["color"] == "أسود"][0]["qty"]
    assert g_after - g_before == 50 - 6, (g_before, g_after)
    assert ip._sel == (tee_pid, "أسود") and len(ip.sizes.tree._rows) == 5
    # nothing selected in the details -> clear Arabic message (no crash)
    ip.sizes.tree.sel = None; n_msgs = len(msgs); ip.adjust()
    assert msgs[-1][0] == "info" and "المقاس" in msgs[-1][1]; msgs.pop()
    # filters work at product+colour level
    ip.search.insert(0, "أبيض"); ip.refresh()
    assert ip._groups and all(c == "أبيض" for _, c in ip._groups.values())
    settext(ip.search, ""); ip.refresh()
    # ---- v1.3: editing ONLY the quantity must not touch cost/price (old bug re-sent rounded display values)
    s_p = store.add_product({"name": "دقة", "retail_price": 12345.67}, [{"color": "أسود", "size": "M", "qty": 10, "cost": 100}])
    store.add_purchase([{"product_id": s_p, "color": "أسود", "size": "M", "qty": 5, "cost": 120}])
    fv = store.q1("SELECT id, avg_cost FROM variants WHERE product_id=?", (s_p,))
    ip.refresh()
    giid = [i for i, k in ip._groups.items() if k == (s_p, "أسود")][0]
    ip.table.tree.sel = giid; ip.show_sizes(); ip.sizes.tree.sel = str(fv["id"])
    n_hist = len(store.change_history()); ip.adjust()
    q_e, k_e, p_e, w_e = made[-4:]
    assert k_e.get() == "106.6667" and p_e.get() == "12345.67", (k_e.get(), p_e.get())   # no 6-digit truncation
    settext(q_e, "14"); btns["حفظ التعديل"]()
    row = store.q1("SELECT qty, avg_cost FROM variants WHERE id=?", (fv["id"],))
    assert row["qty"] == 14 and row["avg_cost"] == fv["avg_cost"]
    assert store.get_product(s_p)["retail_price"] == 12345.67
    assert [h["kind"] for h in store.change_history()[:len(store.change_history()) - n_hist]] == ["qty"]
    ip.sizes.tree.sel = str(fv["id"]); ip.adjust()                                    # an explicit cost change still works
    settext(made[-3], "90"); btns["حفظ التعديل"]()
    assert store.q1("SELECT avg_cost FROM variants WHERE id=?", (fv["id"],))["avg_cost"] == 90
    assert store.stock_value(s_p, "أسود") == 14 * 90

    # ---- v1.3: dashboard shows the CURRENT stock value (not purchases); confirmations can really cancel
    app.show("dashboard"); dash = app.pages["dashboard"]
    assert dash.cards["stock_value"]._v.text == dash.money(store.stock_value()), dash.cards["stock_value"]._v.text
    asked = []
    pages.confirm = lambda *a, **k: (asked.append(k.get("details")), False)[1]        # the user presses "إلغاء"
    app.show("inventory"); ip.sizes.tree.sel = str(fv["id"]); ip.adjust()
    settext(made[-4], "30"); btns["حفظ التعديل"]()
    assert store.q1("SELECT qty FROM variants WHERE id=?", (fv["id"],))["qty"] == 14, "cancelled edit was applied"
    assert asked and "الكمية: 14 ← 30" in asked[-1], asked
    pages.confirm = lambda *a, **k: True                                              # the user presses "نعم"
    ip.sizes.tree.sel = str(fv["id"]); ip.adjust(); settext(made[-4], "30"); btns["حفظ التعديل"]()
    assert store.q1("SELECT qty FROM variants WHERE id=?", (fv["id"],))["qty"] == 30
    app.show("dashboard")
    assert dash.cards["stock_value"]._v.text == dash.money(store.stock_value())       # follows the edit immediately

    pages.entry, pages.button = o_entry, o_button

    # ================= v1.4: customers, payments, receipts, dashboard periods =================
    import tempfile as _tf
    from valor import printing
    from valor.ui import customers_ui, receipts_ui
    cp = app.pages["customers"]; app.show("customers")

    def new_customer(name, phone, kind="محلي", **extra):
        dlg = customers_ui.CustomerDialog(cp)
        settext(dlg.name, name); settext(dlg.phone, phone); dlg.kind.set(kind); dlg.on_kind()
        for k, v in extra.items():
            w = getattr(dlg, k)
            w.set(v) if k == "gov" else settext(w, v)
        dlg.save()
        return dlg
    msgs.clear()
    new_customer("أحمد", "٠١٠٠١٢٣٤٥٦٧")
    ahmed = store.find_customer_by_phone("01001234567")["id"]
    new_customer("منى", "01112223334", "شحن", city="سيدي جابر")                     # shipping data is required
    assert msgs and "المحافظة" in msgs[-1][1] and store.find_customer_by_phone("01112223334") is None; msgs.clear()
    new_customer("منى", "01112223334", "شحن", gov="الإسكندرية", city="سيدي جابر", area="شارع البحر", address="عمارة 5")
    mona = store.find_customer_by_phone("01112223334")["id"]; assert not msgs, msgs
    dup = customers_ui.CustomerDialog(cp); settext(dup.phone, "+20 100 123 4567"); dup.check_phone()
    assert dup.found["id"] == ahmed and "أحمد" in dup.hint.text                      # offered instead of duplicated
    settext(dup.name, "نسخة"); dup.save()
    assert msgs and "مسجل بالفعل" in msgs[-1][1] and store.q1("SELECT COUNT(*) FROM customers")[0] == 2; msgs.clear()
    chosen = []; dup.on_done = chosen.append; dup.use_existing(); assert chosen == [ahmed]
    settext(cp.search, "منى"); cp.refresh_list(); assert len(cp.table.tree._rows) == 1
    settext(cp.search, "٠١٠٠١٢٣"); cp.refresh_list(); assert len(cp.table.tree._rows) == 1
    settext(cp.search, ""); cp.kind.set("عملاء الشحن"); cp.refresh_list(); assert len(cp.table.tree._rows) == 1
    cp.kind.set("العملاء المحليون"); cp.refresh_list(); assert len(cp.table.tree._rows) == 1
    cp.kind.set("كل العملاء"); cp.refresh_list(); assert len(cp.table.tree._rows) == 2

    # sale to a registered customer, part paid: the invoice carries the balance; a quick sale needs no customer
    sp = app.pages["sale"]; app.show("sale")
    def add_line(qty="2"):
        sp.product.set(next(iter(sp.pmap))); sp.on_product(); settext(sp.qty, qty); sp.add_to_cart()
    sp.select_customer(ahmed); assert sp.customer_id == ahmed
    add_line(); net = sum(c["qty"] * c["price"] for c in sp.cart)
    assert float(sp.paid.get()) == net                                              # default = paid in full
    settext(sp.paid, "100"); sp.paid_edited()
    assert "المتبقي" in sp.remaining.text
    before = store.q1("SELECT COUNT(*) FROM sales")[0]; sp.checkout()
    inv = store.q1("SELECT * FROM v_invoices ORDER BY sale_id DESC LIMIT 1")
    assert inv["customer_id"] == ahmed and inv["paid"] == 100 and abs(inv["due"] - (net - 100)) < 0.01 and not msgs, msgs
    assert sp.customer_id is None and not sp._paid_touched and store.q1("SELECT COUNT(*) FROM sales")[0] == before + 1
    add_line("1"); settext(sp.paid, "1"); sp.paid_edited(); n0 = store.q1("SELECT COUNT(*) FROM sales")[0]
    sp.checkout()                                                                    # balance without a customer: refused
    assert msgs and "عميل" in msgs[-1][1] and store.q1("SELECT COUNT(*) FROM sales")[0] == n0; msgs.clear()
    sp.pay_full(); sp.checkout(); assert store.q1("SELECT COUNT(*) FROM sales")[0] == n0 + 1 and not msgs   # quick sale OK

    # customer page lists every invoice; later payment lowers the balance; reprint
    cp.open_detail(ahmed); assert len(cp.inv.tree._rows) == store.customer_summary(ahmed)["n_invoices"] == 1
    assert cp.cards["due"]._v.text == cp.money(store.customer_summary(ahmed)["total_due"])
    sid = inv["sale_id"]; due0 = store.q1("SELECT due FROM v_invoices WHERE sale_id=?", (sid,))[0]
    pdlg = customers_ui.PaymentDialog(cp, sid); settext(pdlg.amount, "50"); pdlg.save()
    assert abs(store.q1("SELECT due FROM v_invoices WHERE sale_id=?", (sid,))[0] - (due0 - 50)) < 0.01
    cp.sell(); assert app.pages["sale"].customer_id == ahmed                         # "sell to this customer" button
    app.pages["sale"].select_customer(None); cp.back(); app.show("history")

    # receipts: preview renders, printing is optional (and says so off-Windows), PDF saves
    shown = []; receipts_ui.notify = lambda parent, m, kind="info": shown.append((kind, m))
    pv = receipts_ui.ReceiptPreview(app, app, sid)
    assert pv.image is not None and pv.width_mm in (58, 80)
    pv.on_width("58 مم"); assert pv.width_mm == 58
    pv.do_print(); assert shown and shown[-1][0] == "error" and "Windows" in shown[-1][1]
    out = Path(_tf.mkdtemp()) / "r.pdf"; receipts_ui.filedialog.asksaveasfilename = lambda **k: str(out)
    pv.do_pdf(); assert out.read_bytes().startswith(b"%PDF") and shown[-1][0] == "ok"
    receipts_ui.ReceiptPreview(app, app, None)                                       # sample receipt from Settings
    st = app.pages["settings"]; app.show("settings")
    st.r_width.set("58 مم"); settext(st.r_phone, "0100"); st.save_receipt(silent=True)
    assert store.get_setting("receipt_width") == "58" and store.get_setting("store_phone") == "0100"
    st.r_width.set("80 مم"); st.preview_sample(); assert store.get_setting("receipt_width") == "80"

    # dashboard: custom period, bad dates, same numbers as the database
    app.show("dashboard"); dash = app.pages["dashboard"]
    dash.seg.set("مخصص"); settext(dash.d1, "2000-01-01"); settext(dash.d2, "2000-01-02"); dash.refresh()
    assert dash.cards["net_sales"]._v.text == dash.money(0) and dash.cards["purchases"]._v.text == dash.money(0)
    assert dash.cards["stock_value"]._v.text == dash.money(store.stock_value())      # live numbers ignore the period
    assert dash.cards["due"]._v.text == dash.money(store.total_due())
    settext(dash.d1, "غلط"); dash.refresh(); assert msgs and msgs[-1][0] == "error"; msgs.clear()
    dash.seg.set("الكل"); dash.refresh()
    assert dash.cards["net_sales"]._v.text == dash.money(store.summary("0000-01-01", "9999-12-31")["net_sales"])

    # ================= v1.4.1 =================
    hp = app.pages["history"]; app.show("history")
    assert hp.table.tree.cget("selectmode") == "extended" or hp.table.tree.kw.get("selectmode") == "extended"
    old_ids = [r["id"] for r in store.sales_history()][-2:]
    hp.table.tree.selection = lambda: tuple(str(i) for i in old_ids)               # two invoices selected
    n_before = store.q1("SELECT COUNT(*) FROM customers")[0]
    base_sales = [tuple(r) for r in store.q("SELECT id,sale_date,discount,paid_amount FROM sales ORDER BY id")]
    base_items = [tuple(r) for r in store.q("SELECT * FROM sale_items ORDER BY id")]
    customers_ui.confirm = lambda *a, **k: True
    lk = customers_ui.InvoiceCustomerDialog(hp, old_ids)
    lk.mode.set("عميل جديد"); lk.on_mode(); settext(lk.name, "عميل قديم"); settext(lk.phone, "01155550000")
    lk.kind.set("شحن"); lk.on_kind(); lk.gov.set("الغربية"); settext(lk.city, "طنطا"); settext(lk.address, "شارع البحر 7")
    lk.save()
    cid = store.find_customer_by_phone("01155550000")["id"]
    assert store.q1("SELECT COUNT(*) FROM customers")[0] == n_before + 1 and not msgs, msgs
    assert sorted(i["id"] for i in store.customer_invoices(cid)) == sorted(old_ids)
    assert [tuple(r) for r in store.q("SELECT id,sale_date,discount,paid_amount FROM sales ORDER BY id")] == base_sales
    assert [tuple(r) for r in store.q("SELECT * FROM sale_items ORDER BY id")] == base_items
    lk2 = customers_ui.InvoiceCustomerDialog(hp, old_ids[:1])                       # phone typed on the old invoice -> existing customer preselected
    assert lk2.mode.get() == "عميل مسجل" and lk2.cust_combo.get().startswith("عميل قديم")
    dash = app.pages["dashboard"]; app.show("dashboard")
    live = store.live_stats()
    assert dash.cards["qty"]._v.text == f"{live['stock_qty']:,}"                    # pieces shown = pieces in stock
    assert store.q1("SELECT SUM(v.qty) FROM variants v JOIN products p ON p.id=v.product_id WHERE v.active=1 AND p.active=1")[0] == live["stock_qty"]
    dash.on_refresh()                                                               # the "تحديث" button: nothing to fix
    vrow = store.q1("SELECT id, qty FROM variants WHERE qty>0 AND active=1 LIMIT 1")      # a legacy-style inconsistency
    store.conn.execute("UPDATE variants SET qty=qty+7 WHERE id=?", (vrow["id"],))
    dash.refresh(); assert "لا يطابق" in dash.recon_lbl.text
    dash.on_refresh()
    assert store.q1("SELECT qty FROM variants WHERE id=?", (vrow["id"],))["qty"] == vrow["qty"] and not store.stock_mismatches()
    assert "مطابق" in dash.recon_lbl.text
    png = Path(_tf.mkdtemp()) / "r.png"; receipts_ui.filedialog.asksaveasfilename = lambda **k: str(png)
    sale_id = old_ids[0]; receipts_ui.save_png_sale(app, app, sale_id, 80)
    from PIL import Image
    shown_img, _ = receipts_ui.build_image(store, store.receipt_data(sale_id), 80)
    assert Image.open(png).convert("L").tobytes() == shown_img.convert("L").tobytes()      # PNG == the printed bitmap
    pdf = Path(_tf.mkdtemp()) / "r.pdf"; receipts_ui.filedialog.asksaveasfilename = lambda **k: str(pdf)
    receipts_ui.save_pdf_sale(app, app, sale_id, 80); assert pdf.read_bytes().startswith(b"%PDF")

    # ================= WhatsApp hand-off =================
    import types as _types
    from urllib.parse import unquote
    from valor import whatsapp
    opened, asked = [], []
    receipts_ui.webbrowser = _types.SimpleNamespace(open=lambda u: opened.append(u) or True)
    receipts_ui.confirm = lambda *a, **k: (asked.append(k.get("details")), True)[1]
    whatsapp.copy_image_to_clipboard = lambda img: True
    shown.clear()
    watched = ("sales", "sale_items", "payments", "variants", "purchases", "returns", "customers", "change_log")
    snap = {t_: [tuple(r) for r in store.q(f"SELECT * FROM {t_} ORDER BY 1")] for t_ in watched}
    receipts_ui.send_whatsapp(app, app, sale_id)                                    # invoice linked to 01155550000
    url = opened[-1]
    assert url.startswith("https://web.whatsapp.com/send?phone=201155550000&text=") and "عميل قديم" in unquote(url)
    assert f"S-{sale_id:05d}" in unquote(url) and any("Ctrl+V" in x for x in asked[-1])
    assert (app.paths.receipts / f"S-{sale_id:05d}.png").exists()
    assert snap == {t_: [tuple(r) for r in store.q(f"SELECT * FROM {t_} ORDER BY 1")] for t_ in watched}   # nothing changed
    whatsapp.copy_image_to_clipboard = lambda img: False                              # clipboard unavailable -> manual attach hint
    receipts_ui.send_whatsapp(app, app, sale_id)
    assert any("أرفق الصورة يدوياً" in x for x in asked[-1])
    anon = store.q1("SELECT id FROM sales WHERE customer_id IS NULL AND customer_phone='' ORDER BY id LIMIT 1")["id"]
    n_open = len(opened); receipts_ui.send_whatsapp(app, app, anon)                   # no customer -> clear message, no browser
    assert len(opened) == n_open and shown[-1][0] == "error" and "عميل" in shown[-1][1]
    vv = store.q1("SELECT id FROM variants WHERE qty>0 AND active=1 LIMIT 1")["id"]
    badsale = store.create_sale([{"variant_id": vv, "qty": 1, "price": 10}], customer_name="س", customer_phone="12")
    receipts_ui.send_whatsapp(app, app, badsale)                                      # invalid phone -> clear message
    assert len(opened) == n_open and shown[-1][0] == "error" and "رقم" in shown[-1][1]
    receipts_ui.confirm = lambda *a, **k: False; receipts_ui.send_whatsapp(app, app, sale_id)
    assert len(opened) == n_open                                                      # user cancels -> nothing opens

    # ================= v1.5.1: sold-out sizes + the WhatsApp button is really on screen =================
    pid_d = store.add_product({"name": "نافد", "retail_price": 50}, [{"color": "رمادي", "size": "L", "qty": 0, "cost": 0}])
    store.add_purchase([{"product_id": pid_d, "color": "رمادي", "size": "L", "qty": 5, "cost": 20}])
    store.create_sale([{"variant_id": store.q1("SELECT id FROM variants WHERE product_id=?", (pid_d,))[0], "qty": 5, "price": 50}])
    ip = app.pages["inventory"]; app.show("inventory")
    assert "المقاسات النافدة (" in ip.dep_btn.text and int("".join(ch for ch in ip.dep_btn.text if ch.isdigit())) >= 1
    gk = [i for i, k in ip._groups.items() if k == (pid_d, "رمادي")][0]
    ip.table.tree.sel = gk; ip.show_sizes()
    assert any("كان متوفرًا 5" in " ".join(v_) for v_ in ip.sizes.tree._rows.values())          # shown in the size details
    dlg = pages.DepletedDialog(ip)                                                              # the clickable count opens the list
    store.add_purchase([{"product_id": pid_d, "color": "رمادي", "size": "L", "qty": 2, "cost": 20}])
    ip.refresh(); ip.show_sizes()
    assert not any("نفد" in " ".join(v_) for v_ in ip.sizes.tree._rows.values())                # restock -> status updated
    seen_p, seen_r = [], []
    o_pb, o_rb = pages.button, receipts_ui.button
    pages.button = lambda parent, text, cmd, *a, **k: (seen_p.append(text), o_pb(parent, text, cmd, *a, **k))[1]
    receipts_ui.button = lambda parent, text, cmd, *a, **k: (seen_r.append(text), o_rb(parent, text, cmd, *a, **k))[1]
    app.pages["sale"].sale_done(sale_id)                                                        # after-sale dialog
    receipts_ui.ReceiptPreview(app, app, sale_id)                                               # history / customer-page preview
    pages.button, receipts_ui.button = o_pb, o_rb
    assert "إرسال الفاتورة واتساب" in seen_p and "إرسال الفاتورة واتساب" in seen_r, (seen_p, seen_r)
    from valor import APP_VERSION
    assert APP_VERSION == "1.5.1"

    app.show("reports"); app.pages["reports"].refresh()
    app.print_receipt = lambda sid: None
    assert not [m for m in msgs if m[0] == "error"], msgs
    print("UI LOGIC SMOKE TEST PASSED (stub widgets - no visual check)")


if __name__ == "__main__":
    run()
