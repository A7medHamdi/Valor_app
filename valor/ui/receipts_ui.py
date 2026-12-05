"""Receipt preview / print / PDF dialogs (printing is NEVER automatic: the sale is already saved)."""
import logging
import webbrowser
from tkinter import filedialog

import customtkinter as ctk

from .. import printing, whatsapp
from ..arabic import whatsapp_number
from ..db import now_str
from ..receipt_render import render_receipt, save_pdf, to_bw
from .widgets import BLACK, GRAY, LIGHT, Dialog, F, button, confirm, label, notify

log = logging.getLogger("valor")


def sample_data(store):
    """A made-up receipt (nothing is saved) to preview the layout from Settings."""
    lines = [dict(product_name="هودي VALOR", color="أسود", size="L", qty=2, returned_qty=0, unit_price=650.0),
             dict(product_name="تيشيرت Basic", color="أبيض", size="M", qty=1, returned_qty=0, unit_price=250.0)]
    return {"sale": {"sale_date": now_str(), "discount": 50.0, "payment_method": "نقدي"}, "lines": lines,
            "invoice": {"returned_value": 0.0, "payable": 1500.0, "paid": 1000.0, "due": 500.0},
            "customer": {"name": "اسم العميل", "phone": "01001234567", "phone2": "", "kind": "shipping",
                         "governorate": "القاهرة", "city": "مدينة نصر", "area": "الحي السابع",
                         "address": "شارع مثال - عمارة 1", "delivery_note": "بجوار المسجد"},
            "payments": [], "store": store.get_setting("store_name", "VALOR"),
            "store_phone": store.get_setting("store_phone", ""), "store_address": store.get_setting("store_address", ""),
            "footer": store.get_setting("receipt_footer", ""), "symbol": store.symbol, "sale_no": "S-00000"}


def build_image(store, data, width_mm=None):
    data = dict(data)
    data["logo"] = store.get_setting("receipt_logo", "1") == "1"
    width = int(width_mm or store.get_setting("receipt_width", "80") or 80)
    return to_bw(render_receipt(data, width)), width


def _hwnd(widget):
    try:
        return int(widget.winfo_toplevel().wm_frame(), 16)
    except Exception:
        return None


def _data_for(store, sale_id):
    return store.receipt_data(sale_id) if sale_id is not None else sample_data(store)


def print_sale(widget, app, sale_id=None, width_mm=None):
    """Opens the Windows print dialog (choose the printer there). Returns True if sent to the printer."""
    data = _data_for(app.store, sale_id)
    img, width = build_image(app.store, data, width_mm)
    try:
        printing.print_image(img, width, f"VALOR {data['sale_no']}", _hwnd(widget))
        return True
    except printing.PrintCancelled:
        return False
    except printing.PrintError as e:
        notify(widget, f"{e}\nيمكنك حفظ الإيصال PDF وطباعته من أي برنامج.", "error")
    except Exception as e:                                   # never let a printer problem touch the sale
        log.exception("print failed")
        notify(widget, f"تعذّرت الطباعة: {e}\nالبيع محفوظ. يمكنك حفظ الإيصال PDF وطباعته.", "error")
    return False


def save_pdf_sale(widget, app, sale_id=None, width_mm=None):
    data = _data_for(app.store, sale_id)
    img, width = build_image(app.store, data, width_mm)
    path = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")],
                                        initialdir=str(app.paths.receipts), initialfile=f"{data['sale_no']}.pdf")
    if not path:
        return None
    try:
        save_pdf(img, path, width)
    except Exception as e:
        log.exception("pdf failed")
        notify(widget, f"تعذّر حفظ ملف PDF: {e}", "error")
        return None
    notify(widget, f"تم حفظ الإيصال PDF:\n{path}", "ok")
    return path


def save_png_sale(widget, app, sale_id=None, width_mm=None):
    """PNG of the very same bitmap that is printed / put in the PDF (same layout, content and width)."""
    data = _data_for(app.store, sale_id)
    img, width = build_image(app.store, data, width_mm)
    path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")],
                                        initialdir=str(app.paths.receipts), initialfile=f"{data['sale_no']}.png")
    if not path:
        return None
    try:
        dpi = img.width / (width / 25.4)
        img.save(path, "PNG", dpi=(dpi, dpi))
    except Exception as e:
        log.exception("png failed")
        notify(widget, f"تعذّر حفظ ملف PNG: {e}", "error")
        return None
    notify(widget, f"تم حفظ الإيصال PNG:\n{path}", "ok")
    return path


