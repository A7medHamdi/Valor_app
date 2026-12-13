"""Excel report: ALWAYS regenerated from SQLite (the source of truth).

Because the workbook is rebuilt from the full database each time, it can never
lose a past sale, and a failed/locked Excel file can never affect stock: the
sale is already safely committed in SQLite and the file is simply refreshed on
the next sync.
"""
import os
import threading
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .arabic import fmt_sale_id
from .db import Store

FONT = "Segoe UI"
HEAD_FILL = PatternFill("solid", fgColor="111111")
BAND_FILL = PatternFill("solid", fgColor="F2F2F2")
THIN = Side(style="thin", color="D0D0D0")
LOCK = threading.Lock()


def _money(symbol):
    return f'#,##0.00 "{symbol}"'


def _sheet(wb, title, headers, rows, widths, formats=None, first=False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.sheet_view.rightToLeft = True
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(name=FONT, bold=True, color="FFFFFF", size=11)
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    for i, row in enumerate(rows, start=2):
        ws.append(list(row))
        for j, c in enumerate(ws[i], start=1):
            c.font = Font(name=FONT, size=10)
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = Border(bottom=THIN)
            if i % 2 == 1:
                c.fill = BAND_FILL
            if formats and formats.get(j):
                c.number_format = formats[j]
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(len(rows) + 1, 2)}"
    return ws


def build_workbook(store: Store, d1=None, d2=None) -> Workbook:
    sym = store.symbol
    m = _money(sym)
    lo, hi = d1 or "0000-01-01", d2 or "9999-12-31"
    wb = Workbook()

    lines = store.q("SELECT * FROM v_lines WHERE day BETWEEN ? AND ? ORDER BY sale_id, line_id", (lo, hi))
    rows = [(fmt_sale_id(r["sale_id"]), r["sale_date"][:10], r["sale_date"][11:16], r["product_name"], r["sku"],
             r["fabric"], r["color"], r["size"], r["eff_qty"], r["unit_cost"], r["unit_price"],
             r["revenue"], r["cogs"], r["gross"], r["eff_discount"], r["expense"], r["net"], r["returned_qty"])
            for r in lines]
    _sheet(wb, "سجل المبيعات",
           ["رقم البيع", "التاريخ", "الوقت", "المنتج", "الكود", "الخامة", "اللون", "المقاس", "الكمية",
            "تكلفة القطعة", "سعر البيع", "إجمالي الإيراد", "إجمالي التكلفة", "الربح الإجمالي", "الخصم",
            "مصروفات إضافية", "صافي الربح", "كمية مرتجعة"],
           rows, [11, 12, 8, 26, 11, 12, 12, 10, 9, 13, 13, 15, 15, 15, 11, 13, 15, 11],
           {10: m, 11: m, 12: m, 13: m, 14: m, 15: m, 16: m, 17: m}, first=True)

    inv = store.list_variants()
    _sheet(wb, "المخزون",
           ["المنتج", "الكود", "الفئة", "الخامة", "اللون", "المقاس", "الكمية", "متوسط التكلفة",
            "سعر البيع", "قيمة المخزون (بالتكلفة)", "الحالة"],
           [(r["name"], r["sku"], r["category"], r["fabric"], r["color"], r["size"], r["qty"], r["avg_cost"],
             r["retail_price"], r["value"],
             "نفد" if r["qty"] == 0 else ("منخفض" if r["qty"] <= r["low_stock"] else "متوفر")) for r in inv],
           [26, 11, 12, 12, 12, 10, 9, 14, 13, 20, 10], {8: m, 9: m, 10: m})

    pur = store.q("SELECT * FROM purchases WHERE purchase_date BETWEEN ? AND ? ORDER BY purchase_date, id", (lo, hi))
    _sheet(wb, "المشتريات",
           ["رقم العملية", "التاريخ", "المورد", "المنتج", "الكود", "الخامة", "اللون", "المقاس", "الكمية",
            "تكلفة القطعة", "إجمالي التكلفة"],
           [(r["batch_id"], r["purchase_date"], r["supplier"], r["product_name"], r["sku"], r["fabric"],
             r["color"], r["size"], r["qty"], r["unit_cost"], round(r["qty"] * r["unit_cost"], 2)) for r in pur],
           [11, 12, 16, 26, 11, 12, 12, 10, 9, 14, 16], {10: m, 11: m})

    expenses = store.list_expenses(lo, hi)
    if expenses:
        _sheet(wb, "المصروفات الإضافية", ["التاريخ", "التصنيف", "الوصف", "المبلغ"],
           [(r["exp_date"], r["category"], r["description"], r["amount"]) for r in expenses],
           [12, 22, 40, 16], {4: m})
    if store.get_setting("cash_start"):
        _sheet(wb, "حركة السيولة", ["التاريخ", "النوع", "الوصف", "المبلغ"],
           [(d[:10], k, t, a) for d, k, t, a in store.cash_movements() if lo <= d[:10] <= hi],
           [12, 22, 44, 16], {4: m})

    s = store.summary(lo, hi)
    ws = wb.create_sheet("ملخص الأرباح")
    ws.sheet_view.rightToLeft = True
    items = [("إجمالي الإيرادات (قبل الخصم)", s["revenue"]), ("الخصومات", s["discount"]),
             ("المبلغ المحصّل", s["collected"]), ("تكلفة البضاعة المباعة", s["cogs"]),
             ("الربح الإجمالي", s["gross"]), ("مصروفات إضافية", s["expense"]),
             ("صافي ربح المبيعات", s["net"]), ("المصروفات الإضافية", s["general_expenses"]),
             ("صافي الربح بعد المصروفات", s["net_final"]), ("أموال أضافها المالك", s["owner_funds"]),
             ("إجمالي المشتريات خلال الفترة", s["purchases"]),
             ("قيمة المخزون الحالية بالتكلفة", store.stock_value()),
             ("عدد القطع المباعة", s["items"]), ("عدد عمليات البيع", s["n_sales"]),
             ("متوسط ربح القطعة", s["avg_profit_per_item"])]
    ws.append(["البند", "القيمة"])
    for lbl, val in items:
        ws.append([lbl, val])
    for c in ws[1]:
        c.font = Font(name=FONT, bold=True, color="FFFFFF"); c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center")
    for i in range(2, len(items) + 2):
        ws.cell(i, 1).font = Font(name=FONT, bold=True)
        ws.cell(i, 2).font = Font(name=FONT)
        ws.cell(i, 2).number_format = "#,##0" if items[i - 2][0].startswith("عدد") else m
        ws.cell(i, 2).alignment = Alignment(horizontal="center")
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 22
    r0 = len(items) + 4

    def block(title, data, keyname):
        nonlocal r0
        ws.cell(r0, 1, title).font = Font(name=FONT, bold=True, size=12)
        r0 += 1
        hdr = [keyname, "القطع", "الإيراد", "التكلفة", "الخصم", "مصروفات", "صافي الربح"]
        for j, h in enumerate(hdr, 1):
            c = ws.cell(r0, j, h)
            c.font = Font(name=FONT, bold=True, color="FFFFFF"); c.fill = HEAD_FILL
            c.alignment = Alignment(horizontal="center")
        for r in data:
            r0 += 1
            vals = [r["k"], r["qty"], r["revenue"], r["cogs"], r["discount"], r["expense"], r["net"]]
            for j, v in enumerate(vals, 1):
                c = ws.cell(r0, j, v)
                c.font = Font(name=FONT, size=10)
                c.alignment = Alignment(horizontal="center")
                if j >= 3:
                    c.number_format = m
        r0 += 3

    block("الأرباح حسب المنتج", store.profit_by_product(lo, hi), "المنتج")
    block("الأرباح حسب الفئة", store.profit_by_category(lo, hi), "الفئة")
    block("الأرباح حسب الشهر", store.profit_by_month(lo, hi), "الشهر")
    block("الأرباح حسب اليوم", store.profit_by_date(lo, hi), "اليوم")
    for col in "CDEFG":
        ws.column_dimensions[col].width = 18
    return wb


