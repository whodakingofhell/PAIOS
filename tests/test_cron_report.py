import json
import sqlite3

import pytest

from cron_report import build_report, classify, main

SCHEMA = """CREATE TABLE executions (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, source TEXT NOT NULL,
    process_id TEXT NOT NULL, pid INTEGER NOT NULL, status TEXT NOT NULL, claimed_at TEXT NOT NULL, error TEXT)"""


@pytest.fixture
def cron(tmp_path):
    d = tmp_path / "cron"
    d.mkdir()
    (d / "jobs.json").write_text(json.dumps({"jobs": [{"id": "a", "name": "paios-health"},
                                                      {"id": "b", "name": "fleet-coach-improvement"}]}))
    conn = sqlite3.connect(d / "executions.db")
    conn.execute(SCHEMA)
    rows = [
        ("1", "a", "completed", "2026-09-15T04:00:00+08:00", None),
        ("2", "a", "completed", "2026-09-16T04:00:00+08:00", None),
        ("3", "b", "failed", "2026-09-16T05:00:00+08:00", "Gemini HTTP 429 (RESOURCE_EXHAUSTED): You exceeded your current quota"),
        ("4", "b", "failed", "2026-12-01T05:00:00+08:00", "HTTP 402: Model requires available credits. Your account balance is too low"),
        ("5", "b", "unknown", "2026-12-02T05:00:00+08:00", "Scheduler restarted after this execution's owner exited"),
    ]
    conn.executemany("INSERT INTO executions VALUES (?, ?, 'cron', 'p', 1, ?, ?, ?)",
                     [(i, j, s, t, e) for i, j, s, t, e in rows])
    conn.commit()
    conn.close()
    return d


def test_counts_and_success_rate(cron):
    r = build_report(cron)
    assert (r["runs"], r["completed"], r["failed"], r["unknown"]) == (5, 2, 2, 1)
    assert r["success_rate"] == 40.0
    assert (r["first"], r["last"]) == ("2026-09-15", "2026-12-02")


def test_jobs_use_names_from_jobs_json(cron):
    r = build_report(cron)
    assert r["jobs"]["paios-health"] == {"completed": 2}
    assert r["jobs"]["fleet-coach-improvement"] == {"failed": 2, "unknown": 1}


def test_failure_causes_grouped(cron):
    assert build_report(cron)["failure_causes"] == {"quota exhausted": 1, "out of credits": 1, "scheduler restart": 1}


def test_since_filter(cron):
    r = build_report(cron, since="2026-12-01")
    assert r["runs"] == 2


@pytest.mark.parametrize("error,label", [
    ("Rate limit exceeded for model gemini-2.5-flash", "rate limited"),
    ("This API key has expired. Create a new API key", "expired or invalid key"),
    ("request timed out after 600s", "timeout"),
    ("something new", "other"),
    (None, "unknown"),
])
def test_classify(error, label):
    assert classify(error) == label


def test_database_is_opened_read_only(cron):
    before = (cron / "executions.db").read_bytes()
    build_report(cron)
    assert (cron / "executions.db").read_bytes() == before


def test_min_success_exit_code(cron, capsys):
    assert main(["--cron-dir", str(cron), "--min-success", "30"]) == 0
    assert main(["--cron-dir", str(cron), "--min-success", "50"]) == 1
    assert "Success rate: 40.0%" in capsys.readouterr().out
