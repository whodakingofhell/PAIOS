#!/usr/bin/env python3
"""
Immutable Audit Log with Merkle Tree Chaining
Every fleet action is logged with cryptographic integrity verification.
"""

import os
import sys
import json
import hashlib
import sqlite3
import argparse
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, asdict
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paios_paths  # noqa: E402

GENESIS = "0" * 64


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


class _FileLock:
    """Exclusive lock on a sidecar file, across processes (fcntl or msvcrt)."""

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        self._f = open(self.path, "a+")
        if os.name == "nt":
            import msvcrt
            self._f.seek(0)
            msvcrt.locking(self._f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(self._f.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        try:
            if os.name == "nt":
                import msvcrt
                self._f.seek(0)
                msvcrt.locking(self._f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._f.fileno(), fcntl.LOCK_UN)
        finally:
            self._f.close()


@dataclass
class AuditEvent:
    event_id: str
    prev_hash: str
    timestamp: str
    agent: str
    action: str
    resource: str
    payload_hash: str
    approval: str
    approver: str
    rollback_ref: str
    verification: Dict[str, str]


class AuditLog:
    def __init__(self, log_path: str, db_path: str):
        self.log_path = Path(log_path)
        self.db_path = Path(db_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()
        self._last_hash = self._get_last_hash()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    prev_hash TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    action TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    approval TEXT NOT NULL,
                    approver TEXT NOT NULL,
                    rollback_ref TEXT NOT NULL,
                    verification TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent ON audit_log(agent)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON audit_log(timestamp)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_resource ON audit_log(resource)")

    def _get_last_hash(self) -> str:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT event_id FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            return row[0] if row else GENESIS

    @staticmethod
    def _compute_event_id(prev_hash: str, fields: dict) -> str:
        """Hash of the previous event id plus every other field of this event.

        Changing any stored field, or reordering/removing a line, breaks the chain.
        """
        return hashlib.sha256((prev_hash + _canonical(fields)).encode()).hexdigest()

    def _compute_payload_hash(self, payload: dict) -> str:
        return hashlib.sha256(_canonical(payload).encode()).hexdigest()

    def log_event(
        self,
        agent: str,
        action: str,
        resource: str,
        payload: dict,
        approval: str = "auto",
        approver: str = "security",
        rollback_ref: str = "",
        verification: Optional[Dict[str, str]] = None
    ) -> AuditEvent:
        """Append an event to the audit log.

        Safe across processes: a file lock is held while the previous hash is
        re-read from the index, the index row is inserted, and the JSONL line is
        appended. If the append fails, the index insert is rolled back.
        """
        with self._lock, _FileLock(self.log_path.with_suffix(self.log_path.suffix + ".lock")):
            now = _utcnow()
            timestamp = now.isoformat().replace("+00:00", "Z")
            payload_hash = self._compute_payload_hash(payload)

            if verification is None:
                verification = {
                    "static_analysis": "pending",
                    "dep_scan": "pending",
                    "secret_scan": "pending",
                    "signature": "pending"
                }

            conn = sqlite3.connect(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT event_id FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
                prev_hash = row[0] if row else GENESIS

                event = AuditEvent(
                    event_id="",
                    prev_hash=prev_hash,
                    timestamp=timestamp,
                    agent=agent,
                    action=action,
                    resource=resource,
                    payload_hash=payload_hash,
                    approval=approval,
                    approver=approver,
                    rollback_ref=rollback_ref,
                    verification=verification
                )
                fields = {k: v for k, v in asdict(event).items() if k not in ("event_id", "prev_hash")}
                event.event_id = self._compute_event_id(event.prev_hash, fields)

                conn.execute("""
                    INSERT INTO audit_log (event_id, prev_hash, timestamp, agent, action, resource,
                                         payload_hash, approval, approver, rollback_ref, verification)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    event.event_id, event.prev_hash, event.timestamp, event.agent,
                    event.action, event.resource, event.payload_hash,
                    event.approval, event.approver, event.rollback_ref,
                    json.dumps(event.verification)
                ))
                with open(self.log_path, "a") as f:
                    f.write(json.dumps(asdict(event)) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()

            self._last_hash = event.event_id
            return event

    def verify_chain(self) -> tuple[bool, List[str]]:
        """Check that no line in the JSONL log was edited, removed or reordered,
        and that the SQLite index agrees with the log."""
        errors: List[str] = []
        prev_hash = GENESIS
        count = 0
        if not self.log_path.exists():
            with sqlite3.connect(self.db_path) as conn:
                n = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            return (True, []) if n == 0 else (False, [f"Log file is missing but the index has {n} events"])

        with open(self.log_path) as f:
            for i, line in enumerate(f, 1):
                if not line.strip():
                    continue
                count += 1
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as e:
                    errors.append(f"Line {i}: invalid JSON ({e})")
                    continue

                if event.get("prev_hash") != prev_hash:
                    errors.append(f"Line {i}: chain broken (prev_hash does not match the line before)")

                fields = {k: v for k, v in event.items() if k not in ("event_id", "prev_hash")}
                expected_id = self._compute_event_id(event.get("prev_hash", ""), fields)
                if event.get("event_id") != expected_id:
                    errors.append(f"Line {i}: event was modified (event_id does not match its contents)")

                prev_hash = event.get("event_id", "")

        with sqlite3.connect(self.db_path) as conn:
            db_count, db_last = conn.execute(
                "SELECT COUNT(*), (SELECT event_id FROM audit_log ORDER BY id DESC LIMIT 1) FROM audit_log"
            ).fetchone()
        if db_count != count:
            errors.append(f"Index has {db_count} events but the log has {count} (lines removed or added)")
        elif count and db_last != prev_hash:
            errors.append("Last event in the index does not match the last line of the log")

        return len(errors) == 0, errors

    def query(self, agent: Optional[str] = None, action: Optional[str] = None,
              resource: Optional[str] = None, since: Optional[str] = None,
              limit: int = 100) -> List[Dict]:
        """Query audit log with filters"""
        query = "SELECT * FROM audit_log WHERE 1=1"
        params = []

        if agent:
            query += " AND agent = ?"
            params.append(agent)
        if action:
            query += " AND action = ?"
            params.append(action)
        if resource:
            query += " AND resource LIKE ?"
            params.append(f"%{resource}%")
        if since:
            query += " AND timestamp >= ?"
            params.append(since)

        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def get_rollback_tags(self, limit: int = 10) -> List[str]:
        """Get recent rollback reference tags"""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute("""
                SELECT DISTINCT rollback_ref FROM audit_log
                ORDER BY timestamp DESC LIMIT ?
            """, (limit,)).fetchall()
            return [row[0] for row in rows]


def main():
    parser = argparse.ArgumentParser(description="Fleet Audit Log")
    parser.add_argument("--log", default=str(paios_paths.audit_log_path()))
    parser.add_argument("--db", default=str(paios_paths.audit_db_path()))
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Log command
    log_parser = subparsers.add_parser("log", help="Log an event")
    log_parser.add_argument("--agent", required=True)
    log_parser.add_argument("--action", required=True)
    log_parser.add_argument("--resource", required=True)
    log_parser.add_argument("--payload", required=True, help="JSON payload")
    log_parser.add_argument("--approval", default="auto")
    log_parser.add_argument("--approver", default="security")
    log_parser.add_argument("--rollback-ref", default="")
    log_parser.add_argument("--verification", default="{}")

    # Verify command
    subparsers.add_parser("verify", help="Verify chain integrity")

    # Query command
    query_parser = subparsers.add_parser("query", help="Query audit log")
    query_parser.add_argument("--agent")
    query_parser.add_argument("--action")
    query_parser.add_argument("--resource")
    query_parser.add_argument("--since")
    query_parser.add_argument("--limit", type=int, default=100)

    # Rollback tags
    subparsers.add_parser("rollback-tags", help="List rollback tags")

    args = parser.parse_args()

    audit = AuditLog(args.log, args.db)

    if args.command == "log":
        payload = json.loads(args.payload)
        verification = json.loads(args.verification)
        event = audit.log_event(
            agent=args.agent,
            action=args.action,
            resource=args.resource,
            payload=payload,
            approval=args.approval,
            approver=args.approver,
            rollback_ref=args.rollback_ref,
            verification=verification
        )
        print(f"Logged event: {event.event_id}")

    elif args.command == "verify":
        ok, errors = audit.verify_chain()
        if ok:
            print("OK: audit chain verified, no integrity violations")
        else:
            print("FAIL: audit chain compromised:")
            for err in errors:
                print(f"  - {err}")
        sys.exit(0 if ok else 1)

    elif args.command == "query":
        results = audit.query(
            agent=args.agent,
            action=args.action,
            resource=args.resource,
            since=args.since,
            limit=args.limit
        )
        print(json.dumps(results, indent=2))

    elif args.command == "rollback-tags":
        tags = audit.get_rollback_tags()
        for tag in tags:
            print(tag)


if __name__ == "__main__":
    main()