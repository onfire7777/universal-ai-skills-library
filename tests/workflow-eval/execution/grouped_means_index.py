"""Exercise the canonical CSV aggregation and online index examples on local disposable data."""

import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

REPO = Path(__file__).resolve().parents[3]


def verify_means():
    bundle = REPO / "skills/data-analyst-engine"
    command = [sys.executable, str(bundle / "scripts/grouped_means.py")]
    columns = ["--group", "period", "--value", "requests", "--observation", "observation_id"]
    source = bundle / "examples/service_volume.csv"
    result = subprocess.run(command + [str(source)] + columns, capture_output=True, text=True, check=True)
    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    expected = [{"period": "2026-01", "valid_count": "2", "mean": "12"},
                {"period": "2026-02", "valid_count": "2", "mean": "3"}]
    audit = {"input_rows": 6, "valid_rows": 4, "missing_rows": 1, "duplicate_rows": 1}
    if rows != expected or json.loads(result.stderr) != audit:
        raise AssertionError((rows, result.stderr))
    with TemporaryDirectory() as scratch:
        conflict = Path(scratch) / "conflict.csv"
        conflict.write_text(source.read_text() + "2026-02-01,2026-02,99\n")
        failure = subprocess.run(command + [str(conflict)] + columns, capture_output=True, text=True)
        if failure.returncode == 0 or "conflicting rows" not in failure.stderr:
            raise AssertionError("a conflicting observation was silently counted")
    print("CSV means 12 and 3 verified, including valid zero and missing/duplicate counts.")


def plan_nodes(node):
    yield node
    for child in node.get("Plans", []):
        yield from plan_nodes(child)


def verify_online_index():
    if not shutil.which("pg_config"):
        raise RuntimeError("The PostgreSQL server tools and pg_config are required for this fixture")
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with TemporaryDirectory(prefix="workflow-pg-", dir="/tmp") as scratch:
        root = Path(scratch)
        data = root / "data"
        subprocess.run([bindir / "initdb", "-D", data, "-U", "fixture", "-A", "trust", "--no-locale"],
                       stdout=subprocess.DEVNULL, check=True)
        ctl = [bindir / "pg_ctl", "-D", data]
        subprocess.run(ctl + ["-o", f"-k {root} -c listen_addresses=''", "-l", root / "postgres.log", "-w", "start"],
                       stdout=subprocess.DEVNULL, check=True)
        psql = [bindir / "psql", "-h", root, "-U", "fixture", "-d", "postgres", "-X", "-qAt", "-v", "ON_ERROR_STOP=1"]
        def sql(statement):
            return subprocess.check_output(psql + ["-c", statement], text=True).strip()

        writer = build = None
        try:
            sql("CREATE TABLE order_history(order_id int, customer_id int, ordered_at date)")
            sql("INSERT INTO order_history SELECT n, n % 1000, DATE '2025-01-01' + n % 365 "
                "FROM generate_series(1,60000) AS n")
            sql("ANALYZE order_history")
            sample = REPO / "skills/sql-optimization-patterns/examples/order_history_plan.sql"
            online = REPO / "skills/postgresql-table-design/examples/order_history_online_index.sql"
            def capture():
                return json.loads(subprocess.check_output(psql + ["-f", sample], text=True))[0]

            before = capture()
            writer = subprocess.Popen(psql, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            writer.stdin.write("BEGIN; INSERT INTO order_history VALUES (60001,2,DATE '2026-01-01'); SELECT 'ready';\n")
            writer.stdin.flush()
            if writer.stdout.readline().strip() != "ready":
                raise AssertionError("blocking reference transaction failed")
            build = subprocess.Popen(psql + ["-f", online], stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + 20
            while sql("SELECT count(*) FROM pg_stat_progress_create_index") == "0":
                if build.poll() is not None or time.monotonic() >= deadline:
                    raise AssertionError("index build did not reach an observable in-progress state")
                time.sleep(.05)
            sql("SET lock_timeout='2s'; INSERT INTO order_history VALUES (60002,2,DATE '2026-01-02')")
            writer.communicate("COMMIT;\n", timeout=10)
            _, errors = build.communicate(timeout=40)
            if writer.returncode or build.returncode:
                raise AssertionError(errors)
            valid = sql("SELECT indisvalid FROM pg_index WHERE indexrelid = "
                        "to_regclass('order_history_customer_ordered_idx')")
            after = capture()
            original_scan = [n["Node Type"] for n in plan_nodes(before["Plan"])]
            indexed = [n for n in plan_nodes(after["Plan"]) if n.get("Index Name") == "order_history_customer_ordered_idx"]
            if valid != "t" or "Seq Scan" not in original_scan or not indexed:
                raise AssertionError((valid, original_scan, after))
            for recorded in (before, after):
                if recorded["Plan"]["Actual Rows"] <= 0 or "Shared Hit Blocks" not in recorded["Plan"] or "Execution Time" not in recorded:
                    raise AssertionError("plan is missing execution or buffer observations")
            if before["Plan"]["Actual Rows"] != after["Plan"]["Actual Rows"]:
                raise AssertionError("example query returned a different number of matching rows")
            print(f"PostgreSQL plan changed from Seq Scan to {indexed[0]['Node Type']}. "
                  f"A second writer committed during the concurrent build; {after['Plan']['Actual Rows']} rows matched.")
        finally:
            for process in (writer, build):
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
            subprocess.run(ctl + ["-m", "immediate", "-w", "stop"], stdout=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    verify_means()
    verify_online_index()
