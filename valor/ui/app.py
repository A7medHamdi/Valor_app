import logging
import queue
import threading
import webbrowser

import customtkinter as ctk

from .. import APP_VERSION
from ..config import resource_path
from ..excel_report import sync_report
from ..receipt import write_receipt
from .pages import (DashboardPage, ExcelPage, InventoryPage, ProductsPage, PurchasePage, ReportsPage,
                    SalePage, SalesHistoryPage, SettingsPage, notify)
from .widgets import BLACK, LIGHT, F, label, load_fonts, style_ttk

log = logging.getLogger("valor")

NAV = [("dashboard", "لوحة التحكم", DashboardPage), ("inventory", "المخزون", InventoryPage),
       ("products", "المنتجات", ProductsPage), ("purchase", "شراء جديد", PurchasePage),
       ("sale", "بيع جديد", SalePage), ("history", "سجل المبيعات", SalesHistoryPage),
       ("reports", "التقارير المالية", ReportsPage), ("excel", "تقارير Excel", ExcelPage),
       ("settings", "الإعدادات", SettingsPage)]


class ValorApp(ctk.CTk):
    def __init__(self, paths, store):
        super().__init__()
        ctk.set_appearance_mode("light")
        self.paths, self.store = paths, store
        self.title("VALOR — إدارة المخزون والمبيعات")
        self.geometry("1380x840")
        self.minsize(1120, 700)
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
        label(side, "V A L O R", 28, True, "#FFFFFF", anchor="center").pack(fill="x", pady=(34, 0))
        self.store_lbl = label(side, "", 12, False, "#9A9A9A", anchor="center")
        self.store_lbl.pack(fill="x", pady=(0, 26))
        self.content = ctk.CTkFrame(self, fg_color=LIGHT, corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)
        self.pages, self.btns, self.current = {}, {}, None
        for key, title, cls in NAV:
            b = ctk.CTkButton(side, text=title, anchor="e", height=46, corner_radius=8, font=F(15, True),
                              fg_color="transparent", hover_color="#262626", text_color="#E8E8E8",
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=14, pady=2)
            self.btns[key] = b
            self.pages[key] = cls(self)
        label(side, f"الإصدار {APP_VERSION}", 11, False, "#6F6F6F", anchor="center").pack(side="bottom", pady=14)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.update_store_label()
        self.show("dashboard")
        self.after(600, self._poll_excel)
        self.after(1500, lambda: self.sync_excel_async())

    # ----------------------------------------------------------------- navigation
    def show(self, key):
        if self.current:
            self.pages[self.current].pack_forget()
            self.btns[self.current].configure(fg_color="transparent", text_color="#E8E8E8")
        self.current = key
        self.btns[key].configure(fg_color="#FFFFFF", text_color=BLACK)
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
        p = write_receipt(self.store.receipt_data(sale_id), self.paths.receipts)
        webbrowser.open(p.as_uri())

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
