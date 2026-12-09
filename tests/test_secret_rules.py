"""Canary: the gitleaks config must catch the two leak types this repo really had."""
import shutil
import subprocess
from pathlib import Path

import pytest

CONFIG = Path(__file__).resolve().parent.parent / ".gitleaks.toml"
gitleaks = shutil.which("gitleaks")
pytestmark = pytest.mark.skipif(not gitleaks, reason="gitleaks not installed")


def _scan(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    proc = subprocess.run([gitleaks, "dir", "--no-banner", "--redact", "-c", str(CONFIG),
                           "--report-format", "json", "--report-path", str(tmp_path / "r.json"), str(tmp_path)],
                          capture_output=True, text=True)
    return proc.returncode, (tmp_path / "r.json").read_text()


def test_turnstile_secret_is_caught(tmp_path):
    code, report = _scan(tmp_path, {".env.example": "TURNSTILE_SECRET_KEY=0x4AAAAAAAB7kQz9xPqLmN3vR2sT8wY5uJcHd\n"})
    assert code == 1
    assert "cloudflare-turnstile-secret" in report


def test_login_table_is_caught(tmp_path):
    code, report = _scan(tmp_path, {"QA.md": "| Admin | admin@example.com | Admin@2026! | full |\n"})
    assert code == 1
    assert "markdown-login-table" in report


def test_placeholders_are_not_flagged(tmp_path):
    code, _ = _scan(tmp_path, {
        ".env.example": "TURNSTILE_SECRET_KEY=\nRESEND_API_KEY=your-key-here\n",
        "QA.md": "| Admin | admin@example.com | set via env | full |\n",
    })
    assert code == 0
