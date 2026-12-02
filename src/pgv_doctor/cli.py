"""CLI for the self-contained pgvector demo."""
import argparse
import json
import os
from pathlib import Path
import sys

import psycopg

from .engine import cases, diagnose
from .report_html import render
from .seeder import DIMENSIONS, ROWS, SEED, seed


def database_info(conn):
    postgres, vector, shared, maintenance, work, parallel = conn.execute(
        "SELECT current_setting('server_version'), extversion, current_setting('shared_buffers'), "
        "current_setting('maintenance_work_mem'), current_setting('work_mem'), "
        "current_setting('max_parallel_workers_per_gather') "
        "FROM pg_extension WHERE extname = 'vector'"
    ).fetchone()
    rows, nulls = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE is_archived IS NULL) FROM documents"
    ).fetchone()
    if rows != ROWS or nulls != ROWS * 2 // 5:
        raise ValueError(f"expected the demo fixture with {ROWS} rows and 40% NULL, got {rows} and {nulls}")
    return dict(postgres=postgres.split()[0], pgvector=vector, rows=rows, nullable_rows=nulls,
                seed=SEED, dimensions=DIMENSIONS, shared_buffers=shared,
                maintenance_work_mem=maintenance, work_mem=work, max_parallel_workers_per_gather=parallel)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=os.getenv("PGV_DOCTOR_DSN", ""),
                        help="connection string; defaults to libpq environment")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("seed", "diagnose", "demo-all"):
        options = sub.add_parser(command)
        if command != "seed":
            options.add_argument("--out", type=Path, default=Path("reports"))
        if command == "diagnose":
            options.add_argument("--case", choices=("01", "02", "03"), required=True)
    args = parser.parse_args(argv)
    try:
        with psycopg.connect(args.dsn, autocommit=True) as conn:
            if args.command in ("seed", "demo-all"):
                seed(conn)
            if args.command == "seed":
                print(f"Loaded {ROWS:,} synthetic rows")
                return 0
            setup = database_info(conn)
            selected = [c for c in cases() if args.command == "demo-all" or c["id"] == args.case]
            runs = [diagnose(conn, case) for case in selected]
        summary = {"database": setup, "passed": sum(not run["failures"] for run in runs), "cases": runs}
        args.out.mkdir(parents=True, exist_ok=True)
        stem = "demo" if args.command == "demo-all" else f"case_{args.case}"
        (args.out / f"{stem}_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (args.out / f"{stem}_report.html").write_text(render(summary), encoding="utf-8")
    except (psycopg.Error, OSError, ValueError, RuntimeError) as exc:
        print(f"pgv-doctor: {exc}", file=sys.stderr)
        return 1
    for run in runs:
        print(f"{run['case']['id']} {run['classification']} " +
              ("PASS" if not run["failures"] else "; ".join(run["failures"])))
    return 0 if summary["passed"] == len(runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
