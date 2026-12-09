---
title: "PAIOS Handoff"
type: handoff
status: active
owner: "PAIOS"
created: 2026-07-29
updated: 2026-12-09
ai_access: internal
canonical: true
tags:
  - paios/system
related:
  - "./README.md"
  - "./INTEGRATION_STATUS.md"
---

# Current objective

Keep PAIOS running as the shared memory and scheduler for the Hermes agent fleet, and keep the
public repo a clean, safe showcase.

# Current status (2026-12-09)

- Vault: 10 domains with MOCs. Projects: AI-Appointment-Assistant, deploy-v2, PhilippineSkyland.
- Fleet: 10 cron jobs: fleet-coordinator, 7 fleet-*-improvement specialists, paios-health,
  paios-security-audit. Reliability: 601 runs since 2026-09-15, 47 completed (7.8%). Nearly all
  failures are free-tier quota/credits. Run `python scripts/cron_report.py` for the current numbers.
- Tests: 76 pytest tests + vault check + gitleaks run in GitHub Actions on every push.
- Skills: 364 skill files across 67 categories in `skills/`.
- Intel: last brief in `intel/` is 2026-08-28. Check the scheduler if newer briefs are expected.
- Security: full-history secret scan done 2026-12-09. Two old leaks (Skyland QA logins, a
  Turnstile key) were rotated and scrubbed from history.
- `.gitignore` now blocks fleet-secrets, `vaults/`, `*.db`, `cron/`, `tmp/`, `.claudian/` and
  the AI-Ops-Vault submodule.
- Human docs hub: `C:\Users\chesr\Desktop\AI Files\START_HERE.md` and `08_Documentation_Hub/`
  link back here without changing PAIOS paths.

# Decisions

- Public repo = sanitized showcase. Secrets, databases and session logs stay local.
- `master` is the live branch (vault + Hermes workspace). `main` holds the older vault-only history.
- Privacy-first defaults: agents get one MOC and a short skill list, never the whole vault.

# Open issues

- Model quota: add provider fallback and stop retrying jobs whose provider is out of credits.
- Docker isn't installed, so `scripts/fleet_sandbox.py` can't isolate agents locally yet.
- Dependabot alerts on `02 - Projects/Active/deploy-v2` need a dependency pass.
- `intel/` briefs that come from browser-history scans should stay local going forward.
- GitHub may still serve old commit SHAs through closed pull-request refs. Ask GitHub Support to
  purge them if needed.

# Next action

After any history rewrite, re-sync local `master` before reopening Obsidian, because obsidian-git
pulls (merge) before it pushes.

Keep this file under 2,000 tokens. Replace it, don't append.
