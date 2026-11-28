"""Paths. Business data lives OUTSIDE the install folder so that updating or
uninstalling the program never touches it."""
import os
import sys
from pathlib import Path


def resource_path(rel: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel
    return Path(__file__).resolve().parent.parent / rel


def data_dir() -> Path:
    override = os.environ.get("VALOR_DATA_DIR")
    if override:
        return Path(override)
    return Path.home() / "Documents" / "VALOR"


class Paths:
    def __init__(self, root=None):
        self.root = Path(root) if root else data_dir()
        self.db_dir = self.root / "قاعدة_البيانات"
        self.reports = self.root / "التقارير"
        self.backups = self.root / "النسخ_الاحتياطية"
        self.images = self.root / "صور_المنتجات"
        self.receipts = self.root / "الإيصالات"
        self.logs = self.root / "logs"
        self.db = self.db_dir / "valor.db"
        self.excel = self.reports / "VALOR_Sales_Report.xlsx"

    def ensure(self):
        for p in (self.db_dir, self.reports, self.backups, self.images, self.receipts, self.logs):
            p.mkdir(parents=True, exist_ok=True)
        return self