def _save_atomic(wb, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(tmp)
    os.replace(tmp, path)  # raises PermissionError if the file is open in Excel


def sync_report(db_path, xlsx_path, d1=None, d2=None):
    """Thread-safe (own DB connection). Returns (ok, arabic_message)."""
    with LOCK:
        store = Store(db_path)
        try:
            wb = build_workbook(store, d1, d2)
            try:
                _save_atomic(wb, Path(xlsx_path))
            except PermissionError:
                if d1 is None and d2 is None:
                    store.set_setting("excel_pending", "1")
                return False, ("ملف Excel مفتوح حالياً. أغلقه ثم اضغط «تحديث ملف Excel الآن». "
                               "بيانات المبيعات محفوظة بأمان في البرنامج.")
            except OSError as e:
                if d1 is None and d2 is None:
                    store.set_setting("excel_pending", "1")
                return False, f"تعذّر حفظ ملف Excel: {e}. بيانات المبيعات محفوظة بأمان."
            if d1 is None and d2 is None:
                store.set_setting("excel_pending", "0")
            return True, "تم تحديث ملف Excel بنجاح"
        finally:
            store.close()


def write_template(path):
    """Empty, formatted workbook (the 'initial Excel report template')."""
    import tempfile
    d = tempfile.mkdtemp()
    s = Store(Path(d) / "t.db")
    try:
        _save_atomic(build_workbook(s), Path(path))
    finally:
        s.close()
