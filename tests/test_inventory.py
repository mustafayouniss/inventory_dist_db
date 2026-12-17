"""Integration tests use fresh UUIDs in inventory_db."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

from psycopg.errors import SerializationFailure

from app.database import run, retries
from app.inventory import add, record, InsufficientStock

PRICE = Decimal("2.50")


def rows(sql, *params):
    return run(lambda c: c.execute(sql, params).fetchall())


def parallel(fn, args):
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(fn, args))


class Inventory(unittest.TestCase):
    def setUp(self):
        self.w = add("warehouse", "Test", "Cairo")
        self.s = add("supplier", "Test", "000")
        self.p = add("product", "Test", str(uuid4()), PRICE)
        self.buy_id, self.sell_id = uuid4(), uuid4()

    def buy(self, qty=10):
        return record("purchase", self.buy_id, self.w, [(self.p, qty, PRICE)], self.s)

    def sell(self, key):
        return record("sale", key, self.w, [(self.p, 7, PRICE)])

    def stock(self, expected):
        self.assertEqual(rows("SELECT quantity_on_hand FROM stock WHERE warehouse_id=%s",
                              self.w), [(expected,)])

    def history(self, kind, expected):
        fields = "purchased_qty, unit_cost" if kind == "purchase" else "sold_qty, unit_price"
        self.assertEqual(rows(f"SELECT {kind}_id, product_id, {fields} FROM {kind} "
                              f"LEFT JOIN {kind}_item USING({kind}_id) WHERE warehouse_id=%s",
                              self.w), expected)

    def test_purchase(self):
        self.buy()
        self.stock(10)
        self.history("purchase", [(self.buy_id, self.p, 10, PRICE)])

    def test_sale(self):
        self.buy()
        self.sell(self.sell_id)
        self.stock(3)
        self.history("sale", [(self.sell_id, self.p, 7, PRICE)])

    def test_insufficient(self):
        self.buy(5)
        with self.assertRaises(InsufficientStock):
            self.sell(self.sell_id)
        self.stock(5)
        self.history("sale", [])

    def test_partial_rollback(self):
        other = add("product", "Other", str(uuid4()), PRICE)
        self.p, empty = sorted([self.p, other])
        self.buy()
        with self.assertRaises(InsufficientStock):
            record("sale", self.sell_id, self.w, [(empty, 1, PRICE), (self.p, 1, PRICE)])
        self.stock(10)
        self.history("sale", [])

    def test_insertions(self):
        keys = [uuid4() for _ in range(100)]
        parallel(lambda k: add("product", "Bulk", str(k), PRICE, k), keys)
        found = rows("SELECT product_id,sku FROM product WHERE product_id=ANY(%s)", keys)
        self.assertCountEqual(found, [(k, str(k)) for k in keys])

    def test_competing(self):
        self.buy()

        def attempt(key):
            try:
                return self.sell(key)
            except InsufficientStock:
                return None

        results = parallel(attempt, [uuid4(), uuid4()])
        self.assertEqual(results.count(None), 1)
        self.stock(3)
        self.history("sale", [(next(filter(bool, results)), self.p, 7, PRICE)])

    def test_simulated_retry(self):
        fn = Mock(side_effect=[SerializationFailure(), 42])
        self.assertEqual(run(fn), 42)
        self.assertEqual(fn.call_count, 2)

    def test_server_retry(self):
        first = True
        before = retries["serialization"]

        def operation(c):
            nonlocal first
            c.execute("SELECT 1")
            if first:
                first = False
                c.execute("SELECT crdb_internal.force_retry('1h'::INTERVAL)")
            return 42

        self.assertEqual(run(operation), 42)
        self.assertGreater(retries["serialization"], before)

    def test_sequential(self):
        for _ in range(3):
            self.assertEqual(self.buy(), self.buy_id)
            self.assertEqual(self.sell(self.sell_id), self.sell_id)
        self.stock(3)
        self.history("purchase", [(self.buy_id, self.p, 10, PRICE)])
        self.history("sale", [(self.sell_id, self.p, 7, PRICE)])

    def test_duplicates(self):
        self.assertEqual(parallel(self.buy, [10]*20), [self.buy_id]*20)
        self.stock(10)
        self.history("purchase", [(self.buy_id, self.p, 10, PRICE)])

    def test_conflict(self):
        self.buy()
        with self.assertRaisesRegex(ValueError, "different contents"):
            self.buy(12)
        self.stock(10)

    def test_lost_confirmation(self):
        """Commit for real, then hide the first successful response."""
        from contextlib import contextmanager
        from unittest.mock import patch
        import psycopg

        connect = psycopg.connect
        committed = []

        @contextmanager
        def lose_first_response(dsn):
            with connect(dsn) as connection:
                yield connection
            committed.append(True)
            if len(committed) == 1:
                raise psycopg.OperationalError("Simulated lost confirmation")

        with patch("app.database.psycopg.connect", lose_first_response):
            self.assertEqual(self.buy(), self.buy_id)
        self.assertEqual(len(committed), 2)
        self.stock(10)
        self.history("purchase", [(self.buy_id, self.p, 10, PRICE)])
