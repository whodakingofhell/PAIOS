import json
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

FLEET_CONFIG = {
    "coach": {
        "secrets": ["YOUTUBE_API_KEY"],
        "fs_read": ["skills"],
        "network_allowlist": ["www.googleapis.com"],
        "max_runtime_seconds": 30,
    },
    "qa": {
        "secrets": ["GITHUB_TOKEN"],
        "fs_read": ["intel", "../outside"],
        "network_allowlist": [],
    },
}

SECRETS_ENV = "YOUTUBE_API_KEY=yt-secret-value\nGITHUB_TOKEN=gh-secret-value\nOPENAI_API_KEY=other-secret\n"

JOBS = {
    "jobs": [
        {"id": "j1", "name": "paios-health", "enabled": True},
        {"id": "j2", "name": "fleet-coach-improvement", "enabled": True},
        {"id": "j3", "name": "fleet-qa-improvement", "enabled": True},
        {"id": "j4", "name": "paios-security-audit", "enabled": True},
    ]
}


@pytest.fixture
def paios_env(tmp_path, monkeypatch):
    """A fake PAIOS root and Hermes home in a temp folder."""
    root = tmp_path / "paios"
    hermes = tmp_path / "hermes"
    (root / "config").mkdir(parents=True)
    (root / "skills").mkdir()
    (root / "intel").mkdir()
    (tmp_path / "outside").mkdir()
    (hermes / "cron").mkdir(parents=True)

    (root / "config" / "fleet-secrets.yaml").write_text(yaml.safe_dump(FLEET_CONFIG))
    (hermes / ".env").write_text(SECRETS_ENV)
    (hermes / "cron" / "jobs.json").write_text(json.dumps(JOBS))

    monkeypatch.setenv("PAIOS_ROOT", str(root))
    monkeypatch.setenv("HERMES_HOME", str(hermes))
    return {"root": root, "hermes": hermes, "tmp": tmp_path}
