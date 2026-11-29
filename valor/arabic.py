"""Arabic helpers: number parsing, date/money formatting."""
import datetime as dt

MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
          "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬،", "01234567890123456789.,,")


def normalize_digits(text) -> str:
    return str(text).translate(_DIGITS).strip()


def parse_number(text, field="القيمة", allow_empty=False, default=0.0):
    s = normalize_digits(text).replace(",", "")
    if s == "":
        if allow_empty:
            return default
        raise ValueError(f"من فضلك أدخل {field}")
    try:
        v = float(s)
    except ValueError:
        raise ValueError(f"{field} غير صحيحة، أدخل رقماً فقط")
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{field} غير صحيحة")
    return v


def parse_int(text, field="الكمية", allow_empty=False, default=0):
    v = parse_number(text, field, allow_empty, default)
    if abs(v - round(v)) > 1e-9:
        raise ValueError(f"{field} يجب أن تكون عدداً صحيحاً")
    return int(round(v))


def parse_date(text, field="التاريخ") -> str:
    s = normalize_digits(text).replace("/", "-")
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{field} غير صحيح، اكتبه بالشكل 2026-11-28")


def fmt_money(x, symbol="ج.م") -> str:
    x = 0 if x is None else x
    return f"{x:,.2f} {symbol}"


def fmt_date(iso: str) -> str:
    d = dt.datetime.strptime(iso[:10], "%Y-%m-%d")
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_datetime(iso: str) -> str:
    d = dt.datetime.strptime(iso[:19], "%Y-%m-%d %H:%M:%S")
    h12 = d.hour % 12 or 12
    ap = "ص" if d.hour < 12 else "م"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year} - {h12}:{d.minute:02d} {ap}"


def fmt_sale_id(i) -> str:
    return f"S-{int(i):05d}"


def fnum(x) -> str:
    """Number for an input field: up to 4 decimals, no 6-significant-digit truncation (unlike '{:g}')."""
    s = f"{float(x):.4f}".rstrip("0").rstrip(".")
    return s or "0"
