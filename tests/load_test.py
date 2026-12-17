"""Run from the repository root. --failover interrupts one local container."""
import argparse
import csv
import math
import statistics
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from urllib.request import urlopen
from uuid import uuid4

from app.database import run, retries
from app.inventory import add, record, InsufficientStock


def snapshot():
    data = urlopen("http://127.0.0.1:8404/;csv", timeout=4).read().decode()
    stats = {}
    for row in csv.DictReader(data.splitlines()):
        node = row["svname"]
        if node not in ("roach1", "roach2", "roach3"):
            continue
        values = {"sessions": int(row["stot"]), "status": row["status"]}
        stats[node] = values
        if row["status"] == "UP":
            port = 8079 + int(node[-1])
            url = f"http://127.0.0.1:{port}/_status/vars"
            for line in urlopen(url, timeout=5).read().decode().splitlines():
                name = line.split("{")[0]
                if name in ("sql_query_count", "sys_cpu_combined_percent_normalized",
                            "ranges_underreplicated", "ranges_unavailable"):
                    values[name] = round(float(line.split()[-1]), 6)
    print(stats, flush=True)
    return stats


def healthy():
    for _ in range(60):
        status = snapshot()
        if len(status) == 3 and all(s["status"] == "UP" and
                s.get("ranges_underreplicated") == s.get("ranges_unavailable") == 0
                for s in status.values()):
            ranges = run(lambda c: c.execute("""
                SELECT table_name, range_id, lease_holder, voting_replicas
                FROM [SHOW RANGES FROM DATABASE inventory_db WITH DETAILS]
            """).fetchall())
            print("table, range, leaseholder, voters", ranges)
            if len({r[0] for r in ranges}) == 8 and all(len(set(r[3])) == 3 for r in ranges):
                return
        time.sleep(3)
    raise RuntimeError("Replication or proxy readiness check failed")


def workload(workers, count, phase):
    before = retries.copy()

    def request(i):
        start = time.perf_counter()
        result = "success"
        try:
            w, p = pairs[i % len(pairs)]
            if i % 3:
                record("purchase", uuid4(), w, [(p, 2, price)], supplier)
            else:
                record("sale", uuid4(), w, [(p, 1, price)])
        except InsufficientStock:
            result = "rejected"
        except Exception as error:
            print("failure", error)
            result = "failed"
        return result, (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(request, range(count)))
    elapsed = time.perf_counter() - start
    outcomes = Counter(r for r, _ in results)
    times = sorted(t for _, t in results)
    diff = retries - before
    print(phase, workers, count, outcomes["success"], outcomes["failed"], outcomes["rejected"],
          round(count / elapsed, 2), round(statistics.mean(times), 2),
          round(times[math.ceil(.95*count)-1], 2), diff["serialization"],
          diff["connection"], diff["ambiguous"], flush=True)
    snapshot()
    if outcomes["failed"] or not outcomes["success"]:
        raise RuntimeError("Workload failed")


def failover():
    """Stop the gateway of an open transaction while independent writes continue."""
    warehouse = add("warehouse", "Probe", "Test")
    product = pairs[0][1]
    order = ("purchase", uuid4(), warehouse, [(product, 5, price)], supplier)
    record(*order)
    stopped = []
    gateways = []
    done = Event()
    active = Event()

    def traffic():
        total = 0
        while not done.is_set():
            w, p = pairs[1]
            record("purchase", uuid4(), w, [(p, 1, price)], supplier)
            total += 1
            active.set()
            time.sleep(.05)
        return total

    def probe(c):
        node = c.execute("SELECT split_part(address, ':', 1) FROM crdb_internal.gossip_nodes "
                         "WHERE node_id=crdb_internal.node_id()").fetchone()[0]
        gateways.append(node)
        if not stopped:
            if node not in ("roach1", "roach2", "roach3"):
                raise RuntimeError(node)
            stopped.append(node)
            subprocess.run(["docker", "compose", "stop", "-t", "0", node], check=True)
        return c.execute("SELECT quantity_on_hand FROM stock WHERE warehouse_id=%s",
                         (warehouse,)).fetchone()

    try:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(traffic)
            try:
                if not active.wait(30):
                    raise RuntimeError("Traffic did not start")
                before = retries.copy()
                qty = run(probe)
                print("gateways", gateways, "stock", qty, "transition retries", retries-before)
                if qty != (5,) or gateways[0] == gateways[-1]:
                    raise RuntimeError("Failover probe failed")
                record(*order)
                if run(probe) != (5,):
                    raise RuntimeError("Duplicate stock change")
                time.sleep(5)
            finally:
                done.set()
            print("Transition purchases", future.result())
        snapshot()
        workload(args.workers[-1], args.requests, "down")
    finally:
        if stopped:
            subprocess.run(["docker", "compose", "start", stopped[0]], check=True)
    time.sleep(6)
    healthy()
    if run(probe) != (5,):
        raise RuntimeError("Recovery verification failed")
    workload(args.workers[-1], args.requests, "recovered")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", nargs="+", type=int, default=[1, 10, 25, 50])
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--failover", action="store_true")
    args = parser.parse_args()
    healthy()
    price = Decimal("3.10")
    supplier = add("supplier", "Load", "000")
    products = [add("product", "Load", str(uuid4()), price) for _ in range(10)]
    pairs = [(add("warehouse", "Load", "Test"), p) for p in products]
    for w, p in pairs:
        record("purchase", uuid4(), w, [(p, 10, price)], supplier)
    print("phase workers requests success failed rejected req/s mean_ms p95_ms serialization connection ambiguous")
    snapshot()
    for workers in args.workers:
        workload(workers, args.requests, "normal")
    if args.failover:
        healthy()
        failover()
