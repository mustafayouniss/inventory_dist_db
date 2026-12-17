# Commercial Store Inventory System using CockroachDB

Alexandria University · Distributed Database Systems · Fall 2026

Demonstrate atomic inventory movements, concurrent requests and recovery in one logical database.

```text
CLI -> Python inventory -> Psycopg 3 -> HAProxy :26257
                                          |-- roach1 -- volume 1
                                          |-- roach2 -- volume 2
                                          +-- roach3 -- volume 3
                                      one cluster / inventory_db
```

## Start in Windows PowerShell

Install Git, Python 3.11+ with the py launcher and Docker Desktop with Linux containers and Compose v2. Tested with Python 3.14 and Psycopg 3.3.10. Start Docker Desktop first. Run from this repository.

```powershell
py -3 -m venv .venv
$p = ".\.venv\Scripts\python.exe"
& $p -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

On later starts set $p again in new shells and rerun the last command. The script runs `docker compose up -d`, requests `docker compose run --rm init` if readiness stays false, checks node status, then applies schema and seed via the administrative SQL shell. A previously initialized cluster refuses a second init. Wait for three UP servers at http://127.0.0.1:8404/ before using the CLI. If a port is occupied, free it before starting. Local insecure root access only. Anyone with access to the ports or container network can change data. Keep the localhost bindings.

## Demonstration

Seed data provides Central, Delta, Tea and Coffee. Fresh volumes start without stock. Each successful write prints its UUID. Keep the same request variable and arguments for a replay, including after a timeout. Generate a fresh UUID for each new movement.

```powershell
$w = 'a411b68b-d73f-44cd-87ad-84139425aa10'
$s = 'bab39857-0251-44fa-8399-96400f48130e'
$tea = 'cbde75be-4cde-4423-9faa-8ea8200e6457'
$coffee = 'dd855f2d-c857-4577-8a51-85fb798466cf'
$buy = New-Guid
$sell = New-Guid
& $p -m app.main products
& $p -m app.main purchase $buy $w $s --item $tea 10 15 --item $coffee 4 40
& $p -m app.main purchase $buy $w $s --item $tea 10 15 --item $coffee 4 40
& $p -m app.main sale $sell $w --item $tea 3 25
& $p -m app.main stock $w
& $p -m app.main purchases
& $p -m app.main sales
& $p -m app.main add-product Rice (New-Guid) 30.50
& $p -m app.main add-warehouse East Cairo
& $p -m app.main add-supplier Nile 01012345678
```

Expect a net gain of 7 tea and 4 coffee. The existing local demonstration already added 7 tea. Repeat --item for distinct products. Amounts are per unit. Products and history include the retained test rows.

## Tests and live outage

```powershell
& $p -m unittest -v
& $p -m tests.load_test --workers 1 10 25 50 --requests 100
& $p -m tests.load_test --failover
```

Tests use fresh UUIDs and leave their data for inspection. The last command checks every application range for three voters and waits for zero unavailable and under-replicated ranges. It runs normal load, starts continuous purchases, finds the SQL gateway of a live read transaction and forcibly stops that project service. The probe reconnects, checks committed stock and repeats an order. The last worker count is reused during the outage and after automatic restart. If interrupted, run start.ps1 again. For a lighter demo use `--workers 10 --requests 50 --failover`.

Watch HAProxy backend status and sessions on port 8404 and DB Console at http://127.0.0.1:8080/ (8081 and 8082 for peers). In another terminal run `docker compose ps` or `docker compose stats`. Stop with `docker compose down`. Keep named volumes. Never append -v unless intentionally erasing the cluster.

## Design and discussion

Each node is an SQL gateway and storage server in the same cluster. CockroachDB partitions ordered keys into ranges. Each range here has three voting replicas. Raft needs a quorum of two for writes, so one failure can be tolerated after elections and lease transfers. Losing two voters blocks progress. A leaseholder coordinates access to its range. HAProxy balances new sessions and checks /health?ready=1. An existing connection dies with its gateway. The application reconnects and reruns the complete serializable transaction. A successful concurrent history has an equivalent serial order.

The original ERD maps Supplies and Receives to supplier and warehouse references on purchase, and Fulfills to warehouse on sale. Product, warehouse and supplier keep descriptive facts once. SKU is an alternate key. Stock, purchase_item and sale_item represent the three many-to-many relationships. Quantity, reorder threshold and historical line prices depend on the entire corresponding pair. Current selling price can change independently of past prices. These dependencies support third normal form. Stock is a maintained balance updated in the same transaction. UUIDs spread new entity keys, while composite keys group lines by parent. Only primary and SKU uniqueness indexes are explicitly requested.

Implementation choices include completed-only headers, timestamps with time zone, two-decimal money, a default reorder level of five and at least one line enforced in Python. The header primary key claims a request. A replay compares all saved fields supplied by the caller and sorted lines. A conditional decrement prevents overselling. Any error rolls back all lines. SQLSTATE 40001, ambiguous outcomes and connection loss trigger up to five total attempts with exponential jitter. Keep writes inside the callback replay-safe.

## Measured results

Phase | Workers | OK / total | Failed | Rejected | Req/s | Mean ms | P95 ms | 40001
---|---|---|---|---|---|---|---|---
Normal | 1 | 100/100 | 0 | 0 | 11.49 | 86.90 | 124.20 | 0
Normal | 10 | 100/100 | 0 | 0 | 38.00 | 240.28 | 520.28 | 1
Normal | 25 | 100/100 | 0 | 0 | 16.02 | 1108.00 | 4126.09 | 41
Normal | 50 | 100/100 | 0 | 0 | 17.39 | 1904.67 | 3890.59 | 60
One down | 50 | 100/100 | 0 | 0 | 19.08 | 1984.83 | 4313.81 | 61
Recovered | 50 | 100/100 | 0 | 0 | 10.65 | 2389.47 | 6167.28 | 76

12 tests passed in 7.649 s. All measured batches had zero connection and ambiguous retries. Two connection retries occurred during the separate transition from roach1 to roach3. The transition writer completed 32 purchases. The server retry test forces 40001 in CockroachDB. The lost confirmation test simulates a client error after real commit.

During normal timed batches, session increases were 167, 168 and 167. SQL query counters rose by 771, 750 and 785. Initial lease counts were 5, 2 and 1. Single-host CPU samples and short runs limit comparisons. The highest observed throughput was at ten workers. Contention increased retries at higher concurrency. See the PDF for interpretation.

## Repository map and requirements

app/main.py parses CLI arguments, app/inventory.py implements operations and app/database.py manages transactions. The package markers support module execution. db/seed.sql adds repeatable examples. requirements.txt installs the driver. Compose and HAProxy adapt the [course template](https://github.com/LinlyBoi/dist-db-template/tree/5ba80390a1db75737769f2963b0780e084475d95) with localhost bindings, smaller memory settings, a separate init profile and fresh connections. Evidence files live in docs/test_results/.

Requirement | Implementation | Check and evidence
---|---|---
Simple inventory CLI | app/main.py | Tea purchase replay and sale left 7 units
Distributed schema | db/schema.sql | Eight ranges in load.txt
CockroachDB 23.1, 2-4 nodes | docker-compose.yml | Three live nodes in cluster.txt
Failed transactions | app/inventory.py | partial_rollback and insufficient in tests.txt
Serialization retries | app/database.py | server_retry and simulated_retry in tests.txt
Idempotent sends | app/inventory.py | duplicates, conflict, lost_confirmation in tests.txt
Connection failover | haproxy/haproxy.cfg + database.py | Gateway change in load.txt
Load and node use | tests/load_test.py | Session, query and CPU samples in load.txt
Live node shutdown | tests/load_test.py --failover | Down and recovered rows in load.txt
Concurrent insertions | tests/test_inventory.py | insertions in tests.txt, 100 distinct rows
Schema deliverable | db/schema.sql | Applied by start.ps1, cluster.txt
ERD deliverable | docs/inventory.erdplus + docs/erd.png | Original ERDPlus file and PNG export (5 entities, 6 relationships)
GitHub repository | [mustafayouniss/inventory_dist_db](https://github.com/mustafayouniss/inventory_dist_db) | Published on `main` with full code, tests and evidence
Process report | docs/report.pdf | 8-page report with cover, architecture/workflow diagrams, charts and traceability
Team and submission | Team Okalo (تيم عوكلو), 6 members | Due 21 December 2026

## Team (تيم عوكلو — Team Okalo)

1. Mustafa Younis Asran (`23011550`)
2. Karim Mahmoud Elsayad (`23011126`)
3. Youssef Mohammed Hamada (`23011652`)
4. Ahmed Saeed Mahmoud (`23011031`)
5. Ahmed Hossam Eldin (`23010128`)
6. Ahmed Abdelrahman Abo Daif (`23012009`)

## Entity-Relationship Diagram

![Inventory ERD](docs/erd.png)
