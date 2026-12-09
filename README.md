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

  subgraph Fleet["Hermes agent fleet"]
    PRIME[Evelyn Prime<br/>orchestrator]
    ATH[Athena<br/>research and intel]
    CAL[Calliope<br/>content]
    LED[Ledger<br/>finance docs]
    PUL[Pulse<br/>gateway health]
    COACH[Coach<br/>skill learning]
  end

  subgraph Vault["Obsidian vault (this repo)"]
    MOC[10 domain folders + MOCs]
    INTEL[intel/ briefs]
    SK[skills/]
  end

  CRON[Scheduler<br/>cron jobs] --> PRIME
  PRIME --> ATH & CAL & LED & PUL
  GH --> ATH --> INTEL
  YT --> COACH --> SK
  ME --> MOC
  SK --> Fleet
  MOC --> PRIME
  PRIME --> TG[Daily brief<br/>to Telegram]
  Vault -->|obsidian-git| REPO[(GitHub)]
```

1. **One vault, many agents.** The vault holds 10 numbered domains (System, Business, Projects,
   Personal, Knowledge, Inbox, Daily, Templates, Attachments, Archive). Each domain has a Map of
   Content, so an agent loads one index instead of the whole vault.
2. **Named specialists.** Each agent has a role, a model and a short skill list. Evelyn Prime
   routes work: explicit request first, then keyword match, then parallel fan-out.
3. **Scheduled work.** A scheduler fires the jobs below. Results land in `intel/` or the vault, and
   the vault auto-commits to GitHub.
4. **Agents that learn.** Coach searches YouTube tutorials, pulls transcripts, turns them into
   `SKILL.md` files and delivers each one to the agents whose role needs it.
5. **Security first.** Agents run with scoped secrets in a sandbox wrapper, with an audit log and a
   break-glass script for emergencies.

### Schedule

| When | Agent | Job |
| --- | --- | --- |
| Daily 06:00 | Athena | Intel scan (GitHub, YouTube, web) |
| Daily 07:00 | Ledger | Receipt ingest check |
| Daily 08:00 | Evelyn Prime | Unified brief to Telegram |
| Daily 10:00 PHT | Pulse | Bot health check |
| Every 5 min | Pulse | Gateway watchdog |
| Monday 09:00 | Calliope | Content planning |
| Friday 17:00 | Calliope | Analytics review |
| Sunday 10:00 | Ledger | Weekly reconcile |
| 1st of month | Ledger | Monthly audit |

## By the numbers

Counted from this repo's own files and history. Nothing here is estimated.

| What | Count |
| --- | --- |
| Skill files in `skills/` | 364, across 67 categories |
| Skills built for PAIOS | Coach, paios-core, integration-orchestrator, skill-ecosystem, web-content, system-hardening |
| Intel reports in `intel/` | 6, from 2026-08-18 to 2026-08-28 |
| Relevant hits in the first automated brief | 1,414 |
| Commits on `master` | 35, from 2026-08-15 to 2026-09-27 |
| Specialist agent profiles | 5, plus Coach |
| Scheduled jobs | 9 |

Most of the 364 skills come from the Hermes ecosystem (310+ imported on 2026-09-18). The ones listed
above were built for PAIOS. Cron run history lives in the local Hermes database and isn't published.

## What's in here

```
00 - System/ … 99 - Archive/   Obsidian vault domains, each with a MOC
skills/local/                  Hermes skills (bundled, imported and my own)
skills/user/                   Skills I wrote outside the Hermes tree
intel/                         Research briefs written by the intel agents
integrations/                  Linked repos (submodules): orchestrator, Citadel, prompt library
scripts/                       Sandbox wrapper, audit log, break-glass tooling
config/                        Non-secret Hermes, integration and security config
```

## What stays private

These never reach GitHub. `.gitignore` blocks them and the history was audited on 2026-12-09:

- `config/fleet-secrets.yaml` and anything under `vaults/` (API keys, per-agent secret scopes)
- every `*.db` file (cron executions, projects index) and `cron/` runtime state
- `tmp/`, `.claudian/` agent session logs, and the private `AI-Ops-Vault` submodule

## Lessons so far

- **An audit is only as good as what it checks.** My 2026-09-18 security audit said "no secrets in
  git history". A full-history scan on 2026-12-09 found two old ones. Both were rotated, and the
  history was rewritten to remove them.
- **Small context beats big context.** Agents work better with one MOC and three skills than with
  the whole vault.
- **Schedule the boring jobs first.** Health checks and briefs gave me value from day one. The
  clever agents came later.

## Status

Active. See [`handoff.md`](handoff.md) for the current state and [`INTEGRATION_STATUS.md`](INTEGRATION_STATUS.md)
for each integration.

Built by Mark Chester Santos. Portfolio: [mcs-portfolio.vercel.app](https://mcs-portfolio.vercel.app)
