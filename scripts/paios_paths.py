"""Where PAIOS and Hermes live on this machine.

Every path comes from an environment variable, with a default that works on the
author's Windows setup. Tests and CI point these at temp folders.

    PAIOS_ROOT     the PAIOS repo/vault            (default: ~/paios)
    HERMES_HOME    Hermes runtime data (cron, .env) (default: %LOCALAPPDATA%/hermes or ~/.hermes)
"""

import os
from pathlib import Path


def paios_root() -> Path:
    return Path(os.environ.get("PAIOS_ROOT", Path.home() / "paios")).expanduser()


def hermes_home() -> Path:
    if "HERMES_HOME" in os.environ:
        return Path(os.environ["HERMES_HOME"]).expanduser()
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "hermes" if local else Path.home() / ".hermes"


def fleet_config() -> Path:
    return paios_root() / "config" / "fleet-secrets.yaml"


def audit_log_path() -> Path:
    return paios_root() / "audit" / "fleet-audit.log"


def audit_db_path() -> Path:
    return paios_root() / "audit" / "fleet-audit.db"


def workspaces() -> Path:
    return paios_root() / "workspaces"


def quarantine() -> Path:
    return paios_root() / "quarantine"


def cron_dir() -> Path:
    return hermes_home() / "cron"
