import json
import sqlite3
import subprocess
import sys

import pytest

from audit_log import AuditLog, GENESIS
from conftest import SCRIPTS


@pytest.fixture
def audit(tmp_path):
    return AuditLog(str(tmp_path / "audit.log"), str(tmp_path / "audit.db"))


def _lines(audit):
    return audit.log_path.read_text().splitlines()


def _write_lines(audit, lines):
    audit.log_path.write_text("\n".join(lines) + "\n")


def test_empty_log_verifies(audit):
    assert audit.verify_chain() == (True, [])


def test_events_chain_from_genesis(audit):
    first = audit.log_event("coach", "skill_update", "skills/x", {"n": 1})
    second = audit.log_event("qa", "test_run", "tests/", {"n": 2})
    assert first.prev_hash == GENESIS
    assert second.prev_hash == first.event_id
    assert len(first.event_id) == 64


def test_untouched_log_verifies(audit):
    for i in range(5):
        audit.log_event("coach", "act", f"res/{i}", {"i": i})
    ok, errors = audit.verify_chain()
    assert ok, errors


def test_chain_continues_after_restart(audit, tmp_path):
    audit.log_event("coach", "act", "a", {})
    reopened = AuditLog(str(tmp_path / "audit.log"), str(tmp_path / "audit.db"))
    reopened.log_event("coach", "act", "b", {})
    assert reopened.verify_chain()[0]


def test_edited_field_is_detected(audit):
    audit.log_event("coach", "act", "a", {})
    audit.log_event("qa", "act", "b", {})
    lines = _lines(audit)
    event = json.loads(lines[0])
    event["agent"] = "attacker"
    lines[0] = json.dumps(event)
    _write_lines(audit, lines)
    ok, errors = audit.verify_chain()
    assert not ok
    assert any("modified" in e for e in errors)


def test_removed_middle_line_is_detected(audit):
    for i in range(3):
        audit.log_event("coach", "act", str(i), {})
    lines = _lines(audit)
    _write_lines(audit, [lines[0], lines[2]])
    ok, errors = audit.verify_chain()
    assert not ok
    assert any("chain broken" in e for e in errors)


def test_truncated_tail_is_detected(audit):
    for i in range(3):
        audit.log_event("coach", "act", str(i), {})
    _write_lines(audit, _lines(audit)[:2])
    ok, errors = audit.verify_chain()
    assert not ok
    assert any("Index has 3" in e for e in errors)


def test_reordered_lines_are_detected(audit):
    for i in range(3):
        audit.log_event("coach", "act", str(i), {})
    a, b, c = _lines(audit)
    _write_lines(audit, [b, a, c])
    assert not audit.verify_chain()[0]


def test_invalid_json_line_is_reported(audit):
    audit.log_event("coach", "act", "a", {})
    _write_lines(audit, _lines(audit) + ["{not json"])
    ok, errors = audit.verify_chain()
    assert not ok
    assert any("invalid JSON" in e for e in errors)


def test_payload_hash_ignores_key_order(audit):
    assert audit._compute_payload_hash({"a": 1, "b": 2}) == audit._compute_payload_hash({"b": 2, "a": 1})


def test_default_verification_is_pending(audit):
    event = audit.log_event("coach", "act", "a", {})
    assert set(event.verification.values()) == {"pending"}


def test_query_filters_by_agent_and_resource(audit):
    audit.log_event("coach", "act", "skills/a", {})
    audit.log_event("qa", "act", "tests/b", {})
    assert [r["agent"] for r in audit.query(agent="qa")] == ["qa"]
    assert [r["resource"] for r in audit.query(resource="skills")] == ["skills/a"]


def test_query_is_parameterized(audit):
    audit.log_event("coach", "act", "a", {})
    assert audit.query(agent="x' OR '1'='1") == []
    with sqlite3.connect(audit.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 1


def test_cli_log_then_verify(tmp_path):
    base = [sys.executable, str(SCRIPTS / "audit_log.py"),
            "--log", str(tmp_path / "a.log"), "--db", str(tmp_path / "a.db")]
    logged = subprocess.run(base + ["log", "--agent", "coach", "--action", "act",
                                    "--resource", "r", "--payload", '{"x": 1}'],
                            capture_output=True, text=True)
    assert logged.returncode == 0, logged.stderr
    verified = subprocess.run(base + ["verify"], capture_output=True, text=True)
    assert verified.returncode == 0, verified.stdout
    assert "OK" in verified.stdout


def test_deleted_log_with_index_is_detected(audit):
    audit.log_event("coach", "act", "a", {})
    audit.log_path.unlink()
    ok, errors = audit.verify_chain()
    assert not ok
    assert "missing" in errors[0]


def test_concurrent_processes_keep_one_chain(tmp_path):
    """Several processes logging at once must not fork the chain."""
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from audit_log import AuditLog;"
        "a = AuditLog(sys.argv[2], sys.argv[3]);"
        "[a.log_event('p' + sys.argv[4], 'act', str(i), {'i': i}) for i in range(15)]"
    )
    log, db = str(tmp_path / "c.log"), str(tmp_path / "c.db")
    AuditLog(log, db)
    procs = [subprocess.Popen([sys.executable, "-c", script, str(SCRIPTS), log, db, str(n)]) for n in range(4)]
    assert all(p.wait(timeout=60) == 0 for p in procs)
    reopened = AuditLog(log, db)
    ok, errors = reopened.verify_chain()
    assert ok, errors[:3]
    assert len(reopened.log_path.read_text().splitlines()) == 60


def test_no_fake_rollback_tags_are_invented(audit):
    assert audit.log_event("coach", "act", "a", {}).rollback_ref == ""
