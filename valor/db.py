"""VALOR core: SQLite schema + all business rules.

SQLite is the single source of truth. Every stock-changing operation runs in
one transaction, so a sale and its stock decrease succeed or fail together.
Sales/purchases keep *snapshots* of product data and cost, so editing a
product or price later never changes history.
"""
import datetime as dt
import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .arabic import fmt_sale_id, normalize_phone


from .finance import FINANCE_SCHEMA, OPENING, Finance


class ValidationError(Exception):
    """Message is Arabic and safe to show to the user."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sku TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT '',
    fabric TEXT NOT NULL DEFAULT '',
    retail_price REAL NOT NULL DEFAULT 0 CHECK (retail_price >= 0),
    low_stock INTEGER NOT NULL DEFAULT 3 CHECK (low_stock >= 0),
    notes TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS variants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    color TEXT NOT NULL,
    size TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 0 CHECK (qty >= 0),
    avg_cost REAL NOT NULL DEFAULT 0 CHECK (avg_cost >= 0),
    active INTEGER NOT NULL DEFAULT 1,
    UNIQUE (product_id, color, size)
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    purchase_date TEXT NOT NULL,
    supplier TEXT NOT NULL DEFAULT '',
    product_id INTEGER NOT NULL,
    variant_id INTEGER NOT NULL,
    product_name TEXT NOT NULL, sku TEXT NOT NULL, category TEXT NOT NULL DEFAULT '',
    fabric TEXT NOT NULL DEFAULT '', color TEXT NOT NULL, size TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_date TEXT NOT NULL,
    customer_name TEXT NOT NULL DEFAULT '',
    customer_phone TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    discount REAL NOT NULL DEFAULT 0,
    extra_expense REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sale_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    product_id INTEGER NOT NULL,
    variant_id INTEGER NOT NULL,
    product_name TEXT NOT NULL, sku TEXT NOT NULL, category TEXT NOT NULL DEFAULT '',
    fabric TEXT NOT NULL DEFAULT '', color TEXT NOT NULL, size TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    unit_price REAL NOT NULL CHECK (unit_price >= 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    discount REAL NOT NULL DEFAULT 0,
    expense REAL NOT NULL DEFAULT 0,
    returned_qty INTEGER NOT NULL DEFAULT 0 CHECK (returned_qty >= 0 AND returned_qty <= qty),
    returned_discount REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_item_id INTEGER NOT NULL REFERENCES sale_items(id),
    return_date TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    refund_amount REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS stock_adjustments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    variant_id INTEGER NOT NULL REFERENCES variants(id),
    adj_date TEXT NOT NULL,
    old_qty INTEGER NOT NULL, new_qty INTEGER NOT NULL,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS change_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    change_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('qty','price','cost')),
    product_id INTEGER NOT NULL,
    variant_id INTEGER,
    product_name TEXT NOT NULL, sku TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '', size TEXT NOT NULL DEFAULT '',
    old_value REAL NOT NULL, new_value REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    phone_norm TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT 'local' CHECK (kind IN ('local','shipping')),
    phone2 TEXT NOT NULL DEFAULT '',
    governorate TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    delivery_note TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    pay_date TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    method TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_payments_sale ON payments(sale_id);
CREATE INDEX IF NOT EXISTS ix_changelog_date ON change_log(change_date);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(sale_date);
CREATE INDEX IF NOT EXISTS ix_items_sale ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS ix_purch_date ON purchases(purchase_date);

"""

VIEW_SQL = """CREATE VIEW v_lines AS
SELECT si.id AS line_id, si.sale_id, s.sale_date, substr(s.sale_date,1,10) AS day,
       substr(s.sale_date,1,7) AS month,
       s.customer_name, si.product_id, si.variant_id, si.product_name, si.sku,
       si.category, si.fabric, si.color, si.size,
       si.qty, si.returned_qty, si.qty - si.returned_qty AS eff_qty,
       si.unit_price, si.unit_cost,
       (si.qty - si.returned_qty) * si.unit_price AS revenue,
       si.discount - si.returned_discount AS eff_discount,
       (si.qty - si.returned_qty) * si.unit_cost AS cogs,
       si.expense AS expense,
       (si.qty - si.returned_qty) * (si.unit_price - si.unit_cost) AS gross,
       (si.qty - si.returned_qty) * (si.unit_price - si.unit_cost)
           - (si.discount - si.returned_discount) - si.expense AS net
FROM sale_items si JOIN sales s ON s.id = si.sale_id"""

INVOICES_SQL = """CREATE VIEW v_invoices AS
SELECT s.id AS sale_id, s.sale_date, substr(s.sale_date,1,10) AS day, s.customer_id,
       ROUND(t.original_total, 2) AS original_total,
       ROUND(t.payable, 2) AS payable,
       ROUND(t.returned_value, 2) AS returned_value,
       ROUND(CASE WHEN s.paid_amount IS NULL THEN t.original_total
                  ELSE s.paid_amount + COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.sale_id = s.id), 0)
             END, 2) AS paid,
       ROUND(MAX(t.payable - CASE WHEN s.paid_amount IS NULL THEN t.original_total
                  ELSE s.paid_amount + COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.sale_id = s.id), 0)
             END, 0), 2) AS due
FROM sales s JOIN (
    SELECT sale_id,
           SUM(qty * unit_price) - SUM(discount) AS original_total,
           SUM((qty - returned_qty) * unit_price) - SUM(discount - returned_discount) AS payable,
           SUM(returned_qty * unit_price) - SUM(returned_discount) AS returned_value
    FROM sale_items GROUP BY sale_id) t ON t.sale_id = s.id"""

VIEWS = {"v_lines": VIEW_SQL, "v_invoices": INVOICES_SQL}

DEFAULT_SETTINGS = {
    "store_name": "VALOR",
    "currency_name": "جنيه مصري",
    "currency_symbol": "ج.م",
    "low_stock_default": "3",
    "sku_seq": "0",
    "excel_pending": "0",
    "adj_migrated": "0",
    "store_phone": "",
    "store_address": "",
    "receipt_width": "80",
    "receipt_footer": "شكراً لتسوقكم من VALOR",
    "receipt_logo": "1",
}

RECON_REASON = "مطابقة الرصيد مع السجل التاريخي"      # entries of this kind are NOT counted again by the ledger
PAYMENT_METHODS = ["نقدي", "محفظة إلكترونية", "إنستاباي", "بطاقة", "تحويل بنكي"]
CUSTOMER_KINDS = {"local": "محلي", "shipping": "شحن"}

LOW = 8  # decimals kept for average cost (was 4: caused cent-level drift on big quantities)
SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "3XL", "فري سايز"]
DEFAULT_FULL_SET = ["S", "M", "L", "XL", "XXL"]


def r2(x):
    return round(float(x) + 1e-9, 2)


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return dt.date.today().strftime("%Y-%m-%d")


