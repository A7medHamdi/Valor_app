import logging
import sys
import tkinter as tk
from tkinter import messagebox

from valor.config import Paths
from valor.db import Store, pre_upgrade_backup


def main():
    paths = Paths().ensure()
    logging.basicConfig(filename=str(paths.logs / "valor.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    log = logging.getLogger("valor")
    try:
        pre_upgrade_backup(paths.db, paths.backups)
        store = Store(paths.db)
        if not store.integrity_ok():
            raise RuntimeError("فحص سلامة قاعدة البيانات فشل")
        store.auto_backup(paths.backups)
    except Exception as e:
        log.exception("startup failure")
        root = tk.Tk(); root.withdraw()
        messagebox.showerror("VALOR", f"تعذّر فتح قاعدة البيانات:\n{e}\n\nنسخك الاحتياطية في:\n{paths.backups}")
        return 1
    from valor.ui.app import ValorApp
    app = ValorApp(paths, store)
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
