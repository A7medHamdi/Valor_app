"""Receipt rendering (58/80 mm), Arabic shaping, PDF, and the Windows printing logic (with a FAKE GDI:
the real printer dialog can only be tried on Windows)."""
import ctypes
import re
import tempfile
import types
from pathlib import Path

from PIL import Image, ImageChops

from valor import printing, receipt_render as rr
from valor.db import Store


def make_data(kind):
    s = Store(Path(tempfile.mkdtemp()) / "r.db")
    s.set_setting("store_phone", "01001234567"); s.set_setting("store_address", "شارع الجمهورية - المنصورة")
    s.add_product({"name": "هودي VALOR أوفر سايز قطن", "retail_price": 650}, [{"color": "أسود", "size": "XL", "qty": 99, "cost": 300}])
    s.add_product({"name": "T-Shirt Basic", "retail_price": 250}, [{"color": "أبيض", "size": "M", "qty": 99, "cost": 100}])
    v = {r["name"]: r["vid"] for r in s.list_variants()}
    items = [{"variant_id": v["هودي VALOR أوفر سايز قطن"], "qty": 2, "price": 650},
             {"variant_id": v["T-Shirt Basic"], "qty": 3, "price": 250}]
    cid = None
    if kind == "shipping":
        cid = s.add_customer({"name": "منى عبد الرحمن السيد", "phone": "01112223334", "kind": "shipping",
                              "phone2": "01222223334", "governorate": "الإسكندرية", "city": "سيدي جابر",
                              "area": "شارع البحر", "address": "عمارة 5 الدور الثالث شقة 12 أمام مسجد الرحمن",
                              "delivery_note": "بجوار صيدلية الشفاء"})
    elif kind == "local":
        cid = s.add_customer({"name": "أحمد محمد", "phone": "01001234567", "kind": "local"})
    sid = s.create_sale(items, discount=100, customer_id=cid, paid=1000 if cid else None, payment_method="إنستاباي")
    return s, sid


def record_text(data, width):
    """Render while recording every logical string drawn (a bitmap cannot be read back)."""
    seen = []
    orig = {n: getattr(rr._Canvas, n) for n in ("line", "para", "row")}

    def spy(name):
        def f(self, *a, **k):
            seen.extend(x for x in a if isinstance(x, str))
            return orig[name](self, *a, **k)
        return f
    for n in orig:
        setattr(rr._Canvas, n, spy(n))
    try:
        img = rr.render_receipt(data, width)
    finally:
        for n, fn in orig.items():
            setattr(rr._Canvas, n, fn)
    return img, " | ".join(seen)


def ink_box(img):
    return ImageChops.invert(img.convert("L")).getbbox()


def test_shaping_and_bidi():
    assert rr.shape("بيت") == "\uFE91\uFEF4\uFE96"                       # initial + medial + final
    assert rr.shape("لا") == "\uFEFB" and rr.shape("بلا") == "\uFE91\uFEFC"   # lam-alef ligature (isolated / final)
    assert rr.shape("دار") == "\uFEA9\uFE8D\uFEAD"                       # right-joining letters never connect forward
    assert rr.shape("كَتَب") == rr.shape("كتب")                          # diacritics dropped
    vis = rr.visual(rr.shape("فاتورة") + " " + rr.ltr("S-00012"))
    assert vis.startswith("S-00012")                                       # codes stay readable (not mirrored)
    assert rr.visual("1,250.00 " + rr.shape("ج.م")).endswith("1,250.00")  # number stays at the right (first read)
    assert rr.visual("250.00 × 3").count("250.00") == 1 and "00.052" not in rr.visual("250.00 × 3")


