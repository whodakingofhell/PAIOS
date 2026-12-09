import json
import subprocess
import sys

import pytest

import break_glass
from break_glass import BreakGlass
from conftest import SCRIPTS


@pytest.fixture
def bg(paios_env):
    return BreakGlass()


def _jobs(paios_env):
    return {j["name"]: j for j in json.loads((paios_env["hermes"] / "cron" / "jobs.json").read_text())["jobs"]}


def test_halt_pauses_only_fleet_jobs(bg, paios_env):
    result = bg.halt("test")
    jobs = _jobs(paios_env)
    assert result["jobs_paused"] == 2
    assert not jobs["fleet-coach-improvement"]["enabled"]
    assert not jobs["fleet-qa-improvement"]["enabled"]
    assert jobs["paios-health"]["enabled"]
    assert jobs["paios-security-audit"]["enabled"]


def test_halt_is_idempotent(bg):
    bg.halt("first")
    assert bg.halt("second")["jobs_paused"] == 0


def test_resume_restores_what_halt_paused(bg, paios_env):
    bg.halt("test")
    assert bg.resume()["jobs_resumed"] == 2
    assert all(j["enabled"] for j in _jobs(paios_env).values())


def test_resume_leaves_jobs_paused_for_other_reasons(bg, paios_env):
    path = paios_env["hermes"] / "cron" / "jobs.json"
    data = json.loads(path.read_text())
    data["jobs"][1].update(enabled=False, paused_reason="out of credits")
    path.write_text(json.dumps(data))
    bg.halt("test")
    bg.resume()
    jobs = _jobs(paios_env)
    assert not jobs["fleet-coach-improvement"]["enabled"]
    assert jobs["fleet-qa-improvement"]["enabled"]


def test_jobs_file_stays_valid_json_and_keeps_other_fields(bg, paios_env):
    bg.halt("test")
    raw = (paios_env["hermes"] / "cron" / "jobs.json").read_text()
    data = json.loads(raw)
    assert len(data["jobs"]) == 4
    assert not list((paios_env["hermes"] / "cron").glob("*.tmp"))


def test_actions_are_audited_and_chain_verifies(bg):
    bg.halt("test")
    bg.resume()
    actions = [r["action"] for r in bg.audit.query()]
    assert set(actions) == {"fleet_halt", "fleet_resume"}
    assert bg.audit.verify_chain()[0]


def test_quarantine_moves_workspace_and_pauses_one_job(bg, paios_env):
    ws = paios_env["root"] / "workspaces" / "coach"
    ws.mkdir(parents=True)
    (ws / "note.txt").write_text("x")
    result = bg.quarantine("coach")
    jobs = _jobs(paios_env)
    assert result["workspace_moved"]
    assert not ws.exists()
    assert (paios_env["root"] / "quarantine").iterdir()
    assert not jobs["fleet-coach-improvement"]["enabled"]
    assert jobs["fleet-qa-improvement"]["enabled"]
    assert result["keys_to_rotate"] == ["YOUTUBE_API_KEY"]


def test_quarantine_unknown_agent(bg):
    assert "error" in bg.quarantine("nobody")


def test_kill_without_docker_still_halts(bg, paios_env, monkeypatch):
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if cmd[0] == "docker":
            raise FileNotFoundError
        return real_run(cmd, **kw)

    monkeypatch.setattr(break_glass.subprocess, "run", fake_run)
    result = bg.kill()
    assert result["containers_killed"] == 0
    assert result["jobs_paused"] == 2


def test_kill_keeps_logs_by_default(bg, paios_env, monkeypatch):
    logs = paios_env["root"] / "logs"
    logs.mkdir()
    monkeypatch.setattr(break_glass.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    bg.kill()
    assert logs.exists()


def test_rollback_without_tags_errors(bg):
    assert bg.rollback()["error"] == "No rollback tags available"


def test_rollback_refuses_missing_tag(bg, monkeypatch):
    monkeypatch.setattr(break_glass.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", ""))
    assert "Tag not found" in bg.rollback("fleet-nope")["error"]


def test_isolate_reports_failed_firewall_rules(bg, monkeypatch):
    monkeypatch.setattr(break_glass, "resolve_ips", lambda host: ["1.2.3.4"])
    monkeypatch.setattr(break_glass.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", ""))
    result = bg.isolate("coach")
    assert result["firewall_rules_added"] == 0
    assert result["firewall_rules_failed"] == ["www.googleapis.com"]


def test_cli_halt_and_resume(paios_env):
    base = [sys.executable, str(SCRIPTS / "break_glass.py")]
    halted = subprocess.run(base + ["halt"], capture_output=True, text=True)
    assert halted.returncode == 0, halted.stderr
    assert '"jobs_paused": 2' in halted.stdout
    resumed = subprocess.run(base + ["resume"], capture_output=True, text=True)
    assert '"jobs_resumed": 2' in resumed.stdout


def test_cli_quarantine_requires_agent(paios_env):
    proc = subprocess.run([sys.executable, str(SCRIPTS / "break_glass.py"), "quarantine"],
                          capture_output=True, text=True)
    assert proc.returncode == 2


def test_resume_does_not_revive_a_quarantined_agent(bg, paios_env):
    bg.quarantine("coach")
    bg.halt("incident")
    bg.resume()
    jobs = _jobs(paios_env)
    assert not jobs["fleet-coach-improvement"]["enabled"]
    assert jobs["fleet-qa-improvement"]["enabled"]


def test_halt_works_without_the_secrets_file(bg, paios_env):
    (paios_env["root"] / "config" / "fleet-secrets.yaml").unlink()
    assert BreakGlass().halt("config gone")["jobs_paused"] == 2


def test_rollback_skips_recorded_tags_that_do_not_exist(bg, monkeypatch):
    bg.audit.log_event("x", "deploy", "r", {}, rollback_ref="git-tag:missing-new")
    bg.audit.log_event("x", "deploy", "r", {}, rollback_ref="git-tag:good-old")
    bg.audit.log_event("x", "deploy", "r", {}, rollback_ref="git-tag:missing-newest")

    def fake_run(cmd, **kw):
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if cmd[-1] == "refs/tags/good-old" else 1, "", "")
        if cmd[0] == "hermes":
            raise FileNotFoundError
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(break_glass.subprocess, "run", fake_run)
    result = bg.rollback()
    assert result["target_tag"] == "good-old"
    assert result["cron_reloaded"] is False
    assert "fleet_rollback" in [r["action"] for r in bg.audit.query()]


def test_kill_counts_only_successful_kills(bg, monkeypatch):
    def fake_run(cmd, **kw):
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(cmd, 0, "c1\nc2\n", "")
        if cmd[:2] == ["docker", "kill"]:
            return subprocess.CompletedProcess(cmd, 0 if cmd[2] == "c1" else 1, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(break_glass.subprocess, "run", fake_run)
    result = bg.kill()
    assert result["containers_killed"] == 1
    assert "c2" in result["docker_error"]


def test_isolate_blocks_resolved_ips(bg, monkeypatch):
    seen = []
    monkeypatch.setattr(break_glass, "resolve_ips", lambda host: ["142.250.1.1", "142.250.1.2"])

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(break_glass.subprocess, "run", fake_run)
    result = bg.isolate("coach")
    assert result["firewall_rules_added"] == 1
    assert "remoteip=142.250.1.1,142.250.1.2" in seen[-1]
