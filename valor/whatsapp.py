"""WhatsApp Web hand-off: opens the chat with the message ready. Nothing is ever sent automatically and no
WhatsApp API is used. A web link cannot attach files, so the invoice PNG is put on the clipboard (Ctrl+V in the chat)."""
import io
import sys
from urllib.parse import quote


def build_message(store_name, customer_name, sale_no):
    name = (customer_name or "").strip()
    hello = f"أهلاً {name}" if name else "أهلاً بك"
    return f"{hello}، شكراً لتعاملك مع {store_name}.\nمرفق فاتورتك رقم {sale_no}.\nنتمنى أن تنال إعجابك."


def chat_url(number, text):
    return f"https://web.whatsapp.com/send?phone={number}&text={quote(text)}"


def copy_image_to_clipboard(img):
    """Windows only (CF_DIB via ctypes). Returns True if the image is now on the clipboard."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        data = buf.getvalue()[14:]                              # drop the BMP file header -> DIB
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        k32.GlobalAlloc.restype, k32.GlobalAlloc.argtypes = ctypes.c_void_p, [ctypes.c_uint, ctypes.c_size_t]
        k32.GlobalLock.restype, k32.GlobalLock.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        k32.GlobalFree.argtypes = [ctypes.c_void_p]
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.SetClipboardData.restype, u32.SetClipboardData.argtypes = ctypes.c_void_p, [ctypes.c_uint, ctypes.c_void_p]
        h = k32.GlobalAlloc(0x0002, len(data))                  # GMEM_MOVEABLE
        if not h:
            return False
        ctypes.memmove(k32.GlobalLock(h), data, len(data))
        k32.GlobalUnlock(h)
        if not u32.OpenClipboard(None):
            k32.GlobalFree(h)
            return False
        try:
            u32.EmptyClipboard()
            if not u32.SetClipboardData(8, h):                  # CF_DIB; on success the clipboard owns the memory
                k32.GlobalFree(h)
                return False
            return True
        finally:
            u32.CloseClipboard()
    except Exception:
        return False
