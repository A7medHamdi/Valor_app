"""Arabic helpers: number parsing, date/money formatting."""
import datetime as dt
import re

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


def normalize_phone(text) -> str:
    """Digits only, Arabic digits converted, Egyptian +20 / 0020 written as 0xxxxxxxxxx.
    Used to compare phone numbers ('+20 100 123 4567' == '٠١٠٠١٢٣٤٥٦٧')."""
    s = normalize_digits(text)
    intl = s.lstrip().startswith("+")
    s = re.sub(r"\D", "", s)
    if s.startswith("00"):
        s, intl = s[2:], True
    if s.startswith("20") and (intl or len(s) == 12):
        s = "0" + s[2:]
    if not 7 <= len(s) <= 15:
        raise ValueError("رقم الهاتف غير صحيح، اكتب من 7 إلى 15 رقماً")
    return s


def whatsapp_number(phone) -> str:
    """International digits for wa links. 01001234567 / +20 100 123 4567 / 0020... -> 201001234567.
    Raises ValueError (Arabic message) if it is not a usable mobile number."""
    try:
        s = normalize_phone(phone)
    except ValueError:
        raise ValueError("رقم هاتف العميل غير صحيح أو غير مكتوب")
    if len(s) == 10 and s.startswith("1"):                 # typed without the leading 0
        s = "0" + s
    if s.startswith("0"):                                   # Egyptian local format
        if len(s) == 11 and s[:3] in ("010", "011", "012", "015"):
            return "20" + s[1:]
        raise ValueError("رقم العميل ليس رقم موبايل مصري صالح لواتساب (يبدأ بـ 010 / 011 / 012 / 015 ويتكون من 11 رقماً)")
    if 10 <= len(s) <= 15:                                  # already international (e.g. 9715...)
        return s
    raise ValueError("رقم هاتف العميل غير صالح لواتساب")
