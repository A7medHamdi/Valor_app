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
              "CTkCheckBox", "CTkScrollableFrame", "CTkToplevel", "CTkFont", "CTk"]:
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
    assert app.pages["dashboard"].cards["stock"]._v.text.startswith("7")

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
    sp.discount.delete(0, "end"); sp.discount.insert(0, "50")
    sp.checkout()
    assert store.q1("SELECT qty FROM variants WHERE color='أسود'")[0] == 2, msgs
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
    app.show("reports"); app.pages["reports"].refresh()
    app.print_receipt = lambda sid: None
    assert not [m for m in msgs if m[0] == "error"], msgs
    print("UI LOGIC SMOKE TEST PASSED (stub widgets - no visual check)")


if __name__ == "__main__":
    run()
