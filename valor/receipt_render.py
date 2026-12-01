"""Thermal receipt as a black-and-white bitmap (58 mm = 384 px wide, 80 mm = 576 px wide).

Why a bitmap: every Windows printer driver can print one, it is identical on screen / PDF / paper, and it
avoids ESC/POS Arabic code pages. Arabic is shaped and re-ordered here with the standard library only
(unicodedata gives the joining forms), so it does not depend on libraqm / extra packages and PIL is told
NOT to shape again (BASIC layout).
"""
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .arabic import fmt_datetime
from .config import resource_path

WIDTHS_PX = {58: 384, 80: 576}
LRI, PDI = "\u2066", "\u2069"           # isolate a run that must stay left-to-right (numbers, codes, phones)


def ltr(text):
    return f"{LRI}{text}{PDI}"


# ============================================================ Arabic shaping (logical -> presentation forms)
_FORMS, _LIGA = {}, {}
for _cp in range(0xFE70, 0xFF00):
    _dec = unicodedata.decomposition(chr(_cp))
    if _dec.startswith("<"):
        _tag, _rest = _dec[1:].split(">")
        _parts = _rest.split()
        if len(_parts) == 1:
            _FORMS.setdefault(chr(int(_parts[0], 16)), {})[_tag] = chr(_cp)
        elif len(_parts) == 2 and _parts[0] == "0644":
            _LIGA.setdefault(chr(int(_parts[1], 16)), {})[_tag] = chr(_cp)
_SKIP = set(range(0x064B, 0x0660)) | {0x0670, 0x0640}      # diacritics and tatweel are dropped on receipts


def _dual(c):
    f = _FORMS.get(c)
    return bool(f and "initial" in f)


def _right(c):
    f = _FORMS.get(c)
    return bool(f and "initial" not in f and "final" in f)


def shape(text):
    s = [ch for ch in text if ord(ch) not in _SKIP]
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        prev_joins = i > 0 and _dual(s[i - 1])               # previous letter connects to this one
        if c == "\u0644" and i + 1 < n and s[i + 1] in _LIGA:    # lam + alef -> one ligature
            lig = _LIGA[s[i + 1]]
            out.append(lig["final"] if prev_joins and "final" in lig else lig["isolated"])
            i += 2
            continue
        f = _FORMS.get(c)
        if not f:
            out.append(c); i += 1; continue
        next_joins = _dual(c) and i + 1 < n and (_dual(s[i + 1]) or _right(s[i + 1]))
        if _dual(c):
            form = ("medial" if prev_joins else "initial") if next_joins else ("final" if prev_joins else "isolated")
        else:
            form = "final" if prev_joins and "final" in f else "isolated"
        out.append(f.get(form, c)); i += 1
    return "".join(out)


# ============================================================ bidi (right-to-left paragraph, simplified UAX #9)
_MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "<": ">", ">": "<", "{": "}", "}": "{"}


def _cls(ch):
    o = ord(ch)
    if ch.isdigit():
        return "EN"
    if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        return "R"
    if ch.isalpha():
        return "L"
    return "N"


def visual(text):
    """Logical (typed) order -> left-to-right drawing order for an RTL line. Handles LRI..PDI isolates."""
    chars, cls, forced = [], [], False
    for ch in text:
        if ch == LRI:
            forced = True
        elif ch == PDI:
            forced = False
        else:
            chars.append(ch); cls.append("L" if forced else _cls(ch))
    n = len(chars)
    # separators inside numbers stay part of the number: 1,250.00  10:30  12/05  50%
    for i in range(1, n - 1):
        if chars[i] in ".,:/" and cls[i - 1] == "EN" and cls[i + 1] == "EN":
            cls[i] = "EN"
    for i in range(1, n):
        if chars[i] == "%" and cls[i - 1] == "EN":
            cls[i] = "EN"
    i = 0
    while i < n:                                                              # neutrals take the surrounding direction
        if cls[i] == "N":
            j = i
            while j < n and cls[j] == "N":
                j += 1
            strong = lambda k: "R" if cls[k] in ("R", "EN") else "L"          # noqa: E731
            left = strong(i - 1) if i > 0 else "R"
            right = strong(j) if j < n else "R"
            d = left if left == right else "R"
            for k in range(i, j):
                cls[k] = d
            i = j
        else:
            i += 1
    level = [1 if c == "R" else 2 for c in cls]
    pairs = list(zip(chars, level))
    i = 0
    while i < n:                                                              # keep LTR runs readable after the flip
        if pairs[i][1] == 2:
            j = i
            while j < n and pairs[j][1] == 2:
                j += 1
            pairs[i:j] = pairs[i:j][::-1]
            i = j
        else:
            i += 1
    pairs.reverse()
    return "".join(_MIRROR.get(c, c) if lv == 1 else c for c, lv in pairs)


