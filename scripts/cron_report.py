#!/usr/bin/env python3
"""
Cron reliability report for the Hermes scheduler.

Reads $HERMES_HOME/cron/executions.db (read-only) and jobs.json, then prints
runs, success rate per job, and the most common failure causes, grouped so
"quota exhausted" from 300 runs shows up as one line.
"""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paios_paths  # noqa: E402

CAUSES = [
    ("quota exhausted", re.compile(r"RESOURCE_EXHAUSTED|exceeded your current quota", re.I)),
    ("out of credits", re.compile(r"requires available credits|balance is too low|insufficient", re.I)),
    ("rate limited", re.compile(r"rate limit|too_many_requests|\b429\b", re.I)),
    ("expired or invalid key", re.compile(r"key has expired|invalid api key|unauthorized|\b401\b", re.I)),
    ("timeout", re.compile(r"timed? ?out", re.I)),
    ("scheduler restart", re.compile(r"Scheduler restarted", re.I)),
]


def classify(error: Optional[str]) -> str:
    if not error:
        return "unknown"
    for label, pattern in CAUSES:
        if pattern.search(error):
            return label
    return "other"


def build_report(cron_dir: Path, since: Optional[str] = None) -> Dict:
    db = cron_dir / "executions.db"
    names: Dict[str, str] = {}
    jobs_file = cron_dir / "jobs.json"
    if jobs_file.exists():
        names = {j["id"]: j.get("name", j["id"]) for j in json.loads(jobs_file.read_text()).get("jobs", [])}

    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        sql = "SELECT job_id, status, error, claimed_at FROM executions"
        params = []
        if since:
            sql += " WHERE claimed_at >= ?"
            params.append(since)
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    by_status = Counter(r[1] for r in rows)
    per_job: Dict[str, Counter] = {}
    causes = Counter()
    for job_id, status, error, _ in rows:
        per_job.setdefault(names.get(job_id, job_id), Counter())[status] += 1
        if status in ("failed", "unknown"):
            causes[classify(error)] += 1

    total = len(rows)
    dates = sorted(r[3] for r in rows if r[3])
    return {
        "runs": total,
        "first": dates[0][:10] if dates else None,
        "last": dates[-1][:10] if dates else None,
        "completed": by_status.get("completed", 0),
        "failed": by_status.get("failed", 0),
        "unknown": by_status.get("unknown", 0),
        "success_rate": round(100 * by_status.get("completed", 0) / total, 1) if total else 0.0,
        "jobs": {name: dict(c) for name, c in sorted(per_job.items())},
        "failure_causes": dict(causes.most_common()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Hermes cron reliability report")
    parser.add_argument("--cron-dir", default=None, help="Default: $HERMES_HOME/cron")
    parser.add_argument("--since", help="ISO date, e.g. 2026-12-01")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--min-success", type=float, default=None,
                        help="Exit 1 if the success rate is below this percent (for alerts)")
    args = parser.parse_args(argv)

    report = build_report(Path(args.cron_dir) if args.cron_dir else paios_paths.cron_dir(), args.since)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Runs: {report['runs']} ({report['first']} to {report['last']})")
        print(f"Completed: {report['completed']}  Failed: {report['failed']}  Unknown: {report['unknown']}  "
              f"Success rate: {report['success_rate']}%")
        print("Failure causes:")
        for cause, n in report["failure_causes"].items():
            print(f"  {n:>5}  {cause}")
        print("Per job (completed/failed/unknown):")
        for name, c in report["jobs"].items():
            print(f"  {name:<32} {c.get('completed', 0)}/{c.get('failed', 0)}/{c.get('unknown', 0)}")

    if args.min_success is not None and report["success_rate"] < args.min_success:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
