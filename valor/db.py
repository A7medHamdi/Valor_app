"""VALOR core: SQLite schema + all business rules.

SQLite is the single source of truth. Every stock-changing operation runs in
one transaction, so a sale and its stock decrease succeed or fail together.
Sales/purchases keep *snapshots* of product data and cost, so editing a
product or price later never changes history.
"""
import datetime as dt
import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .arabic import fmt_sale_id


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

DEFAULT_SETTINGS = {
    "store_name": "VALOR",
    "currency_name": "جنيه مصري",
    "currency_symbol": "ج.م",
    "low_stock_default": "3",
    "sku_seq": "0",
    "excel_pending": "0",
    "adj_migrated": "0",
}

LOW = 8  # decimals kept for average cost (was 4: caused cent-level drift on big quantities)
SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "3XL", "فري سايز"]
DEFAULT_FULL_SET = ["S", "M", "L", "XL", "XXL"]


def r2(x):
    return round(float(x) + 1e-9, 2)


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return dt.date.today().strftime("%Y-%m-%d")


class Store:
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
        self.conn.executescript(SCHEMA)
        self._ensure_view()
        for k, v in DEFAULT_SETTINGS.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        self._migrate()

    def _ensure_view(self):
        """(Re)create v_lines ONLY if missing/different, and atomically. The old code dropped and recreated it on
        every connection, so another connection (e.g. the Excel thread) could see 'no such table: v_lines'."""
        def norm(s):
            return " ".join((s or "").split())

        def current(conn):
            r = conn.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='v_lines'").fetchone()
            return norm(r[0]) if r else None
        if current(self.conn) == norm(VIEW_SQL):
            return
        with self.tx() as c:
            if current(c) != norm(VIEW_SQL):
                c.execute("DROP VIEW IF EXISTS v_lines")
                c.execute(VIEW_SQL)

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
    def _new_batch(self, c):
        return (c.execute("SELECT COALESCE(MAX(batch_id),0)+1 FROM purchases").fetchone()[0])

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

    def add_purchase(self, lines, date=None, supplier=""):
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
                    customer_phone="", note="", when=None):
        """items: [{variant_id, qty, price}] -> sale id. All-or-nothing."""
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
            sid = c.execute("INSERT INTO sales(sale_date,customer_name,customer_phone,note,discount,extra_expense)"
                            " VALUES(?,?,?,?,?,?)",
                            (when or now_str(), customer_name.strip(), customer_phone.strip(), note.strip(),
                             discount, extra_expense)).lastrowid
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

    def sales_history(self, search="", d1=None, d2=None, limit=1000):
        sql = ("SELECT s.id, s.sale_date, s.customer_name, s.customer_phone, s.discount AS header_discount,"
               " SUM(l.qty) AS qty, SUM(l.eff_qty) AS eff_qty, SUM(l.revenue) AS revenue,"
               " SUM(l.eff_discount) AS discount, SUM(l.net) AS net, SUM(l.returned_qty) AS returned"
               " FROM sales s JOIN v_lines l ON l.sale_id=s.id WHERE 1=1")
        args = []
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
        out["collected"] = out["revenue"] - out["discount"]
        out["avg_profit_per_item"] = (out["net"] / out["items"]) if out["items"] else 0.0
        for k in ("revenue", "discount", "cogs", "expense", "gross", "net", "purchases", "collected",
                  "avg_profit_per_item"):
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

    def dashboard(self, d1, d2):
        return {
            "n_products": self.q1("SELECT COUNT(*) FROM products WHERE active=1")[0],
            "stock_qty": self.q1("SELECT COALESCE(SUM(v.qty),0) FROM variants v JOIN products p "
                                 "ON p.id=v.product_id WHERE v.active=1 AND p.active=1")[0],
            "stock_value": self.stock_value(),
            "sales_today": self.q1("SELECT COUNT(*) FROM sales WHERE substr(sale_date,1,10)=?", (today_str(),))[0],
            "summary": self.summary(d1, d2),
            "low": self.low_stock(),
            "recent": self.sales_history(limit=8),
            "best": self.best_sellers(d1, d2),
            "daily": list(reversed(self.profit_by_date(d1, d2)))[-14:],
        }

    # -------------------------------------------------------------- receipt
    def receipt_data(self, sale_id):
        sale = self.get_sale(sale_id)
        lines = self.sale_lines(sale_id)
        return {"sale": sale, "lines": lines, "store": self.get_setting("store_name", "VALOR"),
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
    """If the DB file is from an older version (no change_log yet), copy it BEFORE it is upgraded."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    con = sqlite3.connect(db_path)
    try:
        has = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='change_log'").fetchone()
    finally:
        con.close()
    if has:
        return None
    Path(backup_dir).mkdir(parents=True, exist_ok=True)
    dest = Path(backup_dir) / f"before_upgrade_{dt.datetime.now():%Y%m%d_%H%M%S}.db"
    shutil.copyfile(db_path, dest)
    return dest
