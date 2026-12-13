import logging
import queue
import threading

import customtkinter as ctk

from .. import APP_VERSION
from ..config import resource_path
from ..excel_report import sync_report
from .customers_ui import CustomersPage
from .finance_ui import ExpensesPage, InvoicesPage, LiquidityPage
from .pages import (DashboardPage, ExcelPage, InventoryPage, ProductsPage, PurchasePage, ReportsPage,
                    SalePage, SalesHistoryPage, SettingsPage, notify)
from .receipts_ui import ReceiptPreview
from .widgets import BLACK, LIGHT, MIST, NAVY, SILVER, F, brand_header, divider, label, load_fonts, style_ttk

log = logging.getLogger("valor")

NAV = [("dashboard", "لوحة التحكم", DashboardPage), ("inventory", "المخزون", InventoryPage),
       ("products", "المنتجات", ProductsPage), ("purchase", "شراء جديد", PurchasePage),
       ("sale", "بيع جديد", SalePage), ("history", "سجل المبيعات", SalesHistoryPage),
       ("customers", "العملاء", CustomersPage),
       ("reports", "التقارير المالية", ReportsPage), ("excel", "تقارير Excel", ExcelPage),
       ("settings", "الإعدادات", SettingsPage),
       ("invoices", "فواتير الشراء", InvoicesPage), ("cash", "السيولة", LiquidityPage),
       ("expenses", "المصروفات الإضافية", ExpensesPage)]


NAV_GROUPS = [(None, ["dashboard"]), ("المخزون", ["inventory", "products", "purchase"]),
              ("المبيعات", ["sale", "history", "customers"]), ("التقارير", ["reports", "excel"]), ("المالية", ["cash", "expenses", "invoices"]), (None, ["settings"])]


class ValorApp(ctk.CTk):
    def __init__(self, paths, store):
        super().__init__()
        ctk.set_appearance_mode("light")
        self.paths, self.store = paths, store
        self.title(f"VALOR {APP_VERSION} — إدارة المخزون والمبيعات")
        try:                                   # fit small laptop screens (e.g. 1366x768) and centre the window
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w, h = min(1400, sw - 40), min(860, sh - 90)
            self.geometry(f"{w}x{h}+{max((sw - w) // 2, 0)}+{max((sh - h) // 2 - 20, 0)}")
        except TypeError:
            self.geometry("1400x860")
        self.minsize(1060, 600)
        self.configure(fg_color=LIGHT)
        ico = resource_path("assets/valor.ico")
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
            except Exception:
                pass
        load_fonts(resource_path("fonts"))  # needs a Tk root; must run before any widget is built
        style_ttk()
        self.excel_status = ("لم يتم التحديث بعد", True)
        self._xl_q = queue.Queue()
        self._xl_busy = False
        self._xl_again = False
        self.report_callback_exception = self._on_error

        # sidebar on the RIGHT (RTL)
        side = ctk.CTkFrame(self, fg_color=BLACK, width=250, corner_radius=0)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        self.brand = brand_header(250, 92)
        ctk.CTkLabel(side, image=self.brand, text="", fg_color=NAVY).pack(fill="x")
        label(side, "V A L O R", 15, True, MIST, anchor="center").pack(fill="x", pady=(2, 0))
        self.store_lbl = label(side, "", 12, False, SILVER, anchor="center")
        self.store_lbl.pack(fill="x", pady=(0, 8))
        divider(side, "#2B3C56").pack(fill="x", padx=18, pady=(0, 6))
        self.content = ctk.CTkFrame(self, fg_color=LIGHT, corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)
        self.pages, self.btns, self.current = {}, {}, None
        pages_by_key = {key: (title, cls) for key, title, cls in NAV}
        for group, keys in NAV_GROUPS:
            if group:                           # caption only for groups with several screens
                label(side, group, 11, True, "#7F8DA1").pack(fill="x", padx=22, pady=(6, 0))
            for key in keys:
                title, cls = pages_by_key[key]
                b = ctk.CTkButton(side, text=title, anchor="e", height=36, corner_radius=10, font=F(14, True),
                                  fg_color="transparent", hover_color="#1D2B42", text_color="#C9D1DC",
                                  command=lambda k=key: self.show(k))
                b.pack(fill="x", padx=14, pady=1)
                self.btns[key] = b
                self.pages[key] = cls(self)
        label(side, f"الإصدار {APP_VERSION}", 11, False, "#71809A", anchor="center").pack(side="bottom", pady=12)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.update_store_label()
        self.show("dashboard")
        self.after(600, self._poll_excel)
        self.after(1500, lambda: self.sync_excel_async())

    # ----------------------------------------------------------------- navigation
    def show(self, key):
        if self.current:
            self.pages[self.current].pack_forget()
            self.btns[self.current].configure(fg_color="transparent", text_color="#C9D1DC")
        self.current = key
        self.btns[key].configure(fg_color=MIST, text_color=NAVY)
        page = self.pages[key]
        page.pack(fill="both", expand=True)
        page.refresh()

    def refresh_all(self):
        self.update_store_label()
        if self.current:
            self.pages[self.current].refresh()

    def update_store_label(self):
        self.store_lbl.configure(text=self.store.get_setting("store_name", "VALOR"))

    # ----------------------------------------------------------------- excel
    def sync_excel_async(self, manual=False):
        if self._xl_busy:
            self._xl_again = True
            return
        self._xl_busy = True

        def work():
            try:
                res = sync_report(self.paths.db, self.paths.excel)
            except Exception as e:  # never let Excel problems escape
                log.exception("excel sync failed")
                res = (False, f"تعذّر تحديث Excel: {e}. بيانات المبيعات محفوظة بأمان.")
            self._xl_q.put((res, manual))
        threading.Thread(target=work, daemon=True).start()

    def _poll_excel(self):
        try:
            while True:
                (ok, msg), manual = self._xl_q.get_nowait()
                self.excel_status = (msg, ok)
                self._xl_busy = False
                if self.current == "excel":
                    self.pages["excel"].refresh()
                if manual or not ok and self.current in ("sale", "purchase"):
                    notify(self, msg, "ok" if ok else "error")
                if self._xl_again:
                    self._xl_again = False
                    self.sync_excel_async()
        except queue.Empty:
            pass
        self.after(600, self._poll_excel)

    def print_receipt(self, sale_id):
        """Opens the receipt preview (from there: print / save PDF)."""
        ReceiptPreview(self, self, sale_id)

    # ----------------------------------------------------------------- lifecycle
    def _on_error(self, exc, val, tb):
        log.error("UI error", exc_info=(exc, val, tb))
        try:
            notify(self, f"حدث خطأ غير متوقع: {val}\nبياناتك محفوظة. تفاصيل الخطأ في مجلد logs.", "error")
        except Exception:
            pass

    def on_close(self):
        try:
            self.store.auto_backup(self.paths.backups)
        except Exception:
            log.exception("auto backup failed")
        self.store.close()
        self.destroy()
