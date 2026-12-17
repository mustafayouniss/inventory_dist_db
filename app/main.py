import argparse
from decimal import Decimal, InvalidOperation
from uuid import UUID

import psycopg

from .inventory import add, record, show


def main():
    parser = argparse.ArgumentParser(description="Commercial store inventory")
    commands = parser.add_subparsers(dest="action", required=True)
    for name, detail in [("product", "sku"), ("warehouse", "location"), ("supplier", "phone")]:
        sub = commands.add_parser("add-" + name)
        sub.add_argument("name")
        sub.add_argument(detail)
        if name == "product":
            sub.add_argument("price")
    for name in ("products", "purchases", "sales"):
        commands.add_parser(name)
    commands.add_parser("stock").add_argument("warehouse", type=UUID)
    for name in ("purchase", "sale"):
        sub = commands.add_parser(name)
        sub.add_argument("request", type=UUID)
        sub.add_argument("warehouse", type=UUID)
        if name == "purchase":
            sub.add_argument("supplier", type=UUID)
        sub.add_argument("--item", nargs=3, action="append", required=True,
                         metavar=("PRODUCT", "QTY", "AMOUNT"))
    a = parser.parse_args()
    try:
        if a.action == "add-product":
            print(add("product", a.name, a.sku, Decimal(a.price)))
        elif a.action == "add-warehouse":
            print(add("warehouse", a.name, a.location))
        elif a.action == "add-supplier":
            print(add("supplier", a.name, a.phone))
        elif a.action in ("purchase", "sale"):
            items = [(UUID(p), int(q), Decimal(v)) for p, q, v in a.item]
            print(record(a.action, a.request, a.warehouse, items, getattr(a, "supplier", None)))
        else:
            for row in show(a.action, getattr(a, "warehouse", None)):
                print(*row, sep=" | ")
    except InvalidOperation:
        parser.error("Invalid monetary amount")
    except (ValueError, RuntimeError, psycopg.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