class Store(Finance):
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._open()

    # ------------------------------------------------------------ plumbing
    def _open(self):
        self.conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript(SCHEMA + FINANCE_SCHEMA)
        self._finance_columns()
        self._add_columns()
        self._ensure_views()
        for k, v in DEFAULT_SETTINGS.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        self._migrate()

    def _add_columns(self):
        """Additive, idempotent column upgrades of `sales` (existing rows are NOT rewritten: NULL paid_amount
        means 'legacy invoice, treated as fully paid')."""
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(sales)")}
        wanted = [("customer_id", "INTEGER REFERENCES customers(id)"), ("paid_amount", "REAL"),
                  ("payment_method", "TEXT NOT NULL DEFAULT ''"), ("customer_snapshot", "TEXT NOT NULL DEFAULT ''")]
        missing = [(n, d) for n, d in wanted if n not in have]
        if missing:
            with self.tx() as c:
                have = {r[1] for r in c.execute("PRAGMA table_info(sales)")}      # re-check inside the lock
                for n, d in missing:
                    if n not in have:
                        c.execute(f"ALTER TABLE sales ADD COLUMN {n} {d}")
        self.conn.execute("CREATE INDEX IF NOT EXISTS ix_sales_customer ON sales(customer_id)")

    def _ensure_views(self):
        """(Re)create each view ONLY if missing/different, and atomically (another connection, e.g. the Excel
        thread, must never see a moment without the view)."""
        def norm(s):
            return " ".join((s or "").split())

        def current(conn, name):
            r = conn.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name=?", (name,)).fetchone()
            return norm(r[0]) if r else None
        for name, sql in VIEWS.items():
            if current(self.conn, name) == norm(sql):
                continue
            with self.tx() as c:
                if current(c, name) != norm(sql):
                    c.execute(f"DROP VIEW IF EXISTS {name}")
                    c.execute(sql)

    def _migrate(self):
        """Idempotent upgrades. Never deletes or rewrites existing business data."""
        if self.get_setting("adj_migrated", "0") == "1":
            return
        with self.tx() as c:
            # copy pre-upgrade manual stock adjustments into the unified change log (old table is kept as-is)
            c.execute("INSERT INTO change_log(change_date,kind,product_id,variant_id,product_name,sku,color,size,"
                      "old_value,new_value,reason) "
                      "SELECT a.adj_date,'qty',p.id,v.id,p.name,p.sku,v.color,v.size,a.old_qty,a.new_qty,a.reason "
                      "FROM stock_adjustments a JOIN variants v ON v.id=a.variant_id "
                      "JOIN products p ON p.id=v.product_id ORDER BY a.id")
            c.execute("UPDATE settings SET value='1' WHERE key='adj_migrated'")

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def q1(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def integrity_ok(self):
        return self.q1("PRAGMA integrity_check")[0] == "ok"

    # ------------------------------------------------------------ settings
    def get_setting(self, key, default=""):
        r = self.q1("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set_setting(self, key, value):
        self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    @property
    def symbol(self):
        return self.get_setting("currency_symbol", "ج.م")

    # ------------------------------------------------------------ products
    def _next_sku(self, c):
        n = int(c.execute("SELECT value FROM settings WHERE key='sku_seq'").fetchone()[0]) + 1
        c.execute("UPDATE settings SET value=? WHERE key='sku_seq'", (str(n),))
        return f"VLR-{n:04d}"

    @staticmethod
    def _clean_product(d):
        name = (d.get("name") or "").strip()
        if not name:
            raise ValidationError("اسم المنتج مطلوب")
        price = float(d.get("retail_price") or 0)
        if price < 0:
            raise ValidationError("سعر البيع لا يمكن أن يكون سالباً")
        low = int(d.get("low_stock") if d.get("low_stock") is not None else 3)
        if low < 0:
            raise ValidationError("حد التنبيه لا يمكن أن يكون سالباً")
        return dict(name=name, category=(d.get("category") or "").strip(),
                    fabric=(d.get("fabric") or "").strip(), retail_price=r2(price),
                    low_stock=low, notes=(d.get("notes") or "").strip(),
                    image_path=(d.get("image_path") or "").strip())

    @staticmethod
    def _clean_variant(v):
        color = (v.get("color") or "").strip()
        size = (v.get("size") or "").strip()
        if not color or not size:
            raise ValidationError("اللون والمقاس مطلوبان لكل صنف")
        qty = int(v.get("qty") or 0)
        cost = float(v.get("cost") or 0)
        if qty < 0:
            raise ValidationError("الكمية لا يمكن أن تكون سالبة")
        if cost < 0:
            raise ValidationError("التكلفة لا يمكن أن تكون سالبة")
        return color, size, qty, cost

    def add_product(self, data, variants=()):
        p = self._clean_product(data)
        seen = set()
        cleaned = []
        for v in variants:
            color, size, qty, cost = self._clean_variant(v)
            if (color, size) in seen:
                raise ValidationError(f"الصنف ({color} / {size}) مكرر")
            seen.add((color, size))
            cleaned.append((color, size, qty, cost))
        with self.tx() as c:
            sku = self._next_sku(c)
            cur = c.execute(
                "INSERT INTO products(name,sku,category,fabric,retail_price,low_stock,notes,image_path,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (p["name"], sku, p["category"], p["fabric"], p["retail_price"], p["low_stock"],
                 p["notes"], p["image_path"], now_str()))
            pid = cur.lastrowid
            batch = None
            for color, size, qty, cost in cleaned:
                vid = self._variant_id(c, pid, color, size)
                if qty > 0:
                    batch = batch or self._new_batch(c)
                    self._apply_purchase(c, batch, pid, vid, qty, cost, today_str(), "رصيد افتتاحي")
        return pid

    def update_product(self, pid, data):
        p = self._clean_product(data)
        with self.tx() as c:
            cur = c.execute("SELECT name, sku, retail_price FROM products WHERE id=?", (pid,)).fetchone()
            if cur is None:
                raise ValidationError("المنتج غير موجود")
            if abs(cur["retail_price"] - p["retail_price"]) > 1e-9:
                self._log_change(c, "price", pid, None, cur["name"], cur["sku"], "", "",
                                 cur["retail_price"], p["retail_price"], "تعديل من شاشة المنتجات")
            c.execute("UPDATE products SET name=?,category=?,fabric=?,retail_price=?,low_stock=?,"
                      "notes=?,image_path=? WHERE id=?",
                      (p["name"], p["category"], p["fabric"], p["retail_price"], p["low_stock"],
                       p["notes"], p["image_path"], pid))

    def archive_product(self, pid):
        """'Delete': hides the product but keeps all history intact."""
        with self.tx() as c:
            c.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
            c.execute("UPDATE variants SET active=0 WHERE product_id=?", (pid,))

    def hide_variant(self, vid):
        v = self.q1("SELECT qty FROM variants WHERE id=?", (vid,))
        if v is None:
            raise ValidationError("الصنف غير موجود")
        if v["qty"] > 0:
            raise ValidationError("لا يمكن حذف صنف له رصيد في المخزون. عدّل الكمية إلى صفر أولاً")
        self.conn.execute("UPDATE variants SET active=0 WHERE id=?", (vid,))

    def get_product(self, pid):
        return self.q1("SELECT * FROM products WHERE id=?", (pid,))

    def list_products(self, search=""):
        like = f"%{search.strip()}%"
        return self.q(
            "SELECT p.*, COALESCE(SUM(CASE WHEN v.active=1 THEN v.qty END),0) AS total_qty,"
            " COUNT(CASE WHEN v.active=1 THEN 1 END) AS n_variants"
            " FROM products p LEFT JOIN variants v ON v.product_id=p.id"
            " WHERE p.active=1 AND (p.name LIKE ? OR p.sku LIKE ? OR p.category LIKE ?)"
            " GROUP BY p.id ORDER BY p.name", (like, like, like))

    def product_variants(self, pid):
        return self.q("SELECT * FROM variants WHERE product_id=? AND active=1 ORDER BY color,size", (pid,))

    def _variant_id(self, c, pid, color, size):
        r = c.execute("SELECT id FROM variants WHERE product_id=? AND color=? AND size=?",
                      (pid, color, size)).fetchone()
        if r:
            c.execute("UPDATE variants SET active=1 WHERE id=?", (r[0],))
            return r[0]
        return c.execute("INSERT INTO variants(product_id,color,size) VALUES(?,?,?)",
                         (pid, color, size)).lastrowid

    def add_variants(self, pid, variants):
        """Add colour/size combos (optionally with opening stock and cost)."""
        cleaned = [self._clean_variant(v) for v in variants]
        with self.tx() as c:
            batch = None
            for color, size, qty, cost in cleaned:
                vid = self._variant_id(c, pid, color, size)
                if qty > 0:
                    batch = batch or self._new_batch(c)
                    self._apply_purchase(c, batch, pid, vid, qty, cost, today_str(), "رصيد افتتاحي")

    def list_variants(self, search="", category="", color="", size="", only_low=False):
        sql = ("SELECT v.id AS vid, p.id AS pid, p.name, p.sku, p.category, p.fabric, v.color, v.size,"
               " v.qty, v.avg_cost, ROUND(v.qty * v.avg_cost, 2) AS value, p.retail_price, p.low_stock FROM variants v"
               " JOIN products p ON p.id=v.product_id WHERE p.active=1 AND v.active=1")
        args = []
        if search.strip():
            sql += " AND (p.name LIKE ? OR p.sku LIKE ?)"
            args += [f"%{search.strip()}%"] * 2
        for col, val in (("p.category", category), ("v.color", color), ("v.size", size)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        if only_low:
            sql += " AND v.qty <= p.low_stock"
        sql += " ORDER BY p.name, v.color, v.size"
        return self.q(sql, args)

    def list_color_groups(self, search="", category="", color="", size="", only_low=False):
        """One row per (product, colour) with the total of all its sizes. Read-only view over `variants`.

        search matches product name / SKU / colour; size keeps the colours that have that size;
        only_low keeps the colours where at least one size is at or below the product's alert level.
        """
        sql = ("SELECT p.id AS pid, p.name, p.sku, p.category, p.fabric, v.color, p.retail_price, p.low_stock,"
               " SUM(v.qty) AS qty, COUNT(*) AS n_sizes, SUM(ROUND(v.qty * v.avg_cost, 2)) AS value,"
               " AVG(v.avg_cost) AS plain_avg_cost,"
               " SUM(CASE WHEN v.qty <= p.low_stock THEN 1 ELSE 0 END) AS n_low,"
               " SUM(CASE WHEN v.qty = 0 THEN 1 ELSE 0 END) AS n_zero"
               " FROM variants v JOIN products p ON p.id = v.product_id WHERE p.active = 1 AND v.active = 1")
        args, having = [], []
        s = search.strip()
        if s:
            sql += " AND (p.name LIKE ? OR p.sku LIKE ? OR v.color LIKE ?)"
            args += [f"%{s}%"] * 3
        if category:
            sql += " AND p.category = ?"; args.append(category)
        if color:
            sql += " AND v.color = ?"; args.append(color)
        sql += " GROUP BY p.id, v.color"
        if size:
            having.append("SUM(CASE WHEN v.size = ? THEN 1 ELSE 0 END) > 0"); args.append(size)
        if only_low:
            having.append("SUM(CASE WHEN v.qty <= p.low_stock THEN 1 ELSE 0 END) > 0")
        if having:
            sql += " HAVING " + " AND ".join(having)
        sql += " ORDER BY p.name, v.color"
        return self.q(sql, args)

    def color_sizes(self, pid, color):
        """The sizes (details) of one product colour, in natural size order."""
        rows = self.q("SELECT v.id AS vid, v.size, v.qty, v.avg_cost, ROUND(v.qty * v.avg_cost, 2) AS value, "
                      "p.name, p.retail_price, p.low_stock "
                      "FROM variants v JOIN products p ON p.id = v.product_id "
                      "WHERE v.product_id = ? AND v.color = ? AND v.active = 1 AND p.active = 1", (pid, color))
        order = {s: i for i, s in enumerate(SIZE_ORDER)}
        return sorted(rows, key=lambda r: (order.get(r["size"], 99), r["size"]))

    def stock_ledger(self):
        """Per colour/size balance rebuilt from the WHOLE history, each variant on its own:
            purchases (incl. opening stock) - pieces sold + pieces returned + manual quantity edits.
        Read-only. Reconciliation entries are excluded so a correction is never counted twice."""
        return self.q(
            "SELECT v.id AS vid, p.name, p.sku, v.color, v.size, v.qty AS stored,"
            " COALESCE((SELECT SUM(qty) FROM purchases WHERE variant_id=v.id),0)"
            " - COALESCE((SELECT SUM(qty) FROM sale_items WHERE variant_id=v.id),0)"
            " + COALESCE((SELECT SUM(returned_qty) FROM sale_items WHERE variant_id=v.id),0)"
            " + COALESCE((SELECT SUM(new_value-old_value) FROM change_log WHERE variant_id=v.id AND kind='qty'"
            "             AND reason<>?),0) AS ledger"
            " FROM variants v JOIN products p ON p.id=v.product_id WHERE v.active=1 AND p.active=1"
            " ORDER BY p.name, v.color, v.size", (RECON_REASON,))

    def stock_mismatches(self):
        return [r for r in self.stock_ledger() if r["stored"] != r["ledger"]]

    def apply_ledger(self):
        """Set the stored balance of the mismatching variants to the history-based balance (only `variants.qty`
        changes; invoices, purchases and returns are untouched; each fix is written to the change log).
        Returns (fixed_count, skipped) - a variant whose history would be negative is skipped, never forced."""
        fixed, skipped = 0, []
        with self.tx() as c:
            for r in self.stock_mismatches():
                if r["ledger"] < 0:
                    skipped.append(r)
                    continue
                v = c.execute("SELECT v.id, v.product_id, v.color, v.size, p.name, p.sku FROM variants v "
                              "JOIN products p ON p.id=v.product_id WHERE v.id=?", (r["vid"],)).fetchone()
                c.execute("UPDATE variants SET qty=? WHERE id=?", (r["ledger"], r["vid"]))
                self._log_change(c, "qty", v["product_id"], v["id"], v["name"], v["sku"], v["color"], v["size"],
                                 r["stored"], r["ledger"], RECON_REASON)
                fixed += 1
        return fixed, skipped

    def depleted_sizes(self, pid=None, color=None):
        """Active colour/sizes with balance 0 and what they HAD before running out, from the whole history.

        was      = pieces that entered stock in the last stock cycle (purchases + manual increases since the size was
                   last restocked from empty). Sales, returns and manual decreases are replayed in time order, so a
                   returned piece is not counted as new stock and several purchases before the sell-out add up.
                   None if no stock entry was ever recorded for it.
        total_in = everything that ever entered stock for this size (purchases + manual increases).
        Read-only: nothing in the history is touched."""
        sql = ("SELECT v.id AS vid, p.id AS pid, p.name, p.sku, v.color, v.size FROM variants v JOIN products p "
               "ON p.id=v.product_id WHERE v.active=1 AND p.active=1 AND v.qty=0")
        args = []
        if pid is not None:
            sql += " AND p.id=?"; args.append(pid)
        if color is not None:
            sql += " AND v.color=?"; args.append(color)
        rows = self.q(sql + " ORDER BY p.name, v.color, v.size", args)
        if not rows:
            return []
        ev = {r["vid"]: [] for r in rows}                       # vid -> [(time, order, id, kind, amount)]
        ids = list(ev)
        for i in range(0, len(ids), 400):
            part = ids[i:i + 400]
            marks = ",".join("?" * len(part))
            for r in self.q(f"SELECT variant_id v, created_at t, id, qty FROM purchases WHERE variant_id IN ({marks})", part):
                ev[r["v"]].append((r["t"], 0, r["id"], "in", r["qty"]))
            for r in self.q(f"SELECT si.variant_id v, s.sale_date t, si.id, si.qty FROM sale_items si "
                            f"JOIN sales s ON s.id=si.sale_id WHERE si.variant_id IN ({marks})", part):
                ev[r["v"]].append((r["t"], 1, r["id"], "sale", r["qty"]))
            for r in self.q(f"SELECT si.variant_id v, r.return_date t, r.id, r.qty FROM returns r "
                            f"JOIN sale_items si ON si.id=r.sale_item_id WHERE si.variant_id IN ({marks})", part):
                ev[r["v"]].append((r["t"], 2, r["id"], "ret", r["qty"]))
            for r in self.q(f"SELECT variant_id v, change_date t, id, new_value-old_value d FROM change_log "
                            f"WHERE kind='qty' AND reason<>? AND variant_id IN ({marks})", [RECON_REASON] + part):
                ev[r["v"]].append((r["t"], 3, r["id"], "in" if r["d"] > 0 else "out", abs(r["d"])))
        out = []
        for r in rows:
            balance = cycle = total_in = 0
            for _, _, _, kind, amount in sorted(ev[r["vid"]]):
                if kind == "in":
                    if balance <= 0:                            # restocked from empty -> a new cycle starts
                        cycle = 0
                    cycle += amount; total_in += amount; balance += amount
                elif kind == "ret":
                    balance += amount
                else:                                           # sale / manual decrease
                    balance -= amount
            out.append({"vid": r["vid"], "pid": r["pid"], "name": r["name"], "sku": r["sku"], "color": r["color"],
                        "size": r["size"], "was": cycle or None, "total_in": total_in})
        return out

    def stock_value(self, pid=None, color=None):
        """CURRENT inventory value at cost. THE one rule used by every screen and report:

            value of a size   = ROUND(qty x avg_cost, 2)        (what is on the shelf now)
            value of a colour = sum of its sizes' values
            total             = sum of all colours' values

        It goes down when stock goes down (sales, manual reduction, deleting an item/colour) and follows
        any change of unit cost. It is NOT the same as 'purchases' (money spent), which only accumulates.
        """
        sql = ("SELECT COALESCE(SUM(ROUND(v.qty * v.avg_cost, 2)), 0) FROM variants v "
               "JOIN products p ON p.id = v.product_id WHERE p.active = 1 AND v.active = 1")
        args = []
        if pid is not None:
            sql += " AND p.id = ?"; args.append(pid)
        if color is not None:
            sql += " AND v.color = ?"; args.append(color)
        return r2(self.q1(sql, args)[0])

    def distinct_values(self, what):
        col = {"category": "category", "fabric": "fabric"}.get(what)
        if col:
            rows = self.q(f"SELECT DISTINCT {col} FROM products WHERE active=1 AND {col}<>'' ORDER BY 1")
        else:
            rows = self.q(f"SELECT DISTINCT {what} FROM variants WHERE active=1 ORDER BY 1")
        return [r[0] for r in rows]

    def low_stock(self):
        return self.list_variants(only_low=True)

    # ----------------------------------------------------------- purchases
    def _apply_purchase(self, c, batch, pid, vid, qty, cost, date, supplier):
        v = c.execute("SELECT * FROM variants WHERE id=?", (vid,)).fetchone()
        p = c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        new_qty = v["qty"] + qty
        new_avg = round((v["qty"] * v["avg_cost"] + qty * cost) / new_qty, LOW)
        c.execute("UPDATE variants SET qty=?, avg_cost=? WHERE id=?", (new_qty, new_avg, vid))
        c.execute("INSERT INTO purchases(batch_id,purchase_date,supplier,product_id,variant_id,product_name,"
                  "sku,category,fabric,color,size,qty,unit_cost,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (batch, date, supplier, pid, vid, p["name"], p["sku"], p["category"], p["fabric"],
                   v["color"], v["size"], qty, r2(cost), now_str()))

    def add_purchase(self, lines, date=None, supplier="", source=None, fund_id=None):
        """lines: [{product_id,color,size,qty,cost}] -> increases stock atomically."""
        if not lines:
            raise ValidationError("لا توجد أصناف في المشتريات")
        date = date or today_str()
        prepared = []
        for ln in lines:
            color, size, qty, cost = self._clean_variant(ln)
            if qty <= 0:
                raise ValidationError("كمية الشراء يجب أن تكون أكبر من صفر")
            p = self.get_product(ln["product_id"])
            if p is None or not p["active"]:
                raise ValidationError("المنتج غير موجود")
            prepared.append((p["id"], color, size, qty, cost))
        with self.tx() as c:
            batch = self._new_batch(c)
            for pid, color, size, qty, cost in prepared:
                vid = self._variant_id(c, pid, color, size)
                self._apply_purchase(c, batch, pid, vid, qty, cost, date, supplier.strip())
            if source is not None:
                self._fund_purchase(c, batch, date, source, fund_id)
        return batch

    def purchase_history(self, search="", d1=None, d2=None, limit=1000):
        sql = "SELECT * FROM purchases WHERE 1=1"
        args = []
        if search.strip():
            sql += " AND (product_name LIKE ? OR sku LIKE ? OR supplier LIKE ?)"
            args += [f"%{search.strip()}%"] * 3
        if d1:
            sql += " AND purchase_date>=?"; args.append(d1)
        if d2:
            sql += " AND purchase_date<=?"; args.append(d2)
        sql += " ORDER BY purchase_date DESC, id DESC LIMIT ?"
        return self.q(sql, args + [limit])

    # --------------------------------------------------------------- sales
    def create_sale(self, items, discount=0.0, extra_expense=0.0, customer_name="",
                    customer_phone="", note="", when=None, customer_id=None, paid=None, payment_method=""):
        """items: [{variant_id, qty, price}] -> sale id. All-or-nothing.

        customer_id: optional registered customer (name/phone/address are also frozen into the invoice).
        paid: amount received now (None = paid in full). A remaining balance is only allowed for a registered
        customer. payment_method: free text from PAYMENT_METHODS (default 'نقدي' when something was paid)."""
        if not items:
            raise ValidationError("السلة فارغة")
        merged = {}
        for it in items:
            vid = int(it["variant_id"])
            qty = int(it["qty"])
            price = float(it["price"])
            if qty <= 0:
                raise ValidationError("الكمية يجب أن تكون أكبر من صفر")
            if price < 0:
                raise ValidationError("سعر البيع لا يمكن أن يكون سالباً")
            if vid in merged and abs(merged[vid][1] - price) > 1e-9:
                raise ValidationError("نفس الصنف مضاف بسعرين مختلفين في السلة")
            merged[vid] = (merged.get(vid, (0, price))[0] + qty, price)
        discount, extra_expense = r2(discount or 0), r2(extra_expense or 0)
        if discount < 0 or extra_expense < 0:
            raise ValidationError("الخصم والمصروفات لا يمكن أن تكون سالبة")
        with self.tx() as c:
            rows = []
            for vid, (qty, price) in merged.items():
                v = c.execute("SELECT v.*, p.name, p.sku, p.category, p.fabric, p.active AS p_active "
                              "FROM variants v JOIN products p ON p.id=v.product_id WHERE v.id=?",
                              (vid,)).fetchone()
                if v is None or not v["active"] or not v["p_active"]:
                    raise ValidationError("أحد الأصناف لم يعد متاحاً")
                if qty > v["qty"]:
                    raise ValidationError(f"الكمية المتاحة من «{v['name']}» ({v['color']} / {v['size']}) "
                                          f"هي {v['qty']} فقط")
                rows.append((v, qty, price))
            subtotal = r2(sum(q * p for _, q, p in rows))
            if discount > subtotal + 1e-9:
                raise ValidationError("الخصم أكبر من إجمالي الفاتورة")
            total = r2(subtotal - discount)
            paid_now = total if paid is None else r2(paid)
            if paid_now < 0:
                raise ValidationError("المبلغ المدفوع لا يمكن أن يكون سالباً")
            if paid_now > total + 0.005:
                raise ValidationError(f"المبلغ المدفوع أكبر من إجمالي الفاتورة ({total:,.2f})")
            snapshot = ""
            if customer_id is not None:
                cu = c.execute("SELECT * FROM customers WHERE id=?", (int(customer_id),)).fetchone()
                if cu is None:
                    raise ValidationError("العميل غير موجود")
                customer_name, customer_phone = cu["name"], cu["phone"]
                snapshot = json.dumps({k: cu[k] for k in ("name", "phone", "phone2", "kind", "governorate", "city",
                                                           "area", "address", "delivery_note")}, ensure_ascii=False)
            elif paid_now < total - 0.005:
                raise ValidationError("لا يمكن ترك مبلغ متبقٍ على عميل غير مسجل. اختر عميلاً أو ادفع كامل المبلغ")
            method = (payment_method or "").strip() or ("نقدي" if paid_now > 0 else "")
            sid = c.execute("INSERT INTO sales(sale_date,customer_name,customer_phone,note,discount,extra_expense,"
                            "customer_id,paid_amount,payment_method,customer_snapshot) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (when or now_str(), (customer_name or "").strip(), (customer_phone or "").strip(),
                             (note or "").strip(), discount, extra_expense,
                             int(customer_id) if customer_id is not None else None, paid_now, method,
                             snapshot)).lastrowid
            left_d, left_e = discount, extra_expense
            for i, (v, qty, price) in enumerate(rows):
                share = (qty * price / subtotal) if subtotal > 0 else 1 / len(rows)
                if i == len(rows) - 1:
                    d_i, e_i = r2(left_d), r2(left_e)
                else:
                    d_i, e_i = r2(discount * share), r2(extra_expense * share)
                    left_d -= d_i; left_e -= e_i
                c.execute("INSERT INTO sale_items(sale_id,product_id,variant_id,product_name,sku,category,fabric,"
                          "color,size,qty,unit_price,unit_cost,discount,expense) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (sid, v["product_id"], v["id"], v["name"], v["sku"], v["category"], v["fabric"],
                           v["color"], v["size"], qty, r2(price), v["avg_cost"], d_i, e_i))
                c.execute("UPDATE variants SET qty=qty-? WHERE id=?", (qty, v["id"]))
        return sid

    def sales_history(self, search="", d1=None, d2=None, limit=1000, customer_id=None):
        sql = ("SELECT s.id, s.sale_date, s.customer_name, s.customer_phone, s.customer_id,"
               " s.discount AS header_discount, s.payment_method,"
               " SUM(l.qty) AS qty, SUM(l.eff_qty) AS eff_qty, SUM(l.revenue) AS revenue,"
               " SUM(l.eff_discount) AS discount, SUM(l.net) AS net, SUM(l.returned_qty) AS returned,"
               " i.payable, i.paid, i.due"
               " FROM sales s JOIN v_lines l ON l.sale_id=s.id JOIN v_invoices i ON i.sale_id=s.id WHERE 1=1")
        args = []
        if customer_id is not None:
            sql += " AND s.customer_id=?"; args.append(int(customer_id))
        if d1:
            sql += " AND substr(s.sale_date,1,10)>=?"; args.append(d1)
        if d2:
            sql += " AND substr(s.sale_date,1,10)<=?"; args.append(d2)
        s = search.strip()
        if s:
            digits = "".join(ch for ch in s if ch.isdigit())
            sql += (" AND (s.customer_name LIKE ? OR s.customer_phone LIKE ? OR s.id=? OR EXISTS ("
                    "SELECT 1 FROM sale_items x WHERE x.sale_id=s.id AND (x.product_name LIKE ? OR x.sku LIKE ?)))")
            args += [f"%{s}%", f"%{s}%", int(digits) if digits else -1, f"%{s}%", f"%{s}%"]
        sql += " GROUP BY s.id ORDER BY s.id DESC LIMIT ?"
        return self.q(sql, args + [limit])

    def sale_lines(self, sale_id):
        return self.q("SELECT * FROM v_lines WHERE sale_id=? ORDER BY line_id", (sale_id,))

    def get_sale(self, sale_id):
        return self.q1("SELECT * FROM sales WHERE id=?", (sale_id,))

    def return_item(self, sale_item_id, qty, reason="", when=None):
        """Return pieces of a sold line: restores stock, reverses revenue/cost/discount."""
        qty = int(qty)
        with self.tx() as c:
            it = c.execute("SELECT * FROM sale_items WHERE id=?", (sale_item_id,)).fetchone()
            if it is None:
                raise ValidationError("بند البيع غير موجود")
            avail = it["qty"] - it["returned_qty"]
            if qty <= 0 or qty > avail:
                raise ValidationError(f"الكمية المرتجعة يجب أن تكون بين 1 و {avail}")
            if qty == avail:
                d_rev = r2(it["discount"] - it["returned_discount"])
            else:
                d_rev = r2(it["discount"] * qty / it["qty"])
            refund = r2(qty * it["unit_price"] - d_rev)
            c.execute("UPDATE sale_items SET returned_qty=returned_qty+?, returned_discount=returned_discount+? "
                      "WHERE id=?", (qty, d_rev, sale_item_id))
            c.execute("INSERT INTO returns(sale_item_id,return_date,qty,refund_amount,reason) VALUES(?,?,?,?,?)",
                      (sale_item_id, when or now_str(), qty, refund, reason.strip()))
            v = c.execute("SELECT * FROM variants WHERE id=?", (it["variant_id"],)).fetchone()
            new_qty = v["qty"] + qty
            new_avg = round((v["qty"] * v["avg_cost"] + qty * it["unit_cost"]) / new_qty, LOW)
            c.execute("UPDATE variants SET qty=?, avg_cost=?, active=1 WHERE id=?",
                      (new_qty, new_avg, v["id"]))
        return refund

    # ------------------------------------------------- manual edits (audited)
    def _log_change(self, c, kind, pid, vid, name, sku, color, size, old, new, reason):
        c.execute("INSERT INTO change_log(change_date,kind,product_id,variant_id,product_name,sku,color,size,"
                  "old_value,new_value,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (now_str(), kind, pid, vid, name, sku, color, size, old, new, (reason or "").strip()))

    def edit_variant(self, variant_id, new_qty=None, new_cost=None, new_price=None, reason=""):
        """Manual correction of stock quantity, unit cost and/or selling price, all in ONE transaction.

        * It is NOT a purchase: nothing is written to `purchases`.
        * Old sales keep their own snapshot of price and cost, so past profits never change.
        * new_cost sets this variant's current average cost (affects only future sales; the
          weighted-average formula used by purchases is untouched).
        * new_price is the product's selling price (shared by all its colours/sizes).
        Returns the list of kinds actually changed.
        """
        if new_qty is not None:
            new_qty = int(new_qty)
            if new_qty < 0:
                raise ValidationError("الكمية لا يمكن أن تكون سالبة")
        if new_cost is not None:
            new_cost = round(float(new_cost), LOW)
            if new_cost < 0:
                raise ValidationError("التكلفة لا يمكن أن تكون سالبة")
        if new_price is not None:
            new_price = r2(new_price)
            if new_price < 0:
                raise ValidationError("سعر البيع لا يمكن أن يكون سالباً")
        with self.tx() as c:
            v = c.execute("SELECT v.*, p.name, p.sku, p.retail_price FROM variants v "
                          "JOIN products p ON p.id=v.product_id WHERE v.id=?", (variant_id,)).fetchone()
            if v is None:
                raise ValidationError("الصنف غير موجود")
            changed = []
            if new_qty is not None and new_qty != v["qty"]:
                c.execute("UPDATE variants SET qty=? WHERE id=?", (new_qty, variant_id))
                self._log_change(c, "qty", v["product_id"], variant_id, v["name"], v["sku"], v["color"],
                                 v["size"], v["qty"], new_qty, reason)
                changed.append("qty")
            if new_cost is not None and abs(new_cost - v["avg_cost"]) > 5e-5:
                c.execute("UPDATE variants SET avg_cost=? WHERE id=?", (new_cost, variant_id))
                self._log_change(c, "cost", v["product_id"], variant_id, v["name"], v["sku"], v["color"],
                                 v["size"], v["avg_cost"], new_cost, reason)
                changed.append("cost")
            if new_price is not None and abs(new_price - v["retail_price"]) > 0.005:
                c.execute("UPDATE products SET retail_price=? WHERE id=?", (new_price, v["product_id"]))
                self._log_change(c, "price", v["product_id"], None, v["name"], v["sku"], "", "",
                                 v["retail_price"], new_price, reason)
                changed.append("price")
            if not changed:
                raise ValidationError("لم تغيّر أي قيمة")
        return changed

    def adjust_stock(self, variant_id, new_qty, reason=""):
        """Kept for compatibility: quantity-only manual edit."""
        return self.edit_variant(variant_id, new_qty=new_qty, reason=reason)

    def change_history(self, kind=None, limit=500):
        sql = "SELECT * FROM change_log"
        args = []
        if kind:
            sql += " WHERE kind=?"; args.append(kind)
        return self.q(sql + " ORDER BY id DESC LIMIT ?", args + [limit])

    # ------------------------------------------------------- full-size-run helpers
    def full_set_sizes(self, pid):
        """Sizes offered by 'ثري كامل': the product's known sizes (any colour), else a standard run."""
        sizes = [r[0] for r in self.q("SELECT DISTINCT size FROM variants WHERE product_id=? AND active=1", (pid,))]
        if not sizes:
            return list(DEFAULT_FULL_SET)
        order = {s: i for i, s in enumerate(SIZE_ORDER)}
        return sorted(sizes, key=lambda s: (order.get(s, 99), s))

    # ------------------------------------------------------------- reports
    def summary(self, d1="0000-01-01", d2="9999-12-31"):
        r = self.q1("SELECT COALESCE(SUM(revenue),0) revenue, COALESCE(SUM(eff_discount),0) discount,"
                    " COALESCE(SUM(cogs),0) cogs, COALESCE(SUM(expense),0) expense,"
                    " COALESCE(SUM(gross),0) gross, COALESCE(SUM(net),0) net,"
                    " COALESCE(SUM(eff_qty),0) items, COUNT(DISTINCT sale_id) n_sales"
                    " FROM v_lines WHERE day BETWEEN ? AND ?", (d1, d2))
        out = {k: r[k] for k in r.keys()}
        out["purchases"] = self.q1("SELECT COALESCE(SUM(qty*unit_cost),0) FROM purchases "
                                   "WHERE purchase_date BETWEEN ? AND ?", (d1, d2))[0]
        opening = self.q1("SELECT COALESCE(SUM(qty*unit_cost),0) FROM purchases WHERE supplier=? "
                          "AND purchase_date BETWEEN ? AND ? AND batch_id NOT IN (SELECT batch_id FROM purchase_invoices)",
                          (OPENING, d1, d2))[0]
        out["paid_purchases"] = r2(out["purchases"] - opening)          # goods bought, without opening stock
        out["collected"] = out["revenue"] - out["discount"]
        out["general_expenses"] = r2(self.q1("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE deleted_at IS NULL "
                                             "AND exp_date BETWEEN ? AND ?", (d1, d2))[0])
        out["net_final"] = r2(out["net"] - out["general_expenses"])
        out["owner_funds"] = r2(self.q1("SELECT COALESCE(SUM(amount),0) FROM owner_funds WHERE deleted_at IS NULL "
                                        "AND fund_date BETWEEN ? AND ?", (d1, d2))[0])
        out["avg_profit_per_item"] = (out["net"] / out["items"]) if out["items"] else 0.0
        # --- period figures kept apart on purpose (all dated by the INVOICE date, so a return reverses
        #     the original sale inside its own period and old periods never silently move twice) ---
        o = self.q1("SELECT COALESCE(SUM(si.qty*si.unit_price),0) g, COALESCE(SUM(si.discount),0) d,"
                    " COALESCE(SUM(si.returned_qty*si.unit_price - si.returned_discount),0) r "
                    "FROM sale_items si JOIN sales s ON s.id=si.sale_id "
                    "WHERE substr(s.sale_date,1,10) BETWEEN ? AND ?", (d1, d2))
        out["orig_sales"], out["orig_discount"], out["returns_value"] = o["g"], o["d"], o["r"]
        out["net_sales"] = out["collected"]          # = orig_sales - orig_discount - returns_value
        out["n_invoices"] = self.q1("SELECT COUNT(*) FROM (SELECT sale_id FROM v_lines WHERE day BETWEEN ? AND ? "
                                    "GROUP BY sale_id HAVING SUM(eff_qty) > 0)", (d1, d2))[0]
        out["returns_count"] = self.q1("SELECT COUNT(DISTINCT si.sale_id || '|' || r.return_date) FROM returns r "
                                       "JOIN sale_items si ON si.id=r.sale_item_id "
                                       "WHERE substr(r.return_date,1,10) BETWEEN ? AND ?", (d1, d2))[0]
        for k in ("revenue", "discount", "cogs", "expense", "gross", "net", "purchases", "collected",
                  "avg_profit_per_item", "orig_sales", "orig_discount", "returns_value", "net_sales"):
            out[k] = r2(out[k])
        return out

    def _group(self, col, d1, d2, order="net DESC"):
        return self.q(f"SELECT {col} AS k, SUM(eff_qty) qty, SUM(revenue) revenue, SUM(eff_discount) discount,"
                      f" SUM(cogs) cogs, SUM(expense) expense, SUM(gross) gross, SUM(net) net"
                      f" FROM v_lines WHERE day BETWEEN ? AND ? GROUP BY {col} ORDER BY {order}", (d1, d2))

    def profit_by_product(self, d1="0000-01-01", d2="9999-12-31"):
        return self._group("product_name", d1, d2)

    def profit_by_category(self, d1="0000-01-01", d2="9999-12-31"):
        return self._group("CASE WHEN category='' THEN 'بدون فئة' ELSE category END", d1, d2)

    def profit_by_date(self, d1="0000-01-01", d2="9999-12-31"):
        return self._group("day", d1, d2, "k DESC")

    def profit_by_month(self, d1="0000-01-01", d2="9999-12-31"):
        return self._group("month", d1, d2, "k DESC")

    def best_sellers(self, d1, d2, n=5):
        return self.q("SELECT product_name, SUM(eff_qty) qty, SUM(net) net FROM v_lines "
                      "WHERE day BETWEEN ? AND ? GROUP BY product_id HAVING SUM(eff_qty)>0 "
                      "ORDER BY qty DESC LIMIT ?", (d1, d2, n))

    def live_stats(self):
        """Numbers that describe NOW (independent of any period). Each comes straight from the tables."""
        base = " FROM variants v JOIN products p ON p.id=v.product_id WHERE p.active=1 AND v.active=1"
        one = lambda sql: self.q1(sql)[0]          # noqa: E731
        return {
            "stock_qty": one("SELECT COALESCE(SUM(v.qty),0)" + base),
            "stock_value": self.stock_value(),
            "products_total": one("SELECT COUNT(*) FROM products WHERE active=1"),
            "products_available": one("SELECT COUNT(*) FROM (SELECT p.id" + base + " GROUP BY p.id HAVING SUM(v.qty)>0)"),
            "colors_available": one("SELECT COUNT(*) FROM (SELECT p.id, v.color" + base +
                                    " GROUP BY p.id, v.color HAVING SUM(v.qty)>0)"),
            "sizes_available": one("SELECT COUNT(*)" + base + " AND v.qty>0"),
            "low_count": one("SELECT COUNT(*)" + base + " AND v.qty>0 AND v.qty<=p.low_stock"),
            "out_count": one("SELECT COUNT(*)" + base + " AND v.qty=0"),
            "customers_due": self.total_due(),
            "customers_with_due": one("SELECT COUNT(DISTINCT customer_id) FROM v_invoices "
                                      "WHERE due>0.004 AND customer_id IS NOT NULL"),
            "customers_count": one("SELECT COUNT(*) FROM customers"),
        }

    def sales_windows(self):
        """Net sales for today / last 7 days / this month (always shown, whatever period is selected)."""
        t = dt.date.today()
        spans = {"today": (t, t), "week": (t - dt.timedelta(days=6), t), "month": (t.replace(day=1), t)}
        return {k: self.summary(a.isoformat(), b.isoformat())["net_sales"] for k, (a, b) in spans.items()}

    def dashboard(self, d1, d2):
        live = self.live_stats()
        summ = self.summary(d1, d2)
        return {
            "live": live, "period": summ, "windows": self.sales_windows(),
            # legacy keys (kept so nothing that used them breaks)
            "n_products": live["products_total"], "stock_qty": live["stock_qty"], "stock_value": live["stock_value"],
            "sales_today": self.summary(today_str(), today_str())["n_invoices"], "summary": summ,
            "low": self.low_stock(), "recent": self.sales_history(limit=8), "best": self.best_sellers(d1, d2),
            "daily": list(reversed(self.profit_by_date(d1, d2)))[-14:],
        }

    # ------------------------------------------------------------ customers
    @staticmethod
    def _clean_customer(d):
        name = (d.get("name") or "").strip()
        if not name:
            raise ValidationError("اسم العميل مطلوب")
        try:
            norm = normalize_phone(d.get("phone", ""))
        except ValueError as e:
            raise ValidationError(str(e))
        kind = d.get("kind") or "local"
        if kind not in CUSTOMER_KINDS:
            raise ValidationError("نوع العميل غير صحيح")
        phone2 = (d.get("phone2") or "").strip()
        if phone2:
            try:
                normalize_phone(phone2)
            except ValueError:
                raise ValidationError("رقم الهاتف الإضافي غير صحيح")
        out = {"name": name, "phone": (d.get("phone") or "").strip(), "phone_norm": norm, "kind": kind,
               "phone2": phone2, "governorate": (d.get("governorate") or "").strip(),
               "city": (d.get("city") or "").strip(), "area": (d.get("area") or "").strip(),
               "address": (d.get("address") or "").strip(), "delivery_note": (d.get("delivery_note") or "").strip(),
               "notes": (d.get("notes") or "").strip()}
        if kind == "shipping":
            for key, label in (("governorate", "المحافظة"), ("city", "المدينة أو المركز"),
                               ("address", "العنوان بالتفصيل")):
                if not out[key]:
                    raise ValidationError(f"{label} مطلوبة لعميل الشحن")
        return out

    def find_customer_by_phone(self, phone):
        try:
            norm = normalize_phone(phone)
        except ValueError:
            return None
        return self.q1("SELECT * FROM customers WHERE phone_norm=?", (norm,))

    def _insert_customer(self, conn, c):
        dup = conn.execute("SELECT name FROM customers WHERE phone_norm=?", (c["phone_norm"],)).fetchone()
        if dup:
            raise ValidationError(f"رقم الهاتف مسجل بالفعل للعميل «{dup['name']}». اختره من القائمة بدل إضافته مرة أخرى")
        cols = list(c) + ["created_at"]
        return conn.execute(f"INSERT INTO customers({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                            list(c.values()) + [now_str()]).lastrowid

    def add_customer(self, data):
        c = self._clean_customer(data)
        with self.tx() as conn:
            return self._insert_customer(conn, c)

    def link_invoices_customer(self, sale_ids, customer_id=None, new_customer=None):
        """Attach (or change) the CUSTOMER of existing invoices, all-or-nothing.

        Touches only sales.customer_id / customer_name / customer_phone / customer_snapshot. Items, prices, totals,
        stock, dates, payments and returns are never written. A legacy invoice (paid_amount NULL) keeps counting as
        paid in full, so it enters the customer's purchases and payments with nothing remaining.
        Pass customer_id (registered customer) OR new_customer (dict, same fields as add_customer)."""
        ids = sorted({int(x) for x in sale_ids})
        if not ids:
            raise ValidationError("اختر فاتورة واحدة على الأقل")
        if (customer_id is None) == (new_customer is None):
            raise ValidationError("اختر عميلاً مسجلاً أو أدخل بيانات عميل جديد")
        cleaned = self._clean_customer(new_customer) if new_customer is not None else None
        with self.tx() as c:
            marks = ",".join("?" * len(ids))
            if c.execute(f"SELECT COUNT(*) FROM sales WHERE id IN ({marks})", ids).fetchone()[0] != len(ids):
                raise ValidationError("إحدى الفواتير المحددة غير موجودة")
            cid = self._insert_customer(c, cleaned) if cleaned else int(customer_id)
            cu = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
            if cu is None:
                raise ValidationError("العميل غير موجود")
            snap = json.dumps({k: cu[k] for k in ("name", "phone", "phone2", "kind", "governorate", "city", "area",
                                                  "address", "delivery_note")}, ensure_ascii=False)
            c.execute(f"UPDATE sales SET customer_id=?, customer_name=?, customer_phone=?, customer_snapshot=? "
                      f"WHERE id IN ({marks})", [cid, cu["name"], cu["phone"], snap] + ids)
            return cid

    def update_customer(self, cid, data):
        """Edits the customer card only. Invoices already issued keep the data frozen at sale time."""
        c = self._clean_customer(data)
        with self.tx() as conn:
            if conn.execute("SELECT 1 FROM customers WHERE id=?", (cid,)).fetchone() is None:
                raise ValidationError("العميل غير موجود")
            dup = conn.execute("SELECT name FROM customers WHERE phone_norm=? AND id<>?",
                               (c["phone_norm"], cid)).fetchone()
            if dup:
                raise ValidationError(f"رقم الهاتف مسجل بالفعل للعميل «{dup['name']}»")
            sets = ",".join(f"{k}=?" for k in c)
            conn.execute(f"UPDATE customers SET {sets} WHERE id=?", list(c.values()) + [cid])

    def get_customer(self, cid):
        return self.q1("SELECT * FROM customers WHERE id=?", (cid,))

    _CUSTOMER_AGG = ("SELECT c.*, COUNT(i.sale_id) AS n_invoices, COALESCE(SUM(i.payable),0) AS total_purchases,"
                     " COALESCE(SUM(MIN(i.paid, i.payable)),0) AS total_paid, COALESCE(SUM(i.due),0) AS total_due,"
                     " MAX(i.sale_date) AS last_purchase FROM customers c "
                     "LEFT JOIN v_invoices i ON i.customer_id=c.id")

    def list_customers(self, search="", kind=None):
        sql, args, where = self._CUSTOMER_AGG, [], []
        s = search.strip()
        if s:
            digits = "".join(ch for ch in s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")) if ch.isdigit())
            conds, a = ["c.name LIKE ?", "c.phone LIKE ?", "c.phone2 LIKE ?"], [f"%{s}%"] * 3
            if digits:
                conds.append("c.phone_norm LIKE ?"); a.append(f"%{digits}%")
            where.append("(" + " OR ".join(conds) + ")"); args += a
        if kind:
            where.append("c.kind=?"); args.append(kind)
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self.q(sql + " GROUP BY c.id ORDER BY c.name", args)

    def customer_summary(self, cid):
        return self.q1(self._CUSTOMER_AGG + " WHERE c.id=? GROUP BY c.id", (cid,))

    def customer_invoices(self, cid):
        return self.sales_history(customer_id=cid, limit=100000)

    def total_due(self):
        """Money customers still owe (sum of the remaining balance of every invoice, never negative)."""
        return r2(self.q1("SELECT COALESCE(SUM(due),0) FROM v_invoices")[0])

    def record_payment(self, sale_id, amount, method="", when=None, note=""):
        """A later payment against an invoice with a remaining balance. Returns the new remaining balance."""
        amount = r2(amount)
        if amount <= 0:
            raise ValidationError("المبلغ يجب أن يكون أكبر من صفر")
        with self.tx() as c:
            inv = c.execute("SELECT due FROM v_invoices WHERE sale_id=?", (sale_id,)).fetchone()
            if inv is None:
                raise ValidationError("الفاتورة غير موجودة")
            if inv["due"] <= 0.004:
                raise ValidationError("هذه الفاتورة مسددة بالكامل")
            if amount > inv["due"] + 0.005:
                raise ValidationError(f"المبلغ أكبر من المتبقي على الفاتورة ({inv['due']:,.2f})")
            c.execute("INSERT INTO payments(sale_id,pay_date,amount,method,note) VALUES(?,?,?,?,?)",
                      (sale_id, when or now_str(), amount, (method or "").strip() or "نقدي", (note or "").strip()))
            return r2(inv["due"] - amount)

    def invoice_payments(self, sale_id):
        return self.q("SELECT * FROM payments WHERE sale_id=? ORDER BY id", (sale_id,))

    # -------------------------------------------------------------- receipt
    def receipt_data(self, sale_id):
        """Everything a receipt needs. Customer data comes from the snapshot frozen at sale time."""
        sale = self.get_sale(sale_id)
        if sale is None:
            raise ValidationError("الفاتورة غير موجودة")
        lines = self.sale_lines(sale_id)
        inv = self.q1("SELECT * FROM v_invoices WHERE sale_id=?", (sale_id,))
        if sale["customer_snapshot"]:
            cust = json.loads(sale["customer_snapshot"])
        elif sale["customer_name"] or sale["customer_phone"]:
            cust = {"name": sale["customer_name"], "phone": sale["customer_phone"], "phone2": "", "kind": "",
                    "governorate": "", "city": "", "area": "", "address": "", "delivery_note": ""}
        else:
            cust = None
        return {"sale": sale, "lines": lines, "invoice": inv, "customer": cust,
                "payments": self.invoice_payments(sale_id),
                "store": self.get_setting("store_name", "VALOR"),
                "store_phone": self.get_setting("store_phone", ""), "store_address": self.get_setting("store_address", ""),
                "footer": self.get_setting("receipt_footer", ""),
                "symbol": self.symbol, "sale_no": fmt_sale_id(sale_id)}

    # --------------------------------------------------------------- backup
    def backup_to(self, dest):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        if tmp.exists():
            tmp.unlink()
        out = sqlite3.connect(tmp)
        try:
            self.conn.backup(out)
        finally:
            out.close()
        os.replace(tmp, dest)
        return dest

    def auto_backup(self, backup_dir, keep=30):
        backup_dir = Path(backup_dir)
        f = backup_dir / f"auto_{dt.date.today():%Y%m%d}.db"
        if not f.exists():
            self.backup_to(f)
        olds = sorted(backup_dir.glob("auto_*.db"))
        for old in olds[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
        return f

    def restore_from(self, src, backup_dir):
        """Replace the live database with a backup (a safety copy is taken first)."""
        src = Path(src)
        try:
            t = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
            names = {r[0] for r in t.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            ok = t.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            t.close()
        except sqlite3.Error:
            raise ValidationError("هذا الملف ليس نسخة احتياطية صالحة من VALOR")
        if not {"products", "variants", "sales", "sale_items", "purchases"} <= names or not ok:
            raise ValidationError("هذا الملف ليس نسخة احتياطية صالحة من VALOR")
        safety = Path(backup_dir) / f"before_restore_{dt.datetime.now():%Y%m%d_%H%M%S}.db"
        self.backup_to(safety)
        self.close()
        tmp = self.db_path.with_suffix(".restore.tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, self.db_path)
        for ext in ("-wal", "-shm", "-journal"):
            p = Path(str(self.db_path) + ext)
            if p.exists():
                p.unlink()
        self._open()
        return safety


def pre_upgrade_backup(db_path, backup_dir):
    """If the DB file is from an older version (no change_log / customers yet), copy it BEFORE it is upgraded."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    con = sqlite3.connect(db_path)
    try:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cols = {r[1] for r in con.execute("PRAGMA table_info(purchase_invoices)")}
    finally:
        con.close()
    if {"change_log", "customers", "payments", "expenses"} <= names and "owner_amount" in cols:
        return None
    Path(backup_dir).mkdir(parents=True, exist_ok=True)
    dest = Path(backup_dir) / f"before_upgrade_{dt.datetime.now():%Y%m%d_%H%M%S}.db"
    shutil.copyfile(db_path, dest)
    return dest
