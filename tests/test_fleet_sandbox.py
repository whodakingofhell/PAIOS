import subprocess

import pytest

import fleet_sandbox
from fleet_sandbox import FleetSandbox, load_env_file


@pytest.fixture
def sandbox(paios_env):
    return FleetSandbox()


def _cmd(sandbox, agent, env_file="/tmp/x.env"):
    cfg = sandbox._get_agent_config(agent)
    rw = sandbox._prepare_workspace(agent)
    return sandbox.build_docker_cmd(agent, cfg, "echo hi", rw, env_file=env_file)


def test_agent_only_gets_its_own_secrets(sandbox):
    env = sandbox._build_env("coach", sandbox._get_agent_config("coach"))
    assert env["YOUTUBE_API_KEY"] == "yt-secret-value"
    assert "GITHUB_TOKEN" not in env
    assert "OPENAI_API_KEY" not in env


def test_missing_secret_warns_and_is_skipped(paios_env, capsys):
    (paios_env["hermes"] / ".env").write_text("OTHER=1\n")
    env = FleetSandbox()._build_env("coach", {"secrets": ["YOUTUBE_API_KEY"]})
    assert "YOUTUBE_API_KEY" not in env
    assert "not found" in capsys.readouterr().err


def test_unknown_agent_raises(sandbox):
    with pytest.raises(ValueError):
        sandbox._get_agent_config("nobody")


def test_secrets_never_on_command_line(sandbox):
    cmd = " ".join(_cmd(sandbox, "coach"))
    assert "yt-secret-value" not in cmd
    assert "--env-file=/tmp/x.env" in cmd


def test_no_network_without_allowlist(sandbox):
    cmd = _cmd(sandbox, "qa")
    assert "--network=none" in cmd
    assert "--network=host" not in cmd


def test_allowlist_without_egress_proxy_stays_offline(sandbox, monkeypatch, capsys):
    monkeypatch.delenv("FLEET_EGRESS_NETWORK", raising=False)
    cmd = _cmd(sandbox, "coach")
    assert "--network=none" in cmd
    assert "FLEET_EGRESS_NETWORK" in capsys.readouterr().err


def test_allowlist_uses_egress_network_never_host(sandbox, monkeypatch):
    monkeypatch.setenv("FLEET_EGRESS_NETWORK", "fleet-egress")
    cmd = _cmd(sandbox, "coach")
    assert "--network=fleet-egress" in cmd
    assert "--network=host" not in cmd


def test_hardening_flags_present(sandbox):
    cmd = _cmd(sandbox, "coach")
    for flag in ("--cap-drop=ALL", "--read-only", "--security-opt=no-new-privileges:true", "--pids-limit=100"):
        assert flag in cmd


def test_each_agent_has_its_own_readwrite_mount(sandbox):
    coach = [m for m in _cmd(sandbox, "coach") if "target=/workspace/readwrite" in m]
    qa = [m for m in _cmd(sandbox, "qa") if "target=/workspace/readwrite" in m]
    assert len(coach) == 1 and len(qa) == 1
    assert "coach/readwrite" in coach[0]
    assert "qa/readwrite" in qa[0]


def test_read_paths_cannot_escape_paios_root(sandbox, capsys):
    mounts = [m for m in _cmd(sandbox, "qa") if "readonly" in m]
    assert any("/intel" in m for m in mounts)
    assert not any("outside" in m for m in mounts)
    assert "escapes PAIOS root" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["../outside", "/etc", "skills/../../outside"])
def test_safe_read_path_rejects_traversal(sandbox, bad):
    with pytest.raises(ValueError):
        sandbox._safe_read_path(bad)


def test_dry_run_redacts_secrets(sandbox, capsys):
    assert sandbox.run("coach", "echo hi", dry_run=True) == 0
    out = capsys.readouterr().out
    assert "yt-secret-value" not in out
    assert "YOUTUBE_API_KEY=***" in out


def test_run_passes_env_file_and_deletes_it(sandbox, monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        env_arg = next(c for c in cmd if c.startswith("--env-file="))
        path = env_arg.split("=", 1)[1]
        seen["path"] = path
        seen["content"] = open(path).read()
        seen["timeout"] = kwargs["timeout"]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(fleet_sandbox.subprocess, "run", fake_run)
    assert sandbox.run("coach", "echo hi") == 0
    assert "YOUTUBE_API_KEY=yt-secret-value" in seen["content"]
    assert seen["timeout"] == 30
    import os
    assert not os.path.exists(seen["path"])


def test_timeout_kills_the_container(sandbox, monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ["docker", "run"]:
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(fleet_sandbox.subprocess, "run", fake_run)
    assert sandbox.run("coach", "sleep 99") == 124
    name = calls[0][calls[0].index("--name") + 1]
    assert calls[1] == ["docker", "kill", name]


def test_missing_docker_returns_127(sandbox, monkeypatch):
    def nodocker(cmd, **kwargs):
        raise FileNotFoundError("docker")
    monkeypatch.setattr(fleet_sandbox.subprocess, "run", nodocker)
    assert sandbox.run("coach", "echo hi") == 127


def test_env_file_parsing(tmp_path):
    p = tmp_path / ".env"
    p.write_text('# comment\n\nA=1\nB = "two"\nC=\'three\'\nD=x=y\nnot a pair\n')
    assert load_env_file(p) == {"A": "1", "B": "two", "C": "three", "D": "x=y"}


def test_env_file_missing_is_empty(tmp_path):
    assert load_env_file(tmp_path / "nope") == {}
