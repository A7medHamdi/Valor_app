"""Opening a second connection (the Excel sync thread does this after every sale) must never make the
main connection fail, e.g. with 'no such table: v_lines'."""
import tempfile
import threading
from pathlib import Path

from valor.db import Store


def run(rounds=40, queries=3000):
    s = Store(Path(tempfile.mkdtemp()) / "k.db")
    pid = s.add_product({"name": "x", "retail_price": 10}, [{"color": "a", "size": "M", "qty": 5, "cost": 3}])
    s.create_sale([{"variant_id": s.list_variants()[0]["vid"], "qty": 1, "price": 10}])
    errors, stop = [], threading.Event()

    def opener():
        try:
            for _ in range(rounds):
                Store(s.db_path).close()
        except Exception as e:                      # noqa: BLE001
            errors.append(("opener", repr(e)))
        finally:
            stop.set()

    th = threading.Thread(target=opener); th.start()
    n = 0
    while n < queries or not stop.is_set():
        try:
            s.summary(); s.sales_history()
        except Exception as e:                      # noqa: BLE001
            errors.append(("main", repr(e))); break
        n += 1
        if stop.is_set() and n >= queries:
            break
    th.join()
    assert not errors, errors[:3]
    print("concurrency test passed")


if __name__ == "__main__":
    run()
