# PAIOS Integration Status

Last reviewed: 2026-12-09

| Integration | Role | Status |
| --- | --- | --- |
| hermes-orchestrator | Multi-agent coordination and task routing | Linked (submodule) |
| Citadel | Credential scanning and audit logging | Linked (submodule) |
| AI-Ops-Vault | Encrypted secrets and configs | Private, not published |
| evelyn-brain | Backups, restore points, memory sync | Linked (submodule) |
| PROMPT-GUIDE-AI | Prompt library and templates | Linked (submodule) |
| hermes-skills / hermeshub | Community skills (310+ imported 2026-09-18) | Linked (submodule) |
| Agent-Reach | Social platform reach for agents | Linked, under security review |
| IoT-Claw | IoT scanning skill source | Linked (submodule) |
| GitHub sync | Reviewed pull requests (obsidian-git auto-push retired 2026-12-24) | Active |

## Skills built for PAIOS

- `paios-core/coach`: searches YouTube tutorials, extracts skills from transcripts, delivers them to agents.
- `integration-orchestrator`: syncs skills and workflows across bots.
- `skill-ecosystem`: inventory and dedupe of installed skills.
- `paios-core`, `web-content`, `system-hardening`.

## Health

- GitHub auth: active.
- Secrets: kept out of the repo by `.gitignore`; history scanned clean on 2026-12-09.
- API keys: rotate any key marked failed in the local fleet secrets file. Keys are never listed here.
- Sandbox: blocked until Docker is installed.
