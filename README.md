# PAIOS: Personal AI Operating System

PAIOS is the system I run my own work on. It's an Obsidian knowledge vault joined to a fleet of
[Hermes](https://github.com/NousResearch/hermes-agent) agents. The agents read from the vault, do
scheduled work (research scans, health checks, briefs), and write what they find back into it.

I built it because I kept losing context between AI tools. Every new chat started from zero, and
the same research got done twice. PAIOS gives every agent one shared memory and one set of rules.
It also gives me a single place to see what ran and what it found.

> This repo is the public, sanitized half. Secrets, databases, agent session logs and private
> vault notes are excluded by `.gitignore` and never pushed. See [What stays private](#what-stays-private).

## How it works

```mermaid
flowchart LR
  subgraph Inputs
    YT[YouTube tutorials]
    GH[GitHub, Reddit, HN, npm, PyPI]
    ME[My notes and tasks]
  end

  CRON[Hermes scheduler<br/>10 cron jobs] --> COORD[fleet-coordinator]
  CRON --> HEALTH[paios-health]
  CRON --> AUDIT[paios-security-audit]

  subgraph Fleet["Specialist agents"]
    COACH[coach<br/>learns skills]
    ARCH[architect]
    QA[qa]
    SEC[security]
    DOC[doctor]
    UI[ui]
    SORS[sors]
  end

  COORD --> Fleet
  YT --> COACH
  GH --> Fleet

  subgraph Vault["Obsidian vault (this repo)"]
    MOC[10 domains + MOCs]
    INTEL[intel/ briefs]
    SK[skills/]
  end

  ME --> MOC
  Fleet --> INTEL & SK
  SK --> Fleet
  MOC --> COORD

  subgraph Guardrails
    SB[fleet_sandbox.py<br/>scoped secrets, no network]
    AL[audit_log.py<br/>hash-chained log]
    BG[break_glass.py<br/>halt, quarantine, kill]
  end

  Fleet -.runs inside.-> SB
  Fleet -.every action.-> AL
  BG -.can stop.-> CRON
  Vault -->|pull requests + CI| REPO[(GitHub)]
```

1. **One vault, many agents.** The vault holds 10 numbered domains (System, Business, Projects,
   Personal, Knowledge, Inbox, Daily, Templates, Attachments, Archive). Each domain has a Map of
   Content, so an agent loads one index instead of the whole vault.
2. **Named specialists.** Each agent has a role, a model and a short skill list. The coordinator
   plans the work and hands each piece to the specialist that owns it.
3. **Scheduled work.** A scheduler fires the jobs below. Results land in `intel/` or the vault, and
   the vault auto-commits to GitHub.
4. **Agents that learn.** Coach searches YouTube tutorials, pulls transcripts, turns them into
   `SKILL.md` files and delivers each one to the agents whose role needs it.
5. **Guardrails.** Agents run with scoped secrets in a sandbox, every action goes into a
   hash-chained audit log, and one command halts the whole fleet. All three are tested in CI.

### Schedule

The live scheduler runs 10 jobs (from `jobs.json`, December 2026):

| Job | What it does |
| --- | --- |
| `paios-health` | Checks the gateway, vault and agents are up |
| `paios-security-audit` | Runs the security checks and writes an audit report |
| `fleet-coordinator` | Plans the day's work and hands it to the specialists |
| `fleet-{coach,architect,qa,sors,doctor,ui,security}-improvement` | Seven specialists, each improving its own area and its skills |

The August design (Athena, Calliope, Ledger, Pulse and Evelyn Prime, with a daily Telegram brief) is in
[`intel/evelyn-bot-mode-architecture-20260819-0854.md`](intel/evelyn-bot-mode-architecture-20260819-0854.md).

## By the numbers

Counted from this repo and from the scheduler's own database with
[`scripts/cron_report.py`](scripts/cron_report.py). Nothing here is estimated.

| What | Count |
| --- | --- |
| Scheduled runs | 601, from 2026-09-15 to 2026-12-09 |
| Runs that completed | 47 (7.8%) |
| Skill files in `skills/` | 364, across 67 categories |
| Intel briefs in `intel/` | 6, from 2026-08-18 to 2026-08-28 |
| Relevant hits in the first automated brief | 1,414 |
| Automated tests | 85, run on every push |

### The honest part: why 92% of runs failed

```
$ python scripts/cron_report.py
Runs: 601 (2026-09-15 to 2026-12-09)
Completed: 47  Failed: 489  Unknown: 65  Success rate: 7.8%
Failure causes:
    326  quota exhausted
    128  out of credits
     65  scheduler restart
     25  rate limited
     10  expired or invalid key
```

Every failure but the restarts is the same problem: the fleet runs on free-tier model quotas
(Gemini, OpenRouter) and they ran dry. The code wasn't failing. The budget was. That's the next
thing to fix (see [Roadmap](#roadmap)), and now there's a report that shows it in one command
instead of 601 rows.

## How I test it

PAIOS runs unattended, so the parts that keep it safe have to be proven, not assumed. CI
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs on every push:

| Check | What it proves |
| --- | --- |
| `tests/test_audit_log.py` (17) | The audit log's hash chain catches an edited field, a removed, reordered or deleted line, a cut-off tail, and stays intact with four processes writing at once |
| `tests/test_break_glass.py` (20) | Halt pauses only `fleet-*` jobs, resume never revives a quarantined agent, rollback skips tags that don't exist, halt works even if the secrets file is gone |
| `tests/test_fleet_sandbox.py` (19) | Each agent gets only its own secrets, secrets never appear on the command line, no network without an egress proxy, read paths can't escape the vault, a timeout kills the container |
| `tests/test_vault_check.py` (15) | The vault checker finds broken wikilinks, orphans and missing frontmatter, and the real vault has zero broken links |
| `tests/test_cron_report.py` (11) | Failure causes are grouped correctly and the scheduler database is only ever read |
| `tests/test_secret_rules.py` (3) + gitleaks, full history | No secrets anywhere in git history, including custom rules for the two leak types this repo once had |

### What the tests caught

Writing the tests found seven real bugs in code I had been treating as done:

1. **The audit log could never verify.** `verify` hashed different fields from the ones `log`
   hashed, so every event read as tampered. A tamper alarm that always rings is the same as none.
2. **The sandbox used `--network=host`.** Every agent had full network access, whatever its allowlist said.
3. **Secrets were on the Docker command line,** so they showed up in process lists and in `--dry-run` output.
4. **The real run path was broken.** Stripping `--env` flags left `KEY=value` arguments behind, which
   Docker would have read as the image name.
5. **All agents shared one read-write folder,** so one agent could read another's work.
6. **Read paths could escape the vault** with `../`.
7. **Halt had no resume,** and jobs.json was rewritten in place, one job at a time, with no atomic write.

Then a code review of the fixed scripts found eight more:

8. **Resume brought quarantined agents back,** because it treated every break-glass pause as its own.
9. **Rollback picked tags that didn't exist.** Every audit event invented a `git-tag:` ref that nothing created.
10. **A timeout left the container running.** It only stopped the Docker client.
11. **Deleting the log file passed `verify`.**
12. **Two processes logging at once forked the chain.** Writes now hold a cross-process file lock and
    go into the index and the log together.
13. **Rollback could crash halfway** when `hermes` wasn't on PATH, leaving no audit record.
14. **Halt failed if the secrets file was missing,** which is exactly when you might need it.
15. **An allowlist meant open internet.** Agents with one now stay offline unless they're attached to an
    egress proxy network that enforces it.

All fifteen are fixed, and each fix has a test that keeps it fixed.

### Run it yourself

```bash
pip install -r requirements-dev.txt
pytest                                  # 99 tests
python scripts/vault_check.py . --strict
python scripts/cron_report.py           # needs a Hermes install
```

| Variable | Default | Used for |
| --- | --- | --- |
| `PAIOS_ROOT` | `~/paios` | Vault, config, audit log, workspaces |
| `HERMES_HOME` | `%LOCALAPPDATA%/hermes` or `~/.hermes` | Cron jobs and the agents' `.env` |
| `FLEET_EGRESS_NETWORK` | unset (no network) | Docker network whose only exit is an allowlisting proxy |

## What's in here

```
00 - System/ … 99 - Archive/   Obsidian vault domains, each with a MOC
skills/local/                  Hermes skills (bundled, imported and my own)
skills/user/                   Skills I wrote outside the Hermes tree
intel/                         Research briefs written by the intel agents
integrations/                  Linked repos (submodules): orchestrator, Citadel, prompt library
scripts/                       Sandbox, audit log, break-glass, vault check, cron report
tests/                         pytest suite (99 tests), run by CI
config/                        Non-secret Hermes, integration and security config
```

## What stays private

These never reach GitHub. `.gitignore` blocks them and the history was audited on 2026-12-09:

- `config/fleet-secrets.yaml` and anything under `vaults/` (API keys, per-agent secret scopes)
- every `*.db` file (cron executions, projects index) and `cron/` runtime state
- `tmp/`, `.claudian/` agent session logs, and the private `AI-Ops-Vault` submodule

## Lessons so far

- **An audit is only as good as what it checks.** My 2026-09-18 security audit said "no secrets in
  git history". A full-history scan on 2026-12-09 found two old ones. Both were rotated, the history
  was rewritten, and CI now scans every push with rules written for exactly those two leaks.
- **Untested safety code is a guess.** The audit log, sandbox and break-glass scripts all looked
  finished. Tests and one code review found fifteen bugs in them in one evening.
- **Measure the boring thing.** One report showed that 92% of runs failed for one reason: quota.
  No amount of clever agent design fixes an empty budget.
- **Small context beats big context.** Agents work better with one MOC and three skills than with
  the whole vault.

## Roadmap

- Model fallback: when one provider says "quota exhausted", try the next one instead of failing the run.
- Stop retrying a job whose provider is out of credits until the quota resets.
- Alert when `cron_report.py --min-success` drops below a threshold.
- Install Docker so the sandbox runs for real, not only in tests.

## Status

Active. See [`handoff.md`](handoff.md) for the current state and [`INTEGRATION_STATUS.md`](INTEGRATION_STATUS.md)
for each integration.

## License

This project is licensed under the [MIT License](LICENSE).

Built by Mark Chester Santos. Portfolio: [mcs-portfolio.vercel.app](https://mcs-portfolio.vercel.app)
