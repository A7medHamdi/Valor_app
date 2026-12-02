# VALOR — Inventory & Sales Management (Arabic / RTL, Windows)

Python + CustomTkinter + SQLite + openpyxl. Offline. All UI text is Arabic.

## What is verified and what is NOT (read this)

| Item | Status |
|---|---|
| Database, weighted-average cost, sales/returns/adjustments, profit maths, no negative stock, atomic transactions | **Tested** (`python -m tests.test_core`) |
| Excel report (4 sheets, filters, RTL, date-range export, locked-file safety), backup/restore, persistence | **Tested** (same suite) |
| UI logic (every page builds, sale/purchase/return/product/settings flows) | **Tested with stub widgets** (`python -m tests.test_ui_logic`) |
| How the screens LOOK, Arabic shaping/RTL on a real Windows screen, fonts | **NOT tested** — needs a real Windows run |
| `VALOR.exe`, `VALOR_Setup.exe` | Built by the GitHub Actions workflow (below); installed and run on Windows by the owner for v1.0/v1.1. v1.2 must be rebuilt by the workflow |

## Get VALOR.exe and VALOR_Setup.exe without installing Python (recommended)
1. Create a free GitHub account, make a new **private** repository, upload all files of this project.
2. Open the **Actions** tab → **Build VALOR for Windows** → **Run workflow**.
3. After ~5 minutes download the artifact **VALOR-Windows**: it contains `VALOR_Setup.exe` and the `VALOR` folder.
   The workflow itself runs the tests, builds the exe, launches it for 8 seconds on Windows and checks that the database is created.
   If any step fails, no installer is produced.

## Or build on any Windows PC that has Python 3.12
Double-click `build_windows.bat` (installs build tools, runs tests, builds `dist\VALOR\VALOR.exe`; also `dist\VALOR_Setup.exe` if Inno Setup 6 is installed).
The store PC itself never needs Python.

## Data location (never inside the install folder)
`Documents\VALOR\` → `قاعدة_البيانات` (valor.db), `التقارير` (VALOR_Sales_Report.xlsx), `النسخ_الاحتياطية`, `صور_المنتجات`, `الإيصالات`, `logs`.
Uninstalling does not delete it. Daily automatic backup (last 30 kept).

## Design notes
* SQLite is the source of truth; every sale/return/purchase is one transaction.
* Excel is **rebuilt from the database** after each change (background thread, atomic replace). A locked/open file never loses a sale; it is retried on next sync.
* Sales/purchases store snapshots (name, SKU, price, cost): editing products or prices never changes history.
* Cost = weighted average per colour/size variant; returns re-enter stock at the original sale cost.
* "Delete product" archives it (history stays).
* Fonts: put Tajawal/Cairo `.ttf` files in `fonts/` before building; otherwise Segoe UI is used.

## v1.1 changes
* Audited manual edit of quantity / unit cost / selling price (Inventory page) with `change_log` (old/new value, date, reason). Not a purchase; old sales untouched (they keep their own price/cost snapshot).
* Purchases: "ثري كامل" (full size run per colour), per-size qty/cost, remove a size before saving, edit/delete lines, several colours/products per invoice.
* Database upgrades in place (new table only); a `before_upgrade_*.db` copy is made first. Weighted-average cost formula unchanged.

## v1.2 changes
* Inventory page lists ONE row per product+colour (total of its sizes); clicking it shows the sizes and quantities, and a size's quantity/cost/price can be edited from there.
* No database change and no data migration: grouping is a read-only query over the existing `variants` table (`Store.list_color_groups`, `Store.color_sizes`). Sales, purchases, "ثري كامل", dashboard and Excel are unchanged.

## v1.3 changes
* **Stock-cost fix.** One valuation rule everywhere (`Store.stock_value`): value of a size = ROUND(qty x avg_cost, 2); colour = sum of sizes; total = sum of colours. Method unchanged: weighted-average cost per colour/size.
* Root causes found: (1) the dashboard/report card "تكاليف المشتريات" is cumulative purchases (never decreases) and there was no prominent stock-value card; (2) the edit dialog re-sent rounded display values (`{:g}`) so a quantity-only edit silently changed cost/price (and logged it); (3) `avg_cost` was rounded to 4 decimals, causing cent drift on large quantities (now 8).
* Redesign: unified design system (`valor/ui/widgets.py`), grouped sidebar, scrollable pages (no clipped content on 1366x768), better cards/tables, confirmation dialogs for edit/purchase/return/size delete.
* `tests/test_v13.py`: independent exact model vs the program (scenarios + 400 random operations).
* Optional `screenshots.yml` workflow + `tools/screenshot_pages.py`: real-Windows screenshots of every page (demo data, throwaway folder).
* No database schema change, no data migration. Existing data is read, never rewritten, on upgrade.

## v1.4 changes
* **Dashboard**: every number defined as either LIVE (stock qty/value, available products/colours/sizes, low/out alerts, customers' balances) or PERIOD (net sales, net profit, purchases, invoices, returns) with a period picker incl. custom range (`Store.live_stats`, `Store.summary`, `valor/periods.py`). No treasury balance: purchase/expense payments are not recorded.
* **Customers**: `customers` + `payments` tables, 4 additive `sales` columns (customer, paid, method, customer snapshot). Legacy invoices keep their rows untouched and count as paid in full. `pre_upgrade_backup` now also triggers for this upgrade.
* **Sales**: optional customer, paid/remaining/payment method, later payments, invoice keeps a frozen copy of customer data.
* **Receipts**: rendered as a 1-bit bitmap (58 mm = 384 px, 80 mm = 576 px) with built-in Arabic shaping/bidi (`valor/receipt_render.py`, fonts in `assets/fonts`, DejaVu licence included); preview, PDF (`save_pdf`) and Windows print dialog via ctypes (`valor/printing.py`).
* **Not verified off Windows**: the real print dialog / thermal printer, the look of the new screens, the EXE. The optional `screenshots.yml` workflow now also saves the 58/80 mm receipt images.

## v1.4.1
* `Store.link_invoices_customer` links old invoices to a registered/new customer (only customer columns are written); invoice screen in Sales History (multi-select).
* Dashboard "تحديث": `Store.stock_ledger / stock_mismatches / apply_ledger` rebuild each variant balance from purchases - sales + returns +/- manual edits and offer to correct differences (history untouched; corrections excluded from the ledger so nothing is counted twice).
* PNG export next to PDF (same bitmap); operating expenses shown apart from stock cost; history actions on their own row; sidebar fits 768 px screens.