def prep(logical):
    return visual(shape(logical))


# ============================================================ fonts
def _font_path(bold):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for p in (resource_path(f"assets/fonts/{name}"),
              Path(r"C:\Windows\Fonts") / ("tahomabd.ttf" if bold else "tahoma.ttf"),
              Path(r"C:\Windows\Fonts") / ("arialbd.ttf" if bold else "arial.ttf"),
              Path("/usr/share/fonts/truetype/dejavu") / name):
        if p.exists():
            return str(p)
    raise FileNotFoundError("لم يتم العثور على خط الإيصال")


_font_cache = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(_font_path(bold), size, layout_engine=ImageFont.Layout.BASIC)
    return _font_cache[key]


# ============================================================ canvas
class _Canvas:
    def __init__(self, width):
        self.w, self.margin = width, max(10, width // 40)
        self.img = Image.new("L", (width, 600), 255)
        self.d = ImageDraw.Draw(self.img)
        self.y = self.margin
        self.ink_width = width - 2 * self.margin

    def _room(self, h):
        if self.y + h + self.margin > self.img.height:
            bigger = Image.new("L", (self.w, self.img.height + max(600, h)), 255)
            bigger.paste(self.img, (0, 0))
            self.img, self.d = bigger, ImageDraw.Draw(bigger)

    def width_of(self, logical, f):
        return f.getlength(prep(logical))

    def line(self, logical, f, align="right", gap=1.3):
        h = int(f.size * gap)
        self._room(h)
        vis = prep(logical)
        x = {"right": self.w - self.margin, "left": self.margin, "center": self.w // 2}[align]
        anchor = {"right": "ra", "left": "la", "center": "ma"}[align]
        self.d.text((x, self.y), vis, font=f, fill=0, anchor=anchor)
        self.y += h

    def wrap(self, logical, f, maxw=None):
        maxw = maxw or self.ink_width
        lines, cur = [], ""
        for word in logical.split():
            trial = (cur + " " + word).strip()
            if cur and self.width_of(trial, f) > maxw:
                lines.append(cur); cur = word
            else:
                cur = trial
            while self.width_of(cur, f) > maxw and len(cur) > 1:          # a single over-long word: break it
                k = len(cur)
                while k > 1 and self.width_of(cur[:k], f) > maxw:
                    k -= 1
                lines.append(cur[:k]); cur = cur[k:]
        if cur:
            lines.append(cur)
        return lines or [""]

    def para(self, logical, f, align="right", gap=1.3):
        for ln in self.wrap(logical, f):
            self.line(ln, f, align, gap)

    def row(self, right_text, left_text, f_right, f_left=None, gap=1.3):
        """label on the right, value on the left; if they do not fit together the value drops to its own line."""
        f_left = f_left or f_right
        wr, wl = self.width_of(right_text, f_right), self.width_of(left_text, f_left)
        if wr + wl + 12 <= self.ink_width:
            h = int(max(f_right.size, f_left.size) * gap)
            self._room(h)
            self.d.text((self.w - self.margin, self.y), prep(right_text), font=f_right, fill=0, anchor="ra")
            self.d.text((self.margin, self.y), prep(left_text), font=f_left, fill=0, anchor="la")
            self.y += h
        else:
            self.para(right_text, f_right, "right", gap)
            self.para(left_text, f_left, "left", gap)

    def rule(self, style="dash", pad=6):
        self._room(pad * 2 + 4)
        y = self.y + pad
        if style == "dash":
            x = self.margin
            while x < self.w - self.margin:
                self.d.line((x, y, min(x + 8, self.w - self.margin), y), fill=0, width=2)
                x += 14
        else:
            self.d.line((self.margin, y, self.w - self.margin, y), fill=0, width=3 if style == "heavy" else 1)
        self.y += pad * 2 + 4

    def space(self, h):
        self._room(h)
        self.y += h

    def finish(self):
        return self.img.crop((0, 0, self.w, self.y + self.margin))


# ============================================================ the receipt
SIZES = {80: dict(body=24, small=20, big=36, logo=54), 58: dict(body=20, small=17, big=29, logo=42)}


def money(x):
    return f"{x:,.2f}"


def render_receipt(data, width_mm=80):
    """data = Store.receipt_data(...).  Returns a PIL image (mode 'L')."""
    if width_mm not in WIDTHS_PX:
        raise ValueError("مقاس الإيصال غير مدعوم")
    sz = SIZES[width_mm]
    cv = _Canvas(WIDTHS_PX[width_mm])
    body, bold, small = font(sz["body"]), font(sz["body"], True), font(sz["small"])
    sale, inv, cust, sym = data["sale"], data["invoice"], data["customer"], data["symbol"]
    show_logo = data.get("logo", True)

    # --- brand + store details -------------------------------------------------------------
    if show_logo:
        cv.rule("heavy", 2)
        cv.line("V A L O R", font(sz["logo"], True), "center", 1.15)
        cv.rule("heavy", 2)
    store = data["store"].strip()
    if store and (not show_logo or store.upper() != "VALOR"):
        cv.para(store, font(sz["big"] - 6, True), "center")
    if data["store_address"]:
        cv.para(data["store_address"], small, "center")
    if data["store_phone"]:
        cv.line("هاتف: " + ltr(data["store_phone"]), small, "center")
    cv.rule("dash")

    # --- invoice ---------------------------------------------------------------------------
    cv.row("فاتورة بيع رقم", ltr(data["sale_no"]), bold, font(sz["body"] + 2, True))
    cv.row("التاريخ", fmt_datetime(sale["sale_date"]), body)

    # --- customer (phone is printed large on purpose) ------------------------------------------
    cv.rule("dash")
    if cust:
        cv.row("العميل", cust["name"], body, bold)
        cv.row("الهاتف", ltr(cust["phone"]), body, font(sz["body"] + 3, True))
        kind = {"local": "عميل محلي", "shipping": "عميل شحن"}.get(cust.get("kind"), "")
        if kind:
            cv.row("نوع العميل", kind, body)
        if cust.get("kind") == "shipping":
            if cust.get("phone2"):
                cv.row("هاتف إضافي", ltr(cust["phone2"]), body)
            cv.line("عنوان الشحن:", bold)
            where = " - ".join(x for x in (cust.get("governorate"), cust.get("city"), cust.get("area")) if x)
            if where:
                cv.para(where, body)
            if cust.get("address"):
                cv.para(cust["address"], body)
            if cust.get("delivery_note"):
                cv.para("علامة مميزة: " + cust["delivery_note"], small)
    else:
        cv.row("العميل", "عميل نقدي", body)
    cv.rule("dash")

    # --- items -----------------------------------------------------------------------------
    cv.row("الصنف", f"الإجمالي ({sym})", small)
    cv.rule("solid", 3)
    gross = 0.0
    for ln in data["lines"]:
        total = ln["qty"] * ln["unit_price"]
        gross += total
        cv.para(ln["product_name"], bold)
        cv.line(f"اللون: {ln['color']}   المقاس: {ln['size']}", small)
        cv.row(f"{ln['qty']} × {money(ln['unit_price'])}", money(total), body, bold)
        if ln["returned_qty"]:
            cv.line(f"مرتجع: {ln['returned_qty']} قطعة", small)
        cv.space(4)
    cv.rule("solid", 3)

    # --- totals ----------------------------------------------------------------------------
    discount = sale["discount"] or 0
    cv.row("المجموع", money(gross), body)
    if discount > 0:
        cv.row("الخصم", money(discount), body)
    if inv["returned_value"] > 0:
        cv.row("المرتجعات", money(inv["returned_value"]), body)
    cv.rule("heavy", 4)
    big = font(sz["big"], True)
    cv.row("الإجمالي", f"{money(inv['payable'])} {sym}", font(sz["body"] + 2, True), big)
    cv.rule("heavy", 4)
    cv.row("المدفوع", f"{money(inv['paid'])} {sym}", bold)
    if inv["due"] > 0.004:
        cv.row("المتبقي", f"{money(inv['due'])} {sym}", font(sz["body"] + 2, True), font(sz["big"] - 4, True))
    else:
        cv.row("المتبقي", f"{money(0)} {sym}", body)
    method = sale["payment_method"]
    if method:
        cv.row("طريقة الدفع", method, body)
    for p in data.get("payments", []):
        cv.row(f"دفعة {p['pay_date'][:10]}", money(p["amount"]), small)

    # --- thanks ----------------------------------------------------------------------------
    cv.rule("dash")
    if data.get("footer"):
        cv.para(data["footer"], bold, "center")
    cv.space(16)
    return cv.finish()


# ============================================================ outputs
def to_bw(img, threshold=150):
    """Pure black/white (what a thermal head prints)."""
    return img.point(lambda p: 255 if p > threshold else 0).convert("1")


def save_pdf(img, path, width_mm=80):
    """One-page PDF whose page is exactly the receipt (58/80 mm wide)."""
    dpi = img.width / (width_mm / 25.4)
    to_bw(img).save(str(path), "PDF", resolution=dpi)
    return Path(path)


def save_png(img, path):
    to_bw(img).convert("L").save(str(path))
    return Path(path)
