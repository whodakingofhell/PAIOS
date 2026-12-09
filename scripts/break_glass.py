#!/usr/bin/env python3
"""
Break-Glass Emergency Procedures for the agent fleet.

    halt        pause every fleet-* cron job
    resume      re-enable the jobs a halt paused (and only those)
    quarantine  pause one agent's job and move its workspace aside
    kill        stop fleet-* containers, then halt
    rollback    check out the last rollback tag recorded in the audit log
    isolate     quarantine plus outbound firewall rules for the agent's hosts

Every action is written to the tamper-evident audit log.
"""

import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paios_paths  # noqa: E402
from audit_log import AuditLog  # noqa: E402

HALT_REASON = "BREAK-GLASS: Fleet halted by security"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp() -> str:
    return _now().strftime("%Y%m%d-%H%M%S")


def resolve_ips(host: str) -> List[str]:
    """netsh only accepts IPs, so turn a hostname into its current addresses."""
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except socket.gaierror:
        return []


class BreakGlass:
    def __init__(self, config_path=None):
        self.paios_root = paios_paths.paios_root()
        self.config_path = Path(config_path or paios_paths.fleet_config())
        self.jobs_json = paios_paths.cron_dir() / "jobs.json"
        self.workspace_root = paios_paths.workspaces()
        self.quarantine_root = paios_paths.quarantine()
        self.log_dir = self.paios_root / "logs"
        self.audit = AuditLog(str(paios_paths.audit_log_path()), str(paios_paths.audit_db_path()))
        self._config = None

    @property
    def config(self) -> dict:
        """Loaded on first use, so halt/kill/resume still work if the secrets file is gone."""
        if self._config is None:
            with open(self.config_path) as f:
                self._config = yaml.safe_load(f) or {}
        return self._config

    # --- jobs.json -------------------------------------------------------

    def _read_jobs(self) -> dict:
        with open(self.jobs_json) as f:
            return json.load(f)

    def _write_jobs(self, data: dict) -> None:
        """Write atomically so a crash or a concurrent reader never sees half a file."""
        fd, tmp = tempfile.mkstemp(dir=self.jobs_json.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self.jobs_json)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def _get_fleet_job_ids(self) -> List[str]:
        return [j["id"] for j in self._read_jobs()["jobs"] if j["name"].startswith("fleet-")]

    def _pause_cron_jobs(self, job_ids: List[str], reason: str = HALT_REASON) -> int:
        data = self._read_jobs()
        paused = 0
        for job in data["jobs"]:
            if job["id"] in job_ids and job.get("enabled", True):
                job["enabled"] = False
                job["paused_at"] = _now().isoformat().replace("+00:00", "Z")
                job["paused_reason"] = reason
                paused += 1
        self._write_jobs(data)
        return paused

    def _resume_cron_jobs(self, job_ids: Optional[List[str]] = None) -> int:
        """Re-enable jobs that a halt or kill paused. Quarantined agents and jobs
        paused for any other reason stay off."""
        data = self._read_jobs()
        resumed = 0
        for job in data["jobs"]:
            ours = job.get("paused_reason") == HALT_REASON
            wanted = job_ids is None or job["id"] in job_ids
            if ours and wanted and not job.get("enabled", True):
                job["enabled"] = True
                job["paused_at"] = None
                job["paused_reason"] = None
                resumed += 1
        self._write_jobs(data)
        return resumed

    def _log(self, action: str, payload: dict) -> None:
        self.audit.log_event("breakglass", action, "fleet:breakglass", payload, approval="manual")

    # --- commands --------------------------------------------------------

    def halt(self, reason: str = "Manual halt") -> dict:
        print(f"BREAK-GLASS: halting fleet ({reason})")
        job_ids = self._get_fleet_job_ids()
        paused = self._pause_cron_jobs(job_ids)
        self._log("fleet_halt", {"reason": reason, "jobs_paused": paused})
        return {"action": "halt", "jobs_paused": paused, "job_ids": job_ids, "reason": reason}

    def resume(self) -> dict:
        print("BREAK-GLASS: resuming jobs paused by break-glass")
        resumed = self._resume_cron_jobs()
        self._log("fleet_resume", {"jobs_resumed": resumed})
        return {"action": "resume", "jobs_resumed": resumed}

    def quarantine(self, agent: str, revoke_keys: bool = True) -> dict:
        print(f"BREAK-GLASS: quarantining agent {agent}")
        if agent not in self.config:
            return {"error": f"Unknown agent: {agent}"}

        job_ids = [j["id"] for j in self._read_jobs()["jobs"] if j["name"] == f"fleet-{agent}-improvement"]
        paused = self._pause_cron_jobs(job_ids, reason=f"BREAK-GLASS: {agent} quarantined") if job_ids else 0

        agent_ws = self.workspace_root / agent
        quarantine_ws = self.quarantine_root / f"{agent}-{_stamp()}"
        moved = False
        if agent_ws.exists():
            quarantine_ws.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(agent_ws), str(quarantine_ws))
            moved = True

        keys_to_rotate = list(self.config[agent].get("secrets", [])) if revoke_keys else []
        for name in keys_to_rotate:
            print(f"  Rotate this key now: {name}")

        result = {
            "action": "quarantine",
            "agent": agent,
            "job_paused": paused > 0,
            "workspace_moved": moved,
            "quarantine_path": str(quarantine_ws),
            "keys_to_rotate": keys_to_rotate,
        }
        self._log("agent_quarantine", result)
        return result

    def kill(self, archive_logs: bool = False) -> dict:
        print("BREAK-GLASS: killing all fleet containers")
        killed = 0
        docker_error = None
        try:
            listed = subprocess.run(["docker", "ps", "--filter", "name=^fleet-", "--format", "{{.ID}}"],
                                    capture_output=True, text=True)
            if listed.returncode != 0:
                docker_error = (listed.stderr or "docker ps failed").strip()
            for container_id in listed.stdout.split():
                if subprocess.run(["docker", "kill", container_id], capture_output=True).returncode == 0:
                    killed += 1
                else:
                    docker_error = f"docker kill failed for {container_id}"
        except FileNotFoundError:
            docker_error = "docker not found"
        if docker_error:
            print(f"[WARN] {docker_error}")

        job_ids = self._get_fleet_job_ids()
        paused = self._pause_cron_jobs(job_ids)

        archived = None
        if archive_logs and self.log_dir.exists():
            archived = self.quarantine_root / f"logs-{_stamp()}"
            archived.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(self.log_dir), str(archived))

        result = {"action": "kill", "containers_killed": killed, "docker_error": docker_error, "jobs_paused": paused,
                  "logs_archived_to": str(archived) if archived else None}
        self._log("fleet_kill", result)
        return result

    def _get_rollback_tags(self) -> List[str]:
        try:
            with sqlite3.connect(self.audit.db_path) as conn:
                rows = conn.execute(
                    "SELECT rollback_ref FROM audit_log WHERE rollback_ref LIKE 'git-tag:%' "
                    "GROUP BY rollback_ref ORDER BY MAX(id) DESC LIMIT 10"
                ).fetchall()
        except sqlite3.Error:
            return []
        return [r[0].replace("git-tag:", "", 1) for r in rows]

    def _tag_exists(self, tag: str) -> bool:
        return subprocess.run(["git", "-C", str(self.paios_root), "rev-parse", "--verify", "--quiet",
                               f"refs/tags/{tag}"], capture_output=True).returncode == 0

    def rollback(self, tag: Optional[str] = None) -> dict:
        tags = self._get_rollback_tags()
        if tag:
            if not self._tag_exists(tag):
                return {"error": f"Tag not found in repo: {tag}"}
            target = tag
        else:
            target = next((t for t in tags if self._tag_exists(t)), None)
            if not target:
                return {"error": "No rollback tags available" if not tags else
                        "None of the recorded rollback tags exist in the repo"}
        print(f"BREAK-GLASS: rolling back to {target}")
        checkout = subprocess.run(["git", "-C", str(self.paios_root), "checkout", target],
                                  capture_output=True, text=True)
        if checkout.returncode != 0:
            return {"error": f"Git rollback failed: {checkout.stderr.strip()}"}
        try:
            reloaded = subprocess.run(["hermes", "cronjob", "reload"], capture_output=True).returncode == 0
        except FileNotFoundError:
            reloaded = False
        result = {"action": "rollback", "target_tag": target, "cron_reloaded": reloaded,
                  "available_tags": tags[:5]}
        self._log("fleet_rollback", result)
        return result

    def isolate(self, agent: str, network: str = "none", fs: str = "ro") -> dict:
        print(f"BREAK-GLASS: isolating agent {agent}")
        if agent not in self.config:
            return {"error": f"Unknown agent: {agent}"}
        result = self.quarantine(agent, revoke_keys=False)

        added, failed = 0, []
        for host in self.config[agent].get("network_allowlist", []):
            ips = resolve_ips(host)
            if not ips:
                failed.append(host)
                continue
            rule = f"FLEET-BLOCK-{agent}-{host.replace('.', '-')}"
            try:
                proc = subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={rule}",
                                       "dir=out", "action=block", f"remoteip={','.join(ips)}", "enable=yes"],
                                      capture_output=True, check=False)
                ok = proc.returncode == 0
            except FileNotFoundError:
                ok = False
            if ok:
                added += 1
            else:
                failed.append(host)

        # network/fs are recorded as requested; enforcing them needs the container runtime.
        result.update({"action": "isolate", "requested_network": network, "requested_fs": fs,
                       "firewall_rules_added": added, "firewall_rules_failed": failed})
        self._log("agent_isolate", result)
        return result