def send_whatsapp(widget, app, sale_id):
    """Open the customer's chat in WhatsApp Web with a short message ready (NOT sent) and the invoice PNG saved
    + copied to the clipboard. Reads only; nothing in the database changes."""
    store = app.store
    data = store.receipt_data(sale_id)
    cust = data["customer"]
    if not cust or not (cust.get("phone") or "").strip():
        return notify(widget, "هذه الفاتورة غير مرتبطة بعميل له رقم هاتف.\nاربطها بعميل من «سجل المبيعات ← بيانات العميل» ثم أعد المحاولة.", "error")
    try:
        number = whatsapp_number(cust["phone"])
    except ValueError as e:
        return notify(widget, f"{e}\nعدّل رقم العميل من قسم «العملاء» أو من «بيانات العميل» في الفاتورة.", "error")
    try:
        img, width = build_image(store, data)
        png = app.paths.receipts / f"{data['sale_no']}.png"
        img.save(str(png), "PNG", dpi=(img.width / (width / 25.4),) * 2)
    except Exception as e:
        log.exception("whatsapp png failed")
        return notify(widget, f"تعذّر تجهيز صورة الفاتورة: {e}", "error")
    copied = whatsapp.copy_image_to_clipboard(img)
    text = whatsapp.build_message(data["store"], cust.get("name"), data["sale_no"])
    steps = ["سيُفتح WhatsApp Web على محادثة العميل والرسالة جاهزة، ولن تُرسل إلا بضغطك أنت",
             "WhatsApp Web يفتح الحساب المربوط بالمتصفح: اربط فيه حساب Business"]
    steps.append("الصورة منسوخة: اضغط داخل المحادثة Ctrl+V، راجع، ثم أرسل" if copied else
                 f"أرفق الصورة يدوياً (زر المشبك أو اسحبها للمحادثة): {png}")
    if copied:
        steps.append(f"وإن لم تُلصق، الملف محفوظ هنا: {png}")
    if confirm(widget, f"إرسال فاتورة {data['sale_no']} إلى {cust.get('name') or number}؟", "فتح واتساب", details=steps):
        webbrowser.open(whatsapp.chat_url(number, text))


class ReceiptPreview(Dialog):
    """Preview exactly what will be printed. sale_id=None shows a sample receipt."""

    def __init__(self, parent, app, sale_id=None):
        width0 = int(app.store.get_setting("receipt_width", "80") or 80)
        super().__init__(parent, "معاينة الإيصال" + (" (نموذج)" if sale_id is None else ""), 840, 780)
        self.app, self.sale_id, self.width_mm = app, sale_id, width0
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(14, 6))
        button(bar, "طباعة", self.do_print, width=130).pack(side="right", padx=4)
        button(bar, "حفظ PDF", self.do_pdf, "light", 120).pack(side="right", padx=4)
        button(bar, "حفظ PNG", self.do_png, "light", 120).pack(side="right", padx=4)
        button(bar, "إغلاق", self.destroy, "ghost", 100).pack(side="right", padx=4)
        self.seg = ctk.CTkSegmentedButton(bar, values=["58 مم", "80 مم"], command=self.on_width, font=F(13, True),
                                          selected_color=BLACK, unselected_color="#FFFFFF", text_color="#161616")
        self.seg.set(f"{width0} مم")
        self.seg.pack(side="left")
        label(self, "هكذا ستظهر الطباعة (أبيض وأسود)", 12, False, GRAY).pack(fill="x", padx=20)
        if sale_id is not None:
            button(self, "إرسال الفاتورة واتساب", self.do_whatsapp, width=230).pack(pady=(6, 0))
        self.scroll = ctk.CTkScrollableFrame(self, fg_color=LIGHT)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=10)
        self.pic = ctk.CTkLabel(self.scroll, text="")
        self.pic.pack(pady=6)
        self.render()

    def render(self):
        data = _data_for(self.app.store, self.sale_id)
        img, _ = build_image(self.app.store, data, self.width_mm)
        self.image = ctk.CTkImage(light_image=img.convert("RGB"), size=img.size)
        self.pic.configure(image=self.image)

    def on_width(self, value):
        self.width_mm = 58 if value.startswith("58") else 80
        self.render()

    def do_print(self):
        print_sale(self, self.app, self.sale_id, self.width_mm)

    def do_pdf(self):
        save_pdf_sale(self, self.app, self.sale_id, self.width_mm)

    def do_whatsapp(self):
        send_whatsapp(self, self.app, self.sale_id)

    def do_png(self):
        save_png_sale(self, self.app, self.sale_id, self.width_mm)