def test_receipts():
    for kind in ("shipping", "local", "anon"):
        s, sid = make_data(kind)
        data = s.receipt_data(sid)
        for w in (58, 80):
            img, text = record_text(data, w)
            assert img.mode == "L" and img.width == rr.WIDTHS_PX[w] and 400 < img.height < 4000
            box = ink_box(img)
            m = max(10, img.width // 40)
            assert box[0] >= m - 1 and box[2] <= img.width - m + 1, (kind, w, box)       # nothing cut / outside the margins
            assert "S-00001" in text and "1,950.00" in text and "950.00" in text and "إنستاباي" in text
            assert "شكراً لتسوقكم" in text or "شكرا" in text
            if kind == "shipping":
                for must in ("01112223334", "01222223334", "منى عبد الرحمن السيد", "عنوان الشحن", "الإسكندرية",
                             "سيدي جابر", "شارع البحر", "عمارة 5", "بجوار صيدلية الشفاء", "عميل شحن"):
                    assert must in text, must
            elif kind == "local":
                assert "01001234567" in text and "أحمد محمد" in text and "عميل محلي" in text
                assert "عنوان الشحن" not in text and "المتبقي" in text
            else:
                assert "عميل نقدي" in text and "01112223334" not in text
            assert rr.to_bw(img).mode == "1"
    s, sid = make_data("shipping"); d = s.receipt_data(sid)
    assert rr.render_receipt(d, 58).size != rr.render_receipt(d, 80).size       # each width has its own layout
    # a very long receipt and a very long unbroken word still fit
    big = dict(d); big["lines"] = [dict(d["lines"][0], product_name="ص" * 90 + str(i)) for i in range(60)]
    img = rr.render_receipt(big, 58)
    assert img.height > 4000 and ink_box(img)[2] <= img.width - 9
    big["logo"] = False
    assert ink_box(rr.render_receipt(big, 80))
    try:
        rr.render_receipt(d, 70); raise AssertionError
    except ValueError:
        pass
    # a returned line / a later payment appear on a reprint
    s.return_item(s.sale_lines(sid)[1]["line_id"], 1); s.record_payment(sid, 100, "نقدي")
    _, text = record_text(s.receipt_data(sid), 80)
    assert "مرتجع: 1" in text and "المرتجعات" in text and "دفعة" in text


def test_pdf():
    s, sid = make_data("shipping")
    d = s.receipt_data(sid)
    for w in (58, 80):
        p = Path(tempfile.mkdtemp()) / f"r{w}.pdf"
        rr.save_pdf(rr.render_receipt(d, w), p, w)
        raw = p.read_bytes()
        assert raw.startswith(b"%PDF") and raw.count(b"/Type /Page\n") + raw.count(b"/Type /Page ") >= 1
        box = re.search(rb"/MediaBox \[ *0 *0 *([\d.]+) *([\d.]+)", raw)
        assert abs(float(box.group(1)) - w / 25.4 * 72) < 1.5, box.group(0)         # the page IS the paper width
    png = rr.save_png(rr.render_receipt(d, 80), Path(tempfile.mkdtemp()) / "r.png")
    assert Image.open(png).width == 576


def fake_gdi(dialog_ok=True, ext_err=0, stretch=5, caps=None, hdc=4242):
    calls, caps = [], caps or {8: 576, 10: 900, 88: 203}

    def mk(name, fn=lambda *a: 1):
        def f(*a):
            calls.append((name, a))
            return fn(*a)
        return f

    def printdlg(ref):
        calls.append(("PrintDlgW", ()))
        if not dialog_ok:
            return 0
        ref._obj.hDC = hdc
        return 1
    comdlg = types.SimpleNamespace(PrintDlgW=printdlg, CommDlgExtendedError=mk("CommDlgExtendedError", lambda: ext_err))
    gdi = types.SimpleNamespace(StartDocW=mk("StartDocW"), StartPage=mk("StartPage"), EndPage=mk("EndPage"),
                                EndDoc=mk("EndDoc"), DeleteDC=mk("DeleteDC"),
                                GetDeviceCaps=mk("GetDeviceCaps", lambda h, i: caps[i]),
                                StretchDIBits=mk("StretchDIBits", lambda *a: stretch))
    kernel = types.SimpleNamespace(GlobalFree=mk("GlobalFree"))
    return (comdlg, gdi, kernel), calls


def test_printing():
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(printing.PRINTDLGW) == 120 and ctypes.sizeof(printing.DOCINFOW) == 40
    assert ctypes.sizeof(printing.BITMAPINFOHEADER) == 40
    img = Image.new("RGB", (5, 2), (10, 20, 30))
    img.putpixel((0, 0), (255, 0, 0))
    data, stride = printing.dib_bytes(img)
    assert stride == 16 and len(data) == 32 and data[:3] == bytes([0, 0, 255])       # BGR, rows padded to 4 bytes, top-down
    assert printing.dib_bytes(Image.new("L", (576, 3), 255))[1] == 1728
    pages, scale = printing.plan_pages(576, 2000, 576, 900)
    assert scale == 1 and pages == [(0, 900), (900, 1800), (1800, 2000)]
    pages, scale = printing.plan_pages(576, 1000, 288, 100)                           # half size: 200 source rows per page
    assert scale == 0.5 and pages[0] == (0, 200) and pages[-1][1] == 1000 and len(pages) == 5
    assert printing.plan_pages(576, 50, 576, 10 ** 6)[0] == [(0, 50)]

    real = (printing.is_windows, printing._load)
    try:
        printing.is_windows = lambda: False
        try:
            printing.print_image(Image.new("L", (576, 10), 255)); raise AssertionError
        except printing.PrintError as e:
            assert "Windows" in str(e)
        printing.is_windows = lambda: True
        img = Image.new("L", (576, 2000), 255)
        dlls, calls = fake_gdi()
        printing._load = lambda: dlls
        printing.print_image(img, 80, "t")
        names = [c[0] for c in calls]
        assert names[:3] == ["PrintDlgW", "GetDeviceCaps", "GetDeviceCaps"] and names.count("StretchDIBits") == 3
        body = names[names.index("StartDocW"):]
        assert body == ["StartDocW"] + ["StartPage", "StretchDIBits", "EndPage"] * 3 + ["EndDoc", "DeleteDC"], body
        stretch = [c[1] for c in calls if c[0] == "StretchDIBits"][0]
        assert stretch[3] == 576 and stretch[4] == 900 and stretch[7] == 576 and stretch[8] == 900   # full paper width, first slice
        # 58 mm on a big A4 page: printed at its real width, centred nowhere: left aligned, never stretched to A4
        dlls, calls = fake_gdi(caps={8: 4960, 10: 7016, 88: 600})
        printing._load = lambda: dlls
        printing.print_image(Image.new("L", (384, 700), 255), 58)
        assert [c[1] for c in calls if c[0] == "StretchDIBits"][0][3] == round(58 / 25.4 * 600)
        # user cancels the dialog -> nothing printed
        dlls, calls = fake_gdi(dialog_ok=False, ext_err=0)
        printing._load = lambda: dlls
        try:
            printing.print_image(img); raise AssertionError
        except printing.PrintCancelled:
            assert [c[0] for c in calls] == ["PrintDlgW", "CommDlgExtendedError"]
        # dialog error / printer refuses the page -> clear error, and the job + DC are always closed
        dlls, calls = fake_gdi(dialog_ok=False, ext_err=4100)
        printing._load = lambda: dlls
        try:
            printing.print_image(img); raise AssertionError
        except printing.PrintError as e:
            assert "4100" in str(e)
        dlls, calls = fake_gdi(stretch=0)
        printing._load = lambda: dlls
        try:
            printing.print_image(img); raise AssertionError
        except printing.PrintError:
            names = [c[0] for c in calls]
            assert names[-2:] == ["EndDoc", "DeleteDC"]
    finally:
        printing.is_windows, printing._load = real


def run():
    test_shaping_and_bidi(); test_receipts(); test_pdf(); test_printing()
    print("receipt + printing tests passed")


if __name__ == "__main__":
    run()
