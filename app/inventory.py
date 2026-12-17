"""Inventory operations. SQL identifiers come only from fixed choices."""
from decimal import Decimal
from uuid import UUID, uuid4

from .database import run


class InsufficientStock(ValueError):
    pass


def money(value):
    if (not isinstance(value, Decimal) or not value.is_finite()
            or not 0 <= value < 10**12 or value != value.quantize(Decimal("0.01"))):
        raise ValueError("Use a nonnegative price with at most two decimal places")
    return value


def add(table, name, detail, price=None, key=None):
    fields = {"product": "sku, selling_price", "warehouse": "location", "supplier": "phone"}
    columns = fields[table]
    key = key or uuid4()
    values = (name, detail, money(price)) if table == "product" else (name, detail)
    params = ", ".join(["%s"] * (1 + len(values)))

    def insert(c):
        c.execute(f"INSERT INTO {table} ({table}_id, {table}_name, {columns}) "
                  f"VALUES ({params}) ON CONFLICT ({table}_id) DO NOTHING", (key, *values))
        saved = c.execute(f"SELECT {table}_name, {columns} FROM {table} "
                          f"WHERE {table}_id=%s", (key,)).fetchone()
        if saved != values:
            raise ValueError("Identifier already used")
        return key

    return run(insert)


def record(kind, key, warehouse, items, supplier=None):
    """Claim the header once and commit all lines and stock changes together."""
    buying = kind == "purchase"
    if kind not in ("sale", "purchase") or buying != (supplier is not None):
        raise ValueError("Only purchases require a supplier")
    header = (warehouse, supplier) if buying else (warehouse,)
    lines = sorted(items, key=lambda item: item[0])
    if not lines or len({p for p, _, _ in lines}) != len(lines):
        raise ValueError("Provide at least one item and each product only once")
    if not all(isinstance(i, UUID) for i in (key, *header, *(p for p, _, _ in lines))):
        raise ValueError("Expected UUIDs")
    for _, qty, price in lines:
        if type(qty) is not int or qty <= 0:
            raise ValueError("Quantity must be a positive integer")
        money(price)

    columns = "warehouse_id, supplier_id" if buying else "warehouse_id"
    amounts = "purchased_qty, unit_cost" if buying else "sold_qty, unit_price"
    params = "%s, %s, %s" if buying else "%s, %s"

    def write(c):
        inserted = c.execute(
            f"INSERT INTO {kind} ({kind}_id, {columns}) VALUES ({params}) "
            f"ON CONFLICT ({kind}_id) DO NOTHING RETURNING {kind}_id",
            (key, *header)).fetchone()
        if not inserted:
            saved = c.execute(f"SELECT {columns} FROM {kind} WHERE {kind}_id=%s",
                              (key,)).fetchone()
            details = c.execute(f"SELECT product_id, {amounts} FROM {kind}_item "
                                f"WHERE {kind}_id=%s ORDER BY product_id", (key,)).fetchall()
            if saved != header or details != lines:
                raise ValueError("Request ID already used with different contents")
            return key

        for product, qty, price in lines:
            if buying:
                c.execute("""
                    INSERT INTO stock (warehouse_id, product_id, quantity_on_hand)
                    VALUES (%s, %s, %s) ON CONFLICT (warehouse_id, product_id)
                    DO UPDATE SET quantity_on_hand =
                        stock.quantity_on_hand + excluded.quantity_on_hand
                """, (warehouse, product, qty))
            else:
                changed = c.execute("""
                    UPDATE stock SET quantity_on_hand = quantity_on_hand - %s
                    WHERE warehouse_id=%s AND product_id=%s AND quantity_on_hand >= %s
                    RETURNING quantity_on_hand
                """, (qty, warehouse, product, qty)).fetchone()
                if not changed:
                    raise InsufficientStock(f"Insufficient stock for {product}")
            c.execute(f"INSERT INTO {kind}_item ({kind}_id, product_id, {amounts}) "
                      "VALUES (%s,%s,%s,%s)", (key, product, qty, price))
        return key

    return run(write)


def show(view, warehouse=None):
    queries = {
        "products": "SELECT * FROM product ORDER BY sku",
        "stock": """SELECT warehouse_name, sku, quantity_on_hand, reorder_level
                    FROM stock JOIN product USING(product_id) JOIN warehouse USING(warehouse_id)
                    WHERE warehouse_id=%s ORDER BY sku""",
        "purchases": "SELECT * FROM purchase JOIN purchase_item USING(purchase_id) ORDER BY purchased_at DESC",
        "sales": "SELECT * FROM sale JOIN sale_item USING(sale_id) ORDER BY sold_at DESC",
    }
    def read(c):
        cur = c.execute(queries[view], (warehouse,) if view == "stock" else ())
        return [[col.name for col in cur.description], *cur.fetchall()]
    return run(read)
