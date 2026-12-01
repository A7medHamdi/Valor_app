"""Date ranges for the dashboard / reports (pure functions, so they can be tested without a screen)."""
import datetime as dt

PERIODS = ["اليوم", "آخر 7 أيام", "هذا الشهر", "هذا العام", "الكل", "مخصص"]
_ALIASES = {"الأسبوع": "آخر 7 أيام", "الشهر": "هذا الشهر", "السنة": "هذا العام"}   # names used by older screens


def period_range(name, custom=None, today=None):
    """-> (from_iso, to_iso), both inclusive. custom=(from_iso, to_iso) for 'مخصص'."""
    t = today or dt.date.today()
    name = _ALIASES.get(name, name)
    if name == "اليوم":
        return t.isoformat(), t.isoformat()
    if name == "آخر 7 أيام":
        return (t - dt.timedelta(days=6)).isoformat(), t.isoformat()
    if name == "هذا الشهر":
        return t.replace(day=1).isoformat(), t.isoformat()
    if name == "هذا العام":
        return t.replace(month=1, day=1).isoformat(), t.isoformat()
    if name == "مخصص":
        if not custom:
            raise ValueError("اختر تاريخ البداية والنهاية")
        a, b = custom
        if a > b:
            raise ValueError("تاريخ البداية بعد تاريخ النهاية")
        return a, b
    return "0000-01-01", "9999-12-31"
