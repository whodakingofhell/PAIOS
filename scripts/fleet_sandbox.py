#!/usr/bin/env python3
"""
Fleet Agent Sandbox Wrapper
Runs one agent in a locked-down Docker container with only its own secrets,
its own read-write workspace, read-only access to the PAIOS paths it is allowed,
and no network unless its config lists allowed hosts.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paios_paths  # noqa: E402

IMAGE = "mcr.microsoft.com/devcontainers/base:ubuntu-24.04"
REDACTED = "***"


def load_env_file(path: Path) -> Dict[str, str]:
    """Parse KEY=VALUE lines. Ignores blanks and comments; strips matching quotes."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


class FleetSandbox:
    def __init__(self, config_path=None, workspace_root=None, paios_root=None, env_path=None):
        self.config_path = Path(config_path or paios_paths.fleet_config())
        self.workspace_root = Path(workspace_root or paios_paths.workspaces())
        self.paios_root = Path(paios_root or paios_paths.paios_root()).resolve()
        self.env_path = Path(env_path or paios_paths.hermes_home() / ".env")
        self.config = self._load_config()
        self.secrets = load_env_file(self.env_path)

    def _load_config(self) -> dict:
        with open(self.config_path) as f:
            return yaml.safe_load(f) or {}

    def _get_agent_config(self, agent_name: str) -> dict:
        agent = self.config.get(agent_name)
        if not agent:
            raise ValueError(f"Agent '{agent_name}' not found in config")
        return agent

    def _prepare_workspace(self, agent_name: str) -> Path:
        """Each agent gets its own read-write folder, never shared with another agent."""
        rw = self.workspace_root / agent_name / "readwrite"
        rw.mkdir(parents=True, exist_ok=True)
        return rw

    def _safe_read_path(self, rel: str) -> Path:
        """Resolve a configured read path and refuse anything outside PAIOS_ROOT."""
        full = (self.paios_root / rel).resolve()
        if full != self.paios_root and self.paios_root not in full.parents:
            raise ValueError(f"fs_read path escapes PAIOS root: {rel}")
        return full

    def _build_mounts(self, agent_config: dict, rw: Path) -> List[str]:
        mounts = []
        for rel in agent_config.get("fs_read", []):
            try:
                full = self._safe_read_path(rel)
            except ValueError as e:
                print(f"[WARN] {e}", file=sys.stderr)
                continue
            if full.exists():
                src = str(full).replace("\\", "/")
                mounts.append(f"--mount=type=bind,source={src},target=/workspace/readonly/{rel},readonly")
        src = str(rw).replace("\\", "/")
        mounts.append(f"--mount=type=bind,source={src},target=/workspace/readwrite")
        return mounts

    def _network_flag(self, agent_config: dict) -> str:
        """No network by default. Docker can't filter by hostname, so an agent with an
        allowlist only gets network through FLEET_EGRESS_NETWORK: a Docker network whose
        only way out is a proxy that enforces the allowlist. Without one, it stays offline."""
        if not agent_config.get("network_allowlist"):
            return "--network=none"
        egress = os.environ.get("FLEET_EGRESS_NETWORK")
        if not egress:
            print("[WARN] network_allowlist set but FLEET_EGRESS_NETWORK is not; running with no network",
                  file=sys.stderr)
            return "--network=none"
        return f"--network={egress}"

    def _build_env(self, agent_name: str, agent_config: dict) -> Dict[str, str]:
        env = {"AGENT_NAME": agent_name, "FLEET_RUN": "true"}
        for name in agent_config.get("secrets", []):
            if name in self.secrets:
                env[name] = self.secrets[name]
            else:
                print(f"[WARN] Secret '{name}' not found for agent {agent_name}", file=sys.stderr)
        return env

    def build_docker_cmd(self, agent_name: str, agent_config: dict, prompt: str, rw: Path,
                         env_file: str, name: str = "") -> List[str]:
        """Docker command. Secrets go in through env_file, never on the command line."""
        cpu = agent_config.get("cpu_limit", "1.0")
        memory = agent_config.get("memory_limit", "2g")
        cmd = [
            "docker", "run", "--rm",
            "--name", name or f"fleet-{agent_name}-{os.urandom(4).hex()}",
            f"--cpus={cpu}",
            f"--memory={memory}",
            f"--memory-swap={memory}",
            "--pids-limit=100",
            "--security-opt=no-new-privileges:true",
            "--cap-drop=ALL",
            "--read-only",
            "--tmpfs=/tmp:exec,size=512m",
            "--workdir=/workspace/readwrite",
            self._network_flag(agent_config),
            f"--env-file={env_file}",
        ]
        cmd.extend(self._build_mounts(agent_config, rw))
        cmd.extend([IMAGE, "bash", "-c", prompt])
        return cmd

    def run(self, agent_name: str, prompt: str, dry_run: bool = False) -> int:
        agent_config = self._get_agent_config(agent_name)
        rw = self._prepare_workspace(agent_name)
        env = self._build_env(agent_name, agent_config)
        timeout = agent_config.get("max_runtime_seconds", 600)

        print(f"[FLEET-SANDBOX] Starting agent: {agent_name}")
        print(f"[FLEET-SANDBOX] Secrets scoped: {', '.join(sorted(k for k in env if k not in ('AGENT_NAME', 'FLEET_RUN')))}")

        if dry_run:
            cmd = self.build_docker_cmd(agent_name, agent_config, prompt, rw, env_file="<env-file>")
            print(f"[DRY-RUN] Command: {' '.join(cmd)}")
            print(f"[DRY-RUN] Env: {', '.join(f'{k}={REDACTED}' for k in env)}")
            return 0

        name = ""
        fd, env_file = tempfile.mkstemp(suffix=".env")
        try:
            with os.fdopen(fd, "w") as f:
                for k, v in env.items():
                    f.write(f"{k}={v}\n")
            name = f"fleet-{agent_name}-{os.urandom(4).hex()}"
            cmd = self.build_docker_cmd(agent_name, agent_config, prompt, rw, env_file=env_file, name=name)
            result = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
            print(f"[FLEET-SANDBOX] Agent {agent_name} exited with code: {result.returncode}")
            if result.stdout:
                print(f"[STDOUT]\n{result.stdout[:2000]}")
            if result.stderr:
                print(f"[STDERR]\n{result.stderr[:2000]}", file=sys.stderr)
            return result.returncode
        except subprocess.TimeoutExpired:
            # The timeout only stops the docker client; the container keeps running unless killed.
            subprocess.run(["docker", "kill", name], capture_output=True)
            print(f"[FLEET-SANDBOX] Agent {agent_name} TIMED OUT after {timeout}s, container killed",
                  file=sys.stderr)
            return 124
        except FileNotFoundError:
            print("[FLEET-SANDBOX] Docker is not installed or not on PATH", file=sys.stderr)
            return 127
        finally:
            try:
                os.unlink(env_file)
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser(description="Fleet agent sandbox runner")
    parser.add_argument("--agent", required=True, help="Agent name from fleet-secrets.yaml")
    parser.add_argument("--prompt", required=True, help="Command to run inside the sandbox")
    parser.add_argument("--config", default=None, help="Path to fleet-secrets.yaml (default: $PAIOS_ROOT/config)")
    parser.add_argument("--workspace", default=None, help="Workspace root (default: $PAIOS_ROOT/workspaces)")
    parser.add_argument("--dry-run", action="store_true", help="Print the command (secrets redacted) without running")
    args = parser.parse_args()

    sandbox = FleetSandbox(args.config, args.workspace)
    sys.exit(sandbox.run(args.agent, args.prompt, args.dry_run))


if __name__ == "__main__":
    main()
