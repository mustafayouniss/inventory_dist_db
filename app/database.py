"""One fresh HAProxy connection per serializable attempt."""
import logging
import random
import time
from collections import Counter
from threading import Lock

import psycopg

DSN = "postgresql://root@127.0.0.1:26257/inventory_db?sslmode=disable&connect_timeout=5"
retries = Counter()
lock = Lock()


def run(fn, attempts=5):
    """Replay the entire callback. Writes must carry stable request IDs."""
    for attempt in range(1, attempts + 1):
        try:
            with psycopg.connect(DSN) as conn:
                # Context exit commits before return, or rolls back on exception.
                return fn(conn)
        except psycopg.Error as error:
            code = error.sqlstate or ""
            if code == "40001":
                reason = "serialization"
            elif code in ("40003", "08007"):
                reason = "ambiguous"
            elif (code.startswith("08") or code in ("57P01", "57P02", "57P03")
                  or (not code and isinstance(error, (psycopg.OperationalError,
                                                     psycopg.InterfaceError)))):
                reason = "connection"
            else:
                raise
            if attempt == attempts:
                raise RuntimeError(f"{reason} failure after {attempts} attempts: {error}") from error
            with lock:
                retries[reason] += 1
            delay = random.uniform(0.1, 0.2) * 2 ** (attempt - 1)
            logging.warning("%s %s retry %d in %.2fs", reason, code, attempt, delay)
            time.sleep(delay)
    raise ValueError("attempts must be positive")
