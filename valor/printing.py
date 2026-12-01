"""Print the receipt bitmap through the standard Windows print dialog (comdlg32 PrintDlgW + GDI), ctypes only.

The user picks the printer in the normal Windows dialog (a thermal printer, 'Microsoft Print to PDF', any other).
IMPORTANT: this can only run on Windows; the logic around it (paging, pixel packing, call order) is unit-tested
with a fake GDI, but a real printer has to be tried on the real PC.
"""
import ctypes
import sys
from ctypes import wintypes


class PrintError(Exception):
    """Printing failed (message in Arabic, safe to show)."""


class PrintCancelled(Exception):
    """The user closed the print dialog."""


PD_RETURNDC, PD_NOSELECTION, PD_NOPAGENUMS, PD_USEDEVMODECOPIESANDCOLLATE = 0x100, 0x4, 0x8, 0x40000
HORZRES, VERTRES, LOGPIXELSX = 8, 10, 88
SRCCOPY = 0x00CC0020
GDI_ERROR = 0xFFFFFFFF


class PRINTDLGW(ctypes.Structure):
    _fields_ = [("lStructSize", ctypes.c_uint32), ("hwndOwner", ctypes.c_void_p), ("hDevMode", ctypes.c_void_p),
                ("hDevNames", ctypes.c_void_p), ("hDC", ctypes.c_void_p), ("Flags", ctypes.c_uint32),
                ("nFromPage", ctypes.c_uint16), ("nToPage", ctypes.c_uint16), ("nMinPage", ctypes.c_uint16),
                ("nMaxPage", ctypes.c_uint16), ("nCopies", ctypes.c_uint16), ("hInstance", ctypes.c_void_p),
                ("lCustData", ctypes.c_void_p), ("lpfnPrintHook", ctypes.c_void_p),
                ("lpfnSetupHook", ctypes.c_void_p), ("lpPrintTemplateName", wintypes.LPCWSTR),
                ("lpSetupTemplateName", wintypes.LPCWSTR), ("hPrintTemplate", ctypes.c_void_p),
                ("hSetupTemplate", ctypes.c_void_p)]


class DOCINFOW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR), ("lpszOutput", wintypes.LPCWSTR),
                ("lpszDatatype", wintypes.LPCWSTR), ("fwType", ctypes.c_uint32)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


def is_windows():
    return sys.platform == "win32"


def _load():
    comdlg32 = ctypes.WinDLL("comdlg32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    H = ctypes.c_void_p
    comdlg32.PrintDlgW.argtypes, comdlg32.PrintDlgW.restype = [ctypes.POINTER(PRINTDLGW)], ctypes.c_int32
    comdlg32.CommDlgExtendedError.argtypes, comdlg32.CommDlgExtendedError.restype = [], ctypes.c_uint32
    gdi32.StartDocW.argtypes, gdi32.StartDocW.restype = [H, ctypes.POINTER(DOCINFOW)], ctypes.c_int
    for name in ("StartPage", "EndPage", "EndDoc"):
        fn = getattr(gdi32, name)
        fn.argtypes, fn.restype = [H], ctypes.c_int
    gdi32.DeleteDC.argtypes, gdi32.DeleteDC.restype = [H], ctypes.c_int32
    gdi32.GetDeviceCaps.argtypes, gdi32.GetDeviceCaps.restype = [H, ctypes.c_int], ctypes.c_int
    gdi32.StretchDIBits.argtypes = [H] + [ctypes.c_int] * 8 + [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                                              ctypes.c_uint32]
    gdi32.StretchDIBits.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes, kernel32.GlobalFree.restype = [H], H
    return comdlg32, gdi32, kernel32


def dib_bytes(img):
    """24-bit top-down DIB rows (BGR, each row padded to 4 bytes). -> (bytes, stride)"""
    rgb = img.convert("RGB")
    stride = ((rgb.width * 3 + 3) // 4) * 4
    return rgb.tobytes("raw", "BGR", stride, 1), stride


def plan_pages(img_w, img_h, target_w, page_h_px):
    """Slice a tall receipt into pieces that each fit one printed page. -> ([(y0, y1)...], scale)"""
    scale = target_w / img_w
    per_page = max(1, int(page_h_px / scale))
    return [(y, min(y + per_page, img_h)) for y in range(0, img_h, per_page)], scale


def print_image(img, width_mm=80, doc_name="VALOR receipt", hwnd=None):
    if not is_windows():
        raise PrintError("الطباعة المباشرة متاحة على Windows فقط. احفظ الإيصال PDF واطبعه.")
    comdlg32, gdi32, kernel32 = _load()
    pd = PRINTDLGW()
    pd.lStructSize = ctypes.sizeof(PRINTDLGW)
    pd.hwndOwner = hwnd
    pd.Flags = PD_RETURNDC | PD_NOSELECTION | PD_NOPAGENUMS | PD_USEDEVMODECOPIESANDCOLLATE
    pd.nCopies = 1
    if not comdlg32.PrintDlgW(ctypes.byref(pd)):
        code = comdlg32.CommDlgExtendedError()
        if code == 0:
            raise PrintCancelled()
        raise PrintError(f"تعذّر فتح نافذة الطباعة (رمز {code})")
    hdc = pd.hDC
    try:
        if not hdc:
            raise PrintError("لم يتم اختيار طابعة")
        dpi_x = gdi32.GetDeviceCaps(hdc, LOGPIXELSX) or 203
        horz = gdi32.GetDeviceCaps(hdc, HORZRES) or img.width
        vert = gdi32.GetDeviceCaps(hdc, VERTRES) or 10 ** 6
        target_w = max(1, min(horz, round(width_mm / 25.4 * dpi_x)))   # true paper width, never wider than the page
        pages, scale = plan_pages(img.width, img.height, target_w, vert)
        doc = DOCINFOW(ctypes.sizeof(DOCINFOW), doc_name, None, None, 0)
        if gdi32.StartDocW(hdc, ctypes.byref(doc)) <= 0:
            raise PrintError("تعذّر بدء مهمة الطباعة")
        try:
            for y0, y1 in pages:
                piece = img.crop((0, y0, img.width, y1))
                data, _ = dib_bytes(piece)
                bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), piece.width, -piece.height, 1, 24, 0,
                                       len(data), 0, 0, 0, 0)
                buf = ctypes.create_string_buffer(data, len(data))
                gdi32.StartPage(hdc)
                lines = gdi32.StretchDIBits(hdc, 0, 0, target_w, max(1, round(piece.height * scale)), 0, 0,
                                            piece.width, piece.height, buf, ctypes.byref(bih), 0, SRCCOPY)
                gdi32.EndPage(hdc)
                if lines in (0, GDI_ERROR, -1):
                    raise PrintError("رفضت الطابعة صفحة الإيصال")
        finally:
            gdi32.EndDoc(hdc)
    finally:
        if hdc:
            gdi32.DeleteDC(hdc)
        for h in (pd.hDevMode, pd.hDevNames):
            if h:
                kernel32.GlobalFree(h)