def main():
    parser = argparse.ArgumentParser(description="Fleet break-glass emergency procedures")
    parser.add_argument("command", choices=["halt", "resume", "quarantine", "kill", "rollback", "isolate"])
    parser.add_argument("--agent", help="Agent name (quarantine/isolate)")
    parser.add_argument("--reason", default="Manual break-glass activation")
    parser.add_argument("--tag", help="Git tag for rollback")
    parser.add_argument("--no-revoke", action="store_true", help="Don't list keys to rotate on quarantine")
    parser.add_argument("--archive-logs", action="store_true", help="Move logs to quarantine on kill")
    parser.add_argument("--network", choices=["none", "internal"], default="none")
    parser.add_argument("--fs", choices=["ro", "rw"], default="ro")
    args = parser.parse_args()

    if args.command in ("quarantine", "isolate") and not args.agent:
        parser.error(f"--agent is required for {args.command}")

    bg = BreakGlass()
    if args.command == "halt":
        result = bg.halt(args.reason)
    elif args.command == "resume":
        result = bg.resume()
    elif args.command == "quarantine":
        result = bg.quarantine(args.agent, revoke_keys=not args.no_revoke)
    elif args.command == "kill":
        result = bg.kill(archive_logs=args.archive_logs)
    elif args.command == "rollback":
        result = bg.rollback(args.tag)
    else:
        result = bg.isolate(args.agent, network=args.network, fs=args.fs)

    print(json.dumps(result, indent=2))
    sys.exit(1 if "error" in result else 0)


if __name__ == "__main__":
    main()
